"""RoomConfig: picking a concrete room layout from the ``.stb`` lists by weight.

Every pick draws from a private RNG seeded by the caller and, by default,
divides the picked layout's weight by 10 for the rest of the run, so the same
layouts rarely repeat.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field, replace
from typing import Iterable

from ..core.rng import MASK32, IsaacRng
from ..game_data.rooms import RoomLayout

PICK_RNG_SHIFT = 7
ANY_SHAPE = 13


_F32 = struct.Struct("<f")


def f32(value: float) -> float:
    """Round to binary32, the precision the game does weight arithmetic in."""

    return _F32.unpack(_F32.pack(value))[0]


EXACT_DOORS_BIAS = f32(9.99)
WEIGHT_DECAY = f32(0.1)
MINIMUM_WEIGHT = f32(1.0e-7)

# Door slot of each door position stored in .stb files (coordinates without the wall border).
_DOOR_SLOT_BY_POSITION = {
    1: {(-1, 3): 0, (6, -1): 1, (13, 3): 2, (6, 7): 3},
    2: {(-1, 3): 0, (13, 3): 2},
    3: {(6, -1): 1, (6, 7): 3},
    4: {(-1, 3): 0, (6, -1): 1, (13, 3): 2, (6, 14): 3, (-1, 10): 4, (13, 10): 6},
    5: {(-1, 3): 0, (6, -1): 1, (13, 3): 2, (6, 14): 3, (-1, 10): 4, (13, 10): 6},
    6: {(-1, 3): 0, (6, -1): 1, (26, 3): 2, (6, 7): 3, (19, -1): 5, (19, 7): 7},
    7: {(-1, 3): 0, (26, 3): 2},
    8: {(-1, 3): 0, (6, -1): 1, (26, 3): 2, (6, 14): 3, (-1, 10): 4, (19, -1): 5, (26, 10): 6, (19, 14): 7},
    # L shapes: the inner corner uses interior coordinates (12/13, 6/7).
    9: {(12, 3): 0, (6, 6): 1, (26, 3): 2, (6, 14): 3, (-1, 10): 4, (19, -1): 5, (26, 10): 6, (19, 14): 7},
    10: {(-1, 3): 0, (6, -1): 1, (13, 3): 2, (6, 14): 3, (-1, 10): 4, (19, 6): 5, (26, 10): 6, (19, 14): 7},
    11: {(-1, 3): 0, (6, -1): 1, (26, 3): 2, (6, 7): 3, (12, 10): 4, (19, -1): 5, (26, 10): 6, (19, 14): 7},
    12: {(-1, 3): 0, (6, -1): 1, (26, 3): 2, (6, 14): 3, (-1, 10): 4, (19, -1): 5, (13, 10): 6, (19, 7): 7},
}


def shape_door_mask(shape: int) -> int:
    """Every door slot a room of that shape has, as a mask: what a layout needs to carry whatever door
    the floor opens there."""

    slots = _DOOR_SLOT_BY_POSITION.get(shape)
    if slots is None:
        raise ValueError(f"unsupported room shape {shape}")
    mask = 0
    for slot in slots.values():
        mask |= 1 << slot
    return mask


def layout_door_mask(layout: RoomLayout) -> int:
    """Bit per door slot the layout has a door in."""

    slots = _DOOR_SLOT_BY_POSITION.get(layout.shape)
    if slots is None:
        raise ValueError(f"unsupported room shape {layout.shape} in {layout.name!r}")
    mask = 0
    for door in layout.doors:
        position = (door.grid_x - 1, door.grid_y - 1)
        if position not in slots:
            raise ValueError(f"unexpected door position {position} for shape {layout.shape} in {layout.name!r}")
        if door.exists:
            mask |= 1 << slots[position]
    return mask


@dataclass(frozen=True, order=True)
class RoomKey:
    """Which list (RoomConfig stage, mode) and which entry of it."""

    stage: int
    mode: int
    index: int
    # A key is made once per room file entry and then looked up in RoomWeights on every candidate of every pick,
    # so its hash is worked out once instead of building a tuple each time.
    _hash: int = field(init=False, compare=False, repr=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "_hash", hash((self.stage, self.mode, self.index)))

    def __hash__(self) -> int:
        return self._hash


@dataclass(frozen=True)
class RoomEntry:
    key: RoomKey
    layout: RoomLayout
    weight: float  # initial, binary32
    door_mask: int
    # The layout's own numbers, copied in rather than read through a property: pick_room asks every candidate for
    # them, which came to over three million property calls per floor.
    room_type: int = field(init=False, compare=False, repr=False)
    variant: int = field(init=False, compare=False, repr=False)
    subtype: int = field(init=False, compare=False, repr=False)
    shape: int = field(init=False, compare=False, repr=False)
    difficulty: int = field(init=False, compare=False, repr=False)

    def __post_init__(self) -> None:
        layout = self.layout
        for name in ("room_type", "variant", "subtype", "shape", "difficulty"):
            object.__setattr__(self, name, getattr(layout, name))


def room_entries(layouts: Iterable[RoomLayout], stage: int, mode: int = 0) -> tuple[RoomEntry, ...]:
    return tuple(
        RoomEntry(RoomKey(stage, mode, index), layout, f32(layout.weight), layout_door_mask(layout))
        for index, layout in enumerate(layouts)
    )


class RoomCatalog:
    """All loaded entries, grouped by (stage, mode, room type) in file order."""

    def __init__(self, entries: Iterable[RoomEntry] = ()) -> None:
        self._groups: dict[tuple[int, int, int], list[RoomEntry]] = {}
        self._by_stage: dict[int, list[RoomEntry]] = {}
        self.add(entries)

    def add(self, entries: Iterable[RoomEntry]) -> None:
        for entry in entries:
            self._groups.setdefault((entry.key.stage, entry.key.mode, entry.room_type), []).append(entry)
            self._by_stage.setdefault(entry.key.stage, []).append(entry)

    def group(self, stage: int, mode: int, room_type: int) -> list[RoomEntry]:
        return self._groups.get((stage, mode, room_type), [])

    def stage_entries(self, stage: int) -> list[RoomEntry]:
        return self._by_stage.get(stage, [])

    def find(self, key: RoomKey) -> RoomEntry:
        for entry in self._by_stage.get(key.stage, []):
            if entry.key == key:
                return entry
        raise KeyError(key)


class RoomWeights:
    """Current weights; entries never picked keep their initial weight."""

    def __init__(self, weights: dict[RoomKey, float] | None = None) -> None:
        self.values: dict[RoomKey, float] = dict(weights or {})

    def copy(self) -> "RoomWeights":
        return RoomWeights(self.values)

    def reset(self, entries: Iterable[RoomEntry]) -> None:
        for entry in entries:
            self.values[entry.key] = entry.weight

    def of(self, entry: RoomEntry) -> float:
        return self.values.get(entry.key, entry.weight)


@dataclass(frozen=True)
class RoomQuery:
    stage: int
    room_type: int
    subtype: int = -1  # -1: any
    shape: int = ANY_SHAPE
    required_doors: int = 0
    min_difficulty: int = 1
    max_difficulty: int = 10
    min_variant: int = 0
    max_variant: int = MASK32
    mode: int = 0
    reduce_weight: bool = True


def _total(entries: Iterable[RoomEntry], weights: RoomWeights) -> float:
    # f32 and RoomWeights.of spelled out: the sum runs over every candidate of every pick, and the two calls per
    # entry cost more than the arithmetic. The rounding is the same -- binary32 after each addition, as the game.
    pack, unpack, values = _F32.pack, _F32.unpack, weights.values
    total = 0.0
    for entry in entries:
        total = unpack(pack(total + values.get(entry.key, entry.weight)))[0]
    return total


VOID_ROOM_STAGE = 26
# On The Void every pick from a floor list takes the rooms of stages 1..17 except the Blue Womb, in that order, and
# allows difficulty up to 20 (GetRandomRoom 0x42C907); the special rooms list (stage 0) is used as it is.
VOID_STAGES = tuple(stage for stage in range(1, 18) if stage != 13)
_VOID_MAX_DIFFICULTY = 20


def pick_room(catalog: RoomCatalog, weights: RoomWeights, query: RoomQuery, seed: int) -> RoomEntry | None:
    """``RoomConfig::GetRandomRoom``. None if nothing matches (no RNG is used then)."""

    stages, max_difficulty = (query.stage,), query.max_difficulty
    if query.stage == VOID_ROOM_STAGE:
        stages, max_difficulty = VOID_STAGES, _VOID_MAX_DIFFICULTY
    # The query's fields as locals: this filter runs over every entry of the list on each of the ~2500 picks a
    # floor makes, and an attribute lookup per field per entry was a measurable part of generating one.
    shape, subtype, doors = query.shape, query.subtype, query.required_doors
    min_variant, max_variant = query.min_variant, query.max_variant
    min_difficulty, mode, room_type = query.min_difficulty, query.mode, query.room_type
    candidates = [
        entry
        for stage in stages
        for entry in catalog.group(stage, mode, room_type)
        if (shape == ANY_SHAPE or entry.shape == shape)
        and (subtype == -1 or entry.subtype == subtype)
        and min_variant <= entry.variant <= max_variant
        and min_difficulty <= entry.difficulty <= max_difficulty
        and doors & entry.door_mask == doors
    ]
    total = _total(candidates, weights)
    if not candidates or not total > 0.0:
        return None

    rng = IsaacRng(seed, PICK_RNG_SHIFT, strict=True)
    roll = rng.random_float()
    pool, pool_total = candidates, total
    if doors:
        exact = [entry for entry in candidates if entry.door_mask == doors]
        if exact:
            # Layouts with exactly the requested doors are strongly preferred.
            exact_total = _total(exact, weights)
            if rng.random_float() < f32(f32(exact_total / total) * EXACT_DOORS_BIAS):
                pool, pool_total = exact, exact_total

    threshold = f32(roll * pool_total)
    pack, unpack, values = _F32.pack, _F32.unpack, weights.values
    cumulative = 0.0
    for entry in pool:
        cumulative = unpack(pack(cumulative + values.get(entry.key, entry.weight)))[0]
        if threshold < cumulative:
            if query.reduce_weight:
                weights.values[entry.key] = max(f32(weights.of(entry) * WEIGHT_DECAY), MINIMUM_WEIGHT)
            return entry
    return None


def pick_room_or_fallback(
    catalog: RoomCatalog, weights: RoomWeights, query: RoomQuery, seed: int, fallback_stage: int
) -> RoomEntry | None:
    """Try the floor's own list, then the fallback stage (special rooms), with the same seed."""

    return pick_room(catalog, weights, query, seed) or pick_room(
        catalog, weights, replace(query, stage=fallback_stage), seed
    )
