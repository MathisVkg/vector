"""The logged-in user's own data: profile, health consent + limitations, exercise preferences,
export and account deletion (architecture §8)."""

import logging
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Request,
    Response,
    status,
)
from fastapi_users import InvalidPasswordException
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import clock
from app.api.auth import client_ip, too_many
from app.db import get_async_session
from app.exercises import get_catalogue
from app.mail import notices, sender
from app.profiles.accounts import DELETION_GRACE, active_admins, end_sessions
from app.profiles.export import build_export, export_zip
from app.profiles.schemas import (
    ConsentUpdate,
    Limitation,
    MeRead,
    PasswordChange,
    PasswordConfirm,
    PrefUpdate,
    ProfileRead,
    ProfileUpdate,
    RestUpdate,
)
from app.profiles.tables import (
    Profile,
    User,
    UserExercisePref,
    UserExerciseRest,
    UserLimitation,
)
from app.profiles.users import (
    CurrentUser,
    UserManager,
    default_profile,
    fastapi_users,
    get_user_manager,
    login_throttle,
    transport,
)
from app.rules import get_rules
from app.rules.models import GoalMode
from app.security.throttle import account_key, ip_key, logout_others_limit
from app.tracking.tables import PainFlag

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/me", tags=["me"])

Session = Annotated[AsyncSession, Depends(get_async_session)]
CONSENT_REQUIRED = "HEALTH_CONSENT_REQUIRED"


async def get_profile(session: AsyncSession, user: User) -> Profile:
    profile = await session.get(Profile, user.id)
    if profile is None:  # e.g. a user created outside the register route
        profile = default_profile(user)
        session.add(profile)
        await session.commit()
    return profile


def _invalid(errors: list[dict[str, Any]]) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=errors)


def validate_profile(update: dict[str, Any]) -> None:
    """Check values against the loaded rules (rules §1 inputs, §4.1 finisher settings)."""
    rules = get_rules()
    inputs = rules.rule_set.inputs
    allowed: dict[str, list[str]] = {
        "goal_mode": [m.value for m in rules.rule_set.goal_modes],
        "level": [lv.value for lv in rules.rule_set.levels],
        "finisher": [f.value for f in rules.session.finisher.settings],
    }
    ranges = {
        "sessions_per_week": inputs.sessions_per_week,
        "max_session_min": inputs.max_session_min,
    }
    errors = []
    if "goal_id" in update and rules.goals.get(update["goal_id"] or "") is None:
        goals = [g.id for g in rules.goals.goals]
        errors.append({"loc": ["body", "goal_id"], "msg": f"must be one of {goals}"})
    for field, values in allowed.items():
        if field in update and update[field] not in values:
            errors.append({"loc": ["body", field], "msg": f"must be one of {values}"})
    for field, rng in ranges.items():
        if field in update and update[field] not in rng:
            errors.append(
                {"loc": ["body", field], "msg": f"must be between {rng.min} and {rng.max}"}
            )
    if errors:
        raise _invalid(errors)


def _me(user: User, profile: Profile) -> MeRead:
    return MeRead(
        id=user.id,
        email=user.email,
        is_superuser=user.is_superuser,
        profile=ProfileRead.model_validate(profile),
    )


@router.get("", response_model=MeRead)
async def me(user: CurrentUser, session: Session) -> MeRead:
    return _me(user, await get_profile(session, user))


@router.patch("/profile", response_model=ProfileRead)
async def update_profile(body: ProfileUpdate, user: CurrentUser, session: Session) -> Profile:
    update = body.model_dump(exclude_unset=True)
    for field in (
        "display_name",
        "goal_mode",
        "goal_id",
        "level",
        "sessions_per_week",
        "max_session_min",
        "rest_mode",
        "timezone",
        "onboarding_done",
    ):
        if field in update and update[field] is None:
            raise _invalid([{"loc": ["body", field], "msg": "may not be null"}])
    if "timezone" in update and not clock.valid_timezone(update["timezone"]):
        raise _invalid([{"loc": ["body", "timezone"], "msg": "unknown time zone"}])
    validate_profile(update)
    if "goal_id" in update:  # the goal's mode is the profile's goal mode (TASK-014)
        update["goal_mode"] = get_rules().goals.get(update["goal_id"]).mode.value
    elif "goal_mode" in update:  # an old client: the mode's default goal
        update["goal_id"] = get_rules().goals.from_goal_mode.get(GoalMode(update["goal_mode"]))
    profile = await get_profile(session, user)
    for field, value in update.items():
        setattr(profile, field, value)
    await session.commit()
    return profile


@router.put("/consent", response_model=ProfileRead)
async def set_consent(body: ConsentUpdate, user: CurrentUser, session: Session) -> Profile:
    """Give or withdraw consent to store health data. Withdrawing deletes all limitations and
    pain flags."""
    profile = await get_profile(session, user)
    if body.consent:
        profile.health_consent_at = profile.health_consent_at or datetime.now(UTC)
    else:
        profile.health_consent_at = None
        await session.execute(delete(UserLimitation).where(UserLimitation.user_id == user.id))
        # pain flags are health data too (§7, TASK-010)
        await session.execute(delete(PainFlag).where(PainFlag.user_id == user.id))
    await session.commit()
    return profile


async def _limitations(session: AsyncSession, user: User) -> list[Limitation]:
    rows = await session.scalars(
        select(UserLimitation).where(UserLimitation.user_id == user.id).order_by(UserLimitation.id)
    )
    return [Limitation(joint=r.joint, severity=r.severity, note=r.note) for r in rows]


@router.get("/limitations", response_model=list[Limitation])
async def get_limitations(user: CurrentUser, session: Session) -> list[Limitation]:
    return await _limitations(session, user)


@router.put("/limitations", response_model=list[Limitation])
async def set_limitations(
    body: list[Limitation], user: CurrentUser, session: Session
) -> list[Limitation]:
    """Replace all limitations. Health data: refused (403) without consent."""
    profile = await get_profile(session, user)
    if profile.health_consent_at is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail=CONSENT_REQUIRED)
    joints = set(get_catalogue().vocab.joints)
    severities = [s.value for s in get_rules().rule_set.limitation_severities if s.value != "none"]
    errors, seen = [], set()
    for i, lim in enumerate(body):
        if lim.joint not in joints:
            errors.append({"loc": ["body", i, "joint"], "msg": f"must be one of {sorted(joints)}"})
        if lim.severity not in severities:
            errors.append({"loc": ["body", i, "severity"], "msg": f"must be one of {severities}"})
        if lim.joint in seen:
            errors.append({"loc": ["body", i, "joint"], "msg": "listed twice"})
        seen.add(lim.joint)
    if errors:
        raise _invalid(errors)
    await session.execute(delete(UserLimitation).where(UserLimitation.user_id == user.id))
    session.add_all(
        UserLimitation(user_id=user.id, joint=lim.joint, severity=lim.severity, note=lim.note)
        for lim in body
    )
    await session.commit()
    return await _limitations(session, user)


async def _prefs(session: AsyncSession, user: User) -> dict[str, str]:
    rows = await session.scalars(
        select(UserExercisePref).where(UserExercisePref.user_id == user.id)
    )
    return {r.exercise_id: r.pref for r in rows}


@router.get("/prefs", response_model=dict[str, str])
async def get_prefs(user: CurrentUser, session: Session) -> dict[str, str]:
    """Exercise id -> `like` / `dislike`. Exercises without a preference are left out."""
    return await _prefs(session, user)


@router.put("/prefs/{exercise_id}", response_model=dict[str, str])
async def set_pref(
    exercise_id: str, body: PrefUpdate, user: CurrentUser, session: Session
) -> dict[str, str]:
    if get_catalogue().get(exercise_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="exercise not found")
    await session.execute(
        delete(UserExercisePref).where(
            UserExercisePref.user_id == user.id, UserExercisePref.exercise_id == exercise_id
        )
    )
    if body.pref is not None:
        session.add(UserExercisePref(user_id=user.id, exercise_id=exercise_id, pref=body.pref))
    await session.commit()
    return await _prefs(session, user)


async def _rests(session: AsyncSession, user: User) -> dict[str, int]:
    rows = await session.scalars(
        select(UserExerciseRest).where(UserExerciseRest.user_id == user.id)
    )
    return {r.exercise_id: r.rest_sec for r in rows}


@router.get("/rest", response_model=dict[str, int])
async def get_rests(user: CurrentUser, session: Session) -> dict[str, int]:
    """TASK-017: exercise id -> the rest (s) the user chose on Today (display and timer only)."""
    return await _rests(session, user)


@router.put("/rest/{exercise_id}", response_model=dict[str, int])
async def set_rest(
    exercise_id: str, body: RestUpdate, user: CurrentUser, session: Session
) -> dict[str, int]:
    if get_catalogue().get(exercise_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="exercise not found")
    await session.execute(
        delete(UserExerciseRest).where(
            UserExerciseRest.user_id == user.id, UserExerciseRest.exercise_id == exercise_id
        )
    )
    if body.rest_sec is not None:
        session.add(UserExerciseRest(user_id=user.id, exercise_id=exercise_id,
                                     rest_sec=body.rest_sec))  # fmt: skip
    await session.commit()
    return await _rests(session, user)


@router.get("/export")
async def export(user: CurrentUser, session: Session) -> dict[str, Any]:
    """All of the user's data as JSON (architecture §8; TASK-023: the content of
    `vector-export.json`)."""
    await get_profile(session, user)
    return await build_export(session, user)


@router.get("/export.zip")
async def export_zip_file(user: CurrentUser, session: Session) -> Response:
    """TASK-023 "Download my data": `vector-export.json` + `sets.csv` in a ZIP. Only this
    user's data, also for an admin."""
    await get_profile(session, user)
    data = await build_export(session, user)
    name = f"vector-export-{datetime.now(UTC).date().isoformat()}.zip"
    return Response(
        export_zip(data),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{name}"',
                 "Cache-Control": "no-store"},
    )  # fmt: skip


def _check_password(request: Request, user: User, manager: UserManager, password: str) -> None:
    """The current password, counted like a sign-in (per IP and account, TASK-020)."""
    keys = (ip_key(client_ip(request)), account_key(user.email))
    if wait := login_throttle.wait(*keys):
        raise too_many(wait)
    verified, _ = manager.password_helper.verify_and_update(password, user.hashed_password)
    if not verified:
        login_throttle.failure(*keys)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="PASSWORD_INCORRECT")


_user_and_token = fastapi_users.authenticator.current_user_token(active=True)


@router.post("/password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    body: PasswordChange,
    request: Request,
    user_token: Annotated[tuple[User, str], Depends(_user_and_token)],
    session: Session,
    manager: Annotated[UserManager, Depends(get_user_manager)],
    background: BackgroundTasks,
) -> None:
    """TASK-023: change the password (current one needed). The user's other sessions are
    logged out; this one stays. Phase 2: a short notice by mail (when email is on)."""
    user, token = user_token
    _check_password(request, user, manager, body.current_password)
    try:
        await manager.validate_password(body.new_password, user)
    except InvalidPasswordException as exc:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail={"code": "PASSWORD_INVALID", "reason": exc.reason},
        ) from None
    db_user = await session.get(User, user.id)
    assert db_user is not None
    db_user.hashed_password = manager.password_helper.hash(body.new_password)
    ended = await end_sessions(session, user.id, keep=token)
    await session.commit()
    logger.info("Password of %s changed; %d other session(s) logged out", user.id, ended)
    sender.queue(background, notices.password_changed(user.email))


class LoggedOut(BaseModel):
    ended: int  # how many other sessions were logged out


@router.post("/sessions/logout-others", response_model=LoggedOut)
async def logout_others(
    user_token: Annotated[tuple[User, str], Depends(_user_and_token)], session: Session
) -> LoggedOut:
    """TASK-024: end every session of the user except this one (the code the password change
    uses). No mail. A closed account has no session left to call this with (401)."""
    user, token = user_token
    if not logout_others_limit.hit(str(user.id)):
        raise too_many(600)
    ended = await end_sessions(session, user.id, keep=token)
    await session.commit()
    logger.info("%s logged out %d other session(s)", user.id, ended)
    return LoggedOut(ended=ended)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def delete_account(
    body: PasswordConfirm,
    request: Request,
    user: CurrentUser,
    session: Session,
    response: Response,
    manager: Annotated[UserManager, Depends(get_user_manager)],
    background: BackgroundTasks,
) -> None:
    """TASK-023: close the account (password needed). It is disabled at once (every session
    logged out, no sign-in) and deleted for good with all its data after 7 days
    (app/profiles/purge.py); until then the admin can restore it. The last admin can't. Phase 2:
    the user gets the purge date by mail (when email is on)."""
    _check_password(request, user, manager, body.password)
    if user.is_superuser and await active_admins(session) <= 1:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="LAST_ADMIN")
    db_user = await session.get(User, user.id)
    assert db_user is not None
    now = datetime.now(UTC)
    db_user.deleted_at = now
    db_user.purge_after = now + DELETION_GRACE
    db_user.is_active = False
    await end_sessions(session, user.id)
    await session.commit()
    logger.info("Account %s closed; purge after %s", user.id, db_user.purge_after.isoformat())
    tz = await clock.user_timezone(session, user.id)
    sender.queue(background, notices.account_closed(user.email, db_user.purge_after, tz))
    transport._set_logout_cookie(response)
