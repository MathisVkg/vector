"""Equipment setups (e.g. Home, Gym): exactly one is active per user once one exists."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import ValidationError
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_async_session
from app.exercises import get_catalogue
from app.profiles.schemas import (
    REPEATABLE,
    Capabilities,
    DumbbellPreview,
    LoadsRead,
    SetupCreate,
    SetupItemIn,
    SetupItemRead,
    SetupRead,
    SetupRename,
    SupportRead,
    details_errors,
    validate_details,
)
from app.profiles.setups import Item, dumbbell_loads, setup_capabilities
from app.profiles.tables import EquipmentSetup, SetupItem, User
from app.profiles.users import CurrentUser, current_user

router = APIRouter(tags=["setups"], dependencies=[Depends(current_user)])

Session = Annotated[AsyncSession, Depends(get_async_session)]


async def _owned(session: AsyncSession, user: User, setup_id: int) -> EquipmentSetup:
    setup = await session.get(EquipmentSetup, setup_id)
    if setup is None or setup.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="setup not found")
    return setup


async def _items(session: AsyncSession, setup_id: int) -> list[SetupItem]:
    rows = await session.scalars(
        select(SetupItem).where(SetupItem.setup_id == setup_id).order_by(SetupItem.id)
    )
    return list(rows)


async def _read(session: AsyncSession, setup: EquipmentSetup) -> SetupRead:
    return SetupRead(
        id=setup.id,
        name=setup.name,
        is_active=setup.is_active,
        created_at=setup.created_at,
        items=[
            SetupItemRead(
                id=i.id, equipment_id=i.equipment_id, quantity=i.quantity, details=i.details
            )
            for i in await _items(session, setup.id)
        ],
    )


async def _activate(session: AsyncSession, user: User, setup_id: int) -> None:
    # Two statements, in this order, so the "one active setup" index never sees two.
    await session.execute(
        update(EquipmentSetup)
        .where(EquipmentSetup.user_id == user.id, EquipmentSetup.id != setup_id)
        .values(is_active=False)
    )
    await session.execute(
        update(EquipmentSetup).where(EquipmentSetup.id == setup_id).values(is_active=True)
    )


@router.get("/setups", response_model=list[SetupRead])
async def list_setups(user: CurrentUser, session: Session) -> list[SetupRead]:
    rows = await session.scalars(
        select(EquipmentSetup).where(EquipmentSetup.user_id == user.id).order_by(EquipmentSetup.id)
    )
    return [await _read(session, s) for s in rows.all()]


@router.post("/setups", status_code=status.HTTP_201_CREATED, response_model=SetupRead)
async def create_setup(body: SetupCreate, user: CurrentUser, session: Session) -> SetupRead:
    """Create a setup. The user's first setup becomes the active one."""
    count = await session.scalar(
        select(func.count()).select_from(EquipmentSetup).where(EquipmentSetup.user_id == user.id)
    )
    setup = EquipmentSetup(user_id=user.id, name=body.name, is_active=not count)
    session.add(setup)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, detail="SETUP_NAME_EXISTS") from None
    return await _read(session, setup)


@router.get("/setups/active/capabilities", response_model=Capabilities)
async def active_capabilities(user: CurrentUser, session: Session) -> Capabilities:
    """Capabilities of the active setup (404 when the user has no setup yet)."""
    setup = await session.scalar(
        select(EquipmentSetup).where(
            EquipmentSetup.user_id == user.id, EquipmentSetup.is_active.is_(True)
        )
    )
    if setup is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="NO_ACTIVE_SETUP")
    return await _capabilities(session, setup)


@router.get("/setups/{setup_id}", response_model=SetupRead)
async def get_setup(setup_id: int, user: CurrentUser, session: Session) -> SetupRead:
    return await _read(session, await _owned(session, user, setup_id))


@router.patch("/setups/{setup_id}", response_model=SetupRead)
async def rename_setup(
    setup_id: int, body: SetupRename, user: CurrentUser, session: Session
) -> SetupRead:
    setup = await _owned(session, user, setup_id)
    setup.name = body.name
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, detail="SETUP_NAME_EXISTS") from None
    return await _read(session, setup)


@router.delete("/setups/{setup_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_setup(setup_id: int, user: CurrentUser, session: Session) -> None:
    """Delete a setup and its items. Deleting the active one activates the oldest other one."""
    setup = await _owned(session, user, setup_id)
    was_active = setup.is_active
    await session.execute(delete(EquipmentSetup).where(EquipmentSetup.id == setup_id))
    if was_active:
        other = await session.scalar(
            select(EquipmentSetup.id)
            .where(EquipmentSetup.user_id == user.id)
            .order_by(EquipmentSetup.id)
            .limit(1)
        )
        if other is not None:
            await _activate(session, user, other)
    await session.commit()


@router.post("/setups/{setup_id}/activate", response_model=SetupRead)
async def activate_setup(setup_id: int, user: CurrentUser, session: Session) -> SetupRead:
    setup = await _owned(session, user, setup_id)
    await _activate(session, user, setup.id)
    await session.commit()
    await session.refresh(setup)
    return await _read(session, setup)


@router.put("/setups/{setup_id}/items", response_model=SetupRead)
async def replace_items(
    setup_id: int, body: list[SetupItemIn], user: CurrentUser, session: Session
) -> SetupRead:
    """Replace all items. Details are validated per equipment type; only `support` may repeat."""
    setup = await _owned(session, user, setup_id)
    known = set(get_catalogue().vocab.equipment)
    errors: list[dict] = []
    seen: set[str] = set()
    clean: list[SetupItemIn] = []
    for i, item in enumerate(body):
        if item.equipment_id not in known:
            errors.append(
                {
                    "loc": ["body", i, "equipment_id"],
                    "msg": f"unknown equipment {item.equipment_id!r}",
                }
            )
            continue
        if item.equipment_id in seen and item.equipment_id not in REPEATABLE:
            errors.append({"loc": ["body", i, "equipment_id"], "msg": "listed twice"})
        seen.add(item.equipment_id)
        try:
            details = validate_details(item.equipment_id, item.details)
        except ValidationError as exc:
            errors += details_errors(exc, f"body.{i}.details")
            continue
        clean.append(item.model_copy(update={"details": details}))
    if errors:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=errors)
    await session.execute(delete(SetupItem).where(SetupItem.setup_id == setup.id))
    session.add_all(
        SetupItem(
            setup_id=setup.id,
            equipment_id=item.equipment_id,
            quantity=item.quantity,
            details=item.details,
        )
        for item in clean
    )
    await session.commit()
    return await _read(session, setup)


async def _capabilities(session: AsyncSession, setup: EquipmentSetup) -> Capabilities:
    items = await _items(session, setup.id)
    caps = setup_capabilities(Item(i.equipment_id, i.quantity, i.details) for i in items)
    return Capabilities(
        setup_id=setup.id,
        name=setup.name,
        equipment=list(caps.equipment),
        support=caps.support,
        supports=[SupportRead(stability=s, label=label) for s, label in caps.supports],
        loads=LoadsRead(
            dumbbell_pair=list(caps.dumbbell_pair),
            dumbbell_single=list(caps.dumbbell_single),
            kettlebell=list(caps.kettlebell),
            barbell=list(caps.barbell),
        ),
    )


@router.get("/setups/{setup_id}/capabilities", response_model=Capabilities)
async def capabilities(setup_id: int, user: CurrentUser, session: Session) -> Capabilities:
    """Available equipment ids, best support stability and achievable loads (rules §8.1)."""
    return await _capabilities(session, await _owned(session, user, setup_id))


@router.post("/loads/dumbbell", response_model=LoadsRead)
async def preview_dumbbell_loads(body: DumbbellPreview) -> LoadsRead:
    """Achievable loads for unsaved dumbbell details (live preview in the setup editor)."""
    pair, single = dumbbell_loads(body.quantity, body.details.model_dump(exclude_none=True))
    return LoadsRead(dumbbell_pair=list(pair), dumbbell_single=list(single), kettlebell=[])
