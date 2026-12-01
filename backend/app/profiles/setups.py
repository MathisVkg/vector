"""What an equipment setup can do: equipment ids, best support, achievable loads.

Pure function over the setup's items, so the API and (later) the planner share it.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from app.profiles.loads import PlateStack, achievable_loads
from app.rules.models import Stability

STABILITY_ORDER = list(Stability)


@dataclass(frozen=True)
class Item:
    equipment_id: str
    quantity: int
    details: dict[str, Any]


@dataclass(frozen=True)
class SetupCapabilities:
    equipment: tuple[str, ...]
    support: Stability | None
    dumbbell_pair: tuple[float, ...]
    dumbbell_single: tuple[float, ...]
    kettlebell: tuple[float, ...]


def dumbbell_loads(quantity: int, details: dict[str, Any]) -> tuple[tuple[float, ...], ...]:
    """(pair, single) loads for one dumbbell item (details already validated)."""
    plates = [PlateStack(kg=p["kg"], count=p["count"]) for p in details.get("plates", [])]
    loads = achievable_loads(
        details["handle_kg"], plates, details.get("max_plates_per_side"), handles=quantity
    )
    return loads.pair, loads.single


def setup_capabilities(items: Iterable[Item]) -> SetupCapabilities:
    items = list(items)
    equipment = sorted({i.equipment_id for i in items})
    supports = [
        Stability(i.details["stability"])
        for i in items
        if i.equipment_id == "support" and "stability" in i.details
    ]
    best = max(supports, key=STABILITY_ORDER.index) if supports else None
    pair: tuple[float, ...] = ()
    single: tuple[float, ...] = ()
    dumbbell = next((i for i in items if i.equipment_id == "dumbbell"), None)
    if dumbbell is not None:
        pair, single = dumbbell_loads(dumbbell.quantity, dumbbell.details)
    kettlebell = tuple(
        sorted(
            {round(float(w), 2) for i in items if i.equipment_id == "kettlebell"
             for w in i.details.get("weights_kg", [])}
        )
    )  # fmt: skip
    return SetupCapabilities(
        equipment=tuple(equipment),
        support=best,
        dumbbell_pair=pair,
        dumbbell_single=single,
        kettlebell=kettlebell,
    )
