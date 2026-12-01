"""Achievable dumbbell loads (rules §8.1). Pure functions, no database.

A dumbbell is a handle plus plates loaded symmetrically: both sides carry the same plates, so
plates are used in pairs and a plate without a partner can't be used.

- **single**: one dumbbell may use the whole plate inventory, limited by `max_plates_per_side`.
- **pair**: two dumbbells with the same load; the plates are shared, each plate used at most
  once in total. The two dumbbells may use different plates as long as the loads match.

All arithmetic is in integer grams so results are exact; loads are returned in kg rounded to
0.01. Besides the loads, the `*_loadings` functions return one plate arrangement per load (the
plates on one side), which the tests use to check symmetry and the inventory.
"""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

Side = tuple[int, ...]  # plate weights in grams on one side, sorted descending


@dataclass(frozen=True)
class PlateStack:
    kg: float
    count: int


@dataclass(frozen=True)
class DumbbellLoads:
    pair: tuple[float, ...]
    single: tuple[float, ...]


def grams(kg: float) -> int:
    return round(kg * 1000)


def kilograms(g: int) -> float:
    return round(g / 1000, 2)


def plate_pairs(plates: Iterable[PlateStack]) -> dict[int, int]:
    """Usable pairs per plate weight (grams): rows with the same kg are merged first."""
    counts: Counter[int] = Counter()
    for p in plates:
        if p.count > 0 and grams(p.kg) > 0:
            counts[grams(p.kg)] += p.count
    return {g: n // 2 for g, n in sorted(counts.items(), reverse=True) if n // 2 > 0}


def single_loadings(
    handle_kg: float, plates: Iterable[PlateStack], max_plates_per_side: int | None = None
) -> dict[int, Side]:
    """Load in grams -> plates on one side, for one dumbbell using the whole inventory."""
    limit = max_plates_per_side
    # side sum -> (plate count, side); keeping the fewest plates per sum is enough, because a
    # sum reached with fewer plates can always be extended at least as far under the limit.
    states: dict[int, tuple[int, Side]] = {0: (0, ())}
    for g, pairs in plate_pairs(plates).items():
        nxt: dict[int, tuple[int, Side]] = {}
        for total, (count, side) in states.items():
            for n in range(pairs + 1):
                if limit is not None and count + n > limit:
                    break
                key = total + n * g
                cand = (count + n, side + (g,) * n)
                if key not in nxt or cand[0] < nxt[key][0]:
                    nxt[key] = cand
        states = nxt
    handle = grams(handle_kg)
    return {handle + 2 * total: side for total, (_, side) in sorted(states.items())}


def pair_loadings(
    handle_kg: float, plates: Iterable[PlateStack], max_plates_per_side: int | None = None
) -> dict[int, tuple[Side, Side]]:
    """Load in grams -> (side of dumbbell A, side of dumbbell B) with equal sums."""
    limit = max_plates_per_side
    pairs = plate_pairs(plates)
    # What is still available after each plate type, to prune states that can't balance.
    remaining: list[int] = []
    rest = 0
    for g, n in reversed(list(pairs.items())):
        rest += g * n
        remaining.append(rest)
    remaining.reverse()
    remaining.append(0)

    # (sum A, sum B, count A, count B) -> (side A, side B); counts only matter with a limit
    State = tuple[int, int, int, int]
    states: dict[State, tuple[Side, Side]] = {(0, 0, 0, 0): ((), ())}
    for i, (g, available) in enumerate(pairs.items()):
        nxt: dict[State, tuple[Side, Side]] = {}
        for (sa, sb, ca, cb), (side_a, side_b) in states.items():
            for na in range(available + 1):
                for nb in range(available - na + 1):
                    if limit is not None and (ca + na > limit or cb + nb > limit):
                        continue
                    a, b = sa + na * g, sb + nb * g
                    if abs(a - b) > remaining[i + 1]:
                        continue  # the remaining plates can't make the sides equal
                    sides = (side_a + (g,) * na, side_b + (g,) * nb)
                    if limit is None:
                        # A and B are interchangeable: keep the lighter one first, and swap
                        # the stored sides with it so they keep matching the sums.
                        if a > b:
                            a, b, sides = b, a, (sides[1], sides[0])
                        key: State = (a, b, 0, 0)
                    else:
                        key = (a, b, ca + na, cb + nb)
                    if key not in nxt:
                        nxt[key] = sides
        states = nxt
    handle = grams(handle_kg)
    out: dict[int, tuple[Side, Side]] = {}
    for (sa, sb, _, _), sides in states.items():
        if sa == sb:
            out.setdefault(handle + 2 * sa, sides)
    return dict(sorted(out.items()))


def achievable_loads(
    handle_kg: float,
    plates: Iterable[PlateStack],
    max_plates_per_side: int | None = None,
    handles: int = 2,
) -> DumbbellLoads:
    """Sorted pair / single loads in kg. A pair needs two handles, a single one."""
    plates = list(plates)
    pair = pair_loadings(handle_kg, plates, max_plates_per_side) if handles >= 2 else {}
    single = single_loadings(handle_kg, plates, max_plates_per_side) if handles >= 1 else {}
    return DumbbellLoads(
        pair=tuple(kilograms(g) for g in pair),
        single=tuple(kilograms(g) for g in single),
    )
