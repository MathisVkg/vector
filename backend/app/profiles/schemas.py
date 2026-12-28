"""API schemas for profiles, limitations, preferences and equipment setups.

Value ranges that come from the training rules (sessions per week, session minutes, goal modes,
levels, finisher settings, severities) are checked in `validate_profile` against the loaded
rules, not hard-coded here.
"""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, ValidationError

from app.rules.models import Stability

Name = Annotated[str, Field(min_length=1, max_length=60)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# --- profile ----------------------------------------------------------------------------


class ProfileRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    display_name: str
    goal_mode: str  # the default goal's mode (set with `goal_id`)
    goal_id: str | None = None  # TASK-014: the default goal of the Plan sheet
    level: str
    sessions_per_week: int
    max_session_min: int
    finisher: str
    bodyweight_kg: float | None
    units: Literal["metric"]
    locale: Literal["en"]
    health_consent_at: datetime | None
    rest_mode: Literal["planned", "shorter", "longer"] = "planned"  # TASK-017 "Rest times"
    timezone: str | None = None  # TASK-017: None = not set (Europe/Brussels applies)
    # TASK-021: the mobility settings (`/me/mobility` changes them); None = never set (off)
    mobility: dict | None = None
    # TASK-023: the first-login steps were done or skipped
    onboarding_done: bool = True


class ProfileUpdate(Strict):
    """Partial update; omitted fields stay unchanged."""

    display_name: str | None = Field(default=None, min_length=1, max_length=80)
    goal_mode: str | None = None  # kept for old clients; `goal_id` sets it too
    goal_id: str | None = Field(default=None, max_length=40)
    level: str | None = None
    sessions_per_week: int | None = None
    max_session_min: int | None = None
    finisher: str | None = None
    bodyweight_kg: float | None = Field(default=None, gt=20, lt=400)
    units: Literal["metric"] | None = None
    locale: Literal["en"] | None = None
    rest_mode: Literal["planned", "shorter", "longer"] | None = None
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    onboarding_done: bool | None = None  # TASK-023: true = the first-login steps are done


class RestUpdate(Strict):
    """TASK-017: the rest chosen for an exercise; null = back to the plan's rest."""

    rest_sec: int | None = Field(ge=15, le=600)


class ConsentUpdate(Strict):
    consent: bool


class Limitation(Strict):
    joint: str
    severity: str
    note: str | None = Field(default=None, max_length=500)


class MeRead(BaseModel):
    id: uuid.UUID
    email: str
    is_superuser: bool
    profile: ProfileRead


class PrefUpdate(Strict):
    pref: Literal["like", "dislike"] | None


class PasswordConfirm(Strict):
    password: str


class PasswordChange(Strict):
    """TASK-023: Profile → Change password."""

    current_password: str
    new_password: str


# --- auth / admin -------------------------------------------------------------------------


class LoginBody(Strict):
    email: EmailStr
    password: str


class RegisterBody(Strict):
    """TASK-023: the invite link's token (only its hash is stored) and the new account."""

    token: str = Field(min_length=1, max_length=200)
    name: str | None = Field(default=None, min_length=1, max_length=80)
    email: EmailStr
    password: str


class TokenBody(Strict):
    token: str = Field(min_length=1, max_length=200)


class TokenCheck(BaseModel):
    """What an invite / reset link page shows: a form (pending) or one sentence."""

    state: Literal["pending", "used", "expired", "revoked", "invalid"]
    email: str | None = None  # invite bound to an address: prefilled and locked
    expires_at: datetime | None = None


class ResetBody(Strict):
    token: str = Field(min_length=1, max_length=200)
    password: str


class InviteCreate(Strict):
    email: EmailStr | None = None
    note: str | None = Field(default=None, max_length=80)


InviteStatus = Literal["pending", "used", "expired", "revoked"]


class InviteRead(BaseModel):
    id: int
    email: str | None
    note: str | None
    created_at: datetime
    expires_at: datetime
    used_at: datetime | None
    used_by_email: str | None
    revoked_at: datetime | None
    status: InviteStatus


class LinkRead(BaseModel):
    """A new link, shown once: `url` from PUBLIC_URL, or None (the browser adds its origin to
    `path`)."""

    url: str | None
    path: str
    expires_at: datetime


class InviteCreated(InviteRead):
    link: LinkRead
    emailed: bool = False  # TASK-023 phase 2: the link was also sent to the invite's address


class ForgotBody(BaseModel):
    email: EmailStr


class AuthOptions(BaseModel):
    password_reset_by_email: bool  # the login page shows "Forgot password?"


UserState = Literal["active", "deletion_pending", "inactive"]


class UserListItem(BaseModel):
    id: uuid.UUID
    email: str
    display_name: str | None
    is_superuser: bool
    is_active: bool
    created_at: datetime
    # TASK-023
    last_login_at: datetime | None = None
    deleted_at: datetime | None = None
    purge_after: datetime | None = None
    state: UserState = "active"


# --- equipment setups ---------------------------------------------------------------------


class Plate(Strict):
    kg: float = Field(gt=0, le=100)
    count: int = Field(ge=0, le=100)


class DumbbellDetails(Strict):
    handle_kg: float = Field(ge=0, le=50)
    plates: list[Plate] = Field(default_factory=list, max_length=20)
    max_plates_per_side: int | None = Field(default=None, ge=1, le=50)


class KettlebellDetails(Strict):
    weights_kg: list[Annotated[float, Field(gt=0, le=100)]] = Field(min_length=1, max_length=30)


class BarbellDetails(Strict):
    bar_kg: float = Field(gt=0, le=50)
    plates: list[Plate] = Field(default_factory=list, max_length=20)


class SupportDetails(Strict):
    stability: Stability
    # what it is, e.g. "Sofa extension" or "Chair" (shown in the setup and in capabilities)
    label: str | None = Field(default=None, min_length=1, max_length=40)


class NoDetails(Strict):
    pass


DETAILS: dict[str, type[Strict]] = {
    "dumbbell": DumbbellDetails,
    "kettlebell": KettlebellDetails,
    "barbell": BarbellDetails,
    "support": SupportDetails,
}
# Several items of the same equipment are allowed only for supports (e.g. sofa low + chair medium).
REPEATABLE = {"support"}


def validate_details(equipment_id: str, details: dict[str, Any]) -> dict[str, Any]:
    """Validated, normalised details for one equipment type. Raises ValidationError."""
    model = DETAILS.get(equipment_id, NoDetails)
    return model.model_validate(details).model_dump(exclude_none=True)


class SetupItemIn(Strict):
    equipment_id: str
    quantity: int = Field(default=1, ge=1, le=20)
    details: dict[str, Any] = Field(default_factory=dict)


class SetupItemRead(BaseModel):
    id: int
    equipment_id: str
    quantity: int
    details: dict[str, Any]


class SetupCreate(Strict):
    name: Name


class SetupRename(Strict):
    name: Name


class SetupRead(BaseModel):
    id: int
    name: str
    is_active: bool  # the default setup
    created_at: datetime
    items: list[SetupItemRead]
    archived: bool = False  # TASK-026
    in_use: bool = False  # TASK-026: a plan or block uses it: archive instead of delete


class LoadsRead(BaseModel):
    """Achievable loads in kg (rules §8.1)."""

    dumbbell_pair: list[float]
    dumbbell_single: list[float]
    kettlebell: list[float]
    barbell: list[float] = []


class SupportRead(BaseModel):
    stability: Stability
    label: str | None = None


class Capabilities(BaseModel):
    setup_id: int
    name: str
    equipment: list[str]  # available equipment ids (incl. `support` when a support exists)
    support: Stability | None  # best support stability, None without a support
    supports: list[SupportRead] = []  # every support with its stability and label
    loads: LoadsRead


class DumbbellPreview(Strict):
    quantity: int = Field(default=2, ge=1, le=20)
    details: DumbbellDetails


def details_errors(exc: ValidationError, prefix: str) -> list[dict[str, Any]]:
    """Pydantic errors with `loc` prefixed, for a 422 response that points at the item."""
    return [
        {"loc": [prefix, *err["loc"]], "msg": err["msg"], "type": err["type"]}
        for err in exc.errors()
    ]
