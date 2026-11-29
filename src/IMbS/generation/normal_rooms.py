"""Layouts for every room still without one (``0x0033CB5D..0x0033CF06``)."""

from __future__ import annotations

from dataclasses import replace

from ..core.rng import IsaacRng
from .floor_start import room_difficulty_range
from .plan import FloorPlan
from .room_pool import RoomCatalog, RoomQuery, RoomWeights, pick_room
from .special_rooms import FloorRules

START_GRID_INDEX = 84
START_ROOM_VARIANT = 2  # "Start Room" in the special rooms file


def start_room_entry(catalog: RoomCatalog, rules: FloorRules | None = None):
    if rules is not None and rules.level_stage == 11:
        # The Dark Room / Chest start in variant 0 of their own list (the ordinary rooms then ask for variant 1 on).
        matches = [entry for entry in catalog.group(rules.room_stage, 0, 1) if entry.variant == 0]
        if len(matches) == 1:
            return matches[0]
    matches = [entry for entry in catalog.group(0, 0, 1) if entry.variant == START_ROOM_VARIANT]
    if len(matches) != 1:
        raise LookupError("the special rooms file must contain exactly one start room (variant 2)")
    return matches[0]


def fill_normal_rooms(plan: FloorPlan, rules: FloorRules, catalog: RoomCatalog, weights: RoomWeights) -> bool:
    """False if some room fits no layout; the whole floor attempt is then retried."""

    base_min, maximum = room_difficulty_range(rules.difficulty, rules.level_stage, rules.is_xl)
    order = list(plan.non_dead_ends) + list(plan.dead_ends)
    start_entry = start_room_entry(catalog, rules)
    start_room = None
    state_before_first_pick = None
    level = plan.level_rng

    filled: list[int] = []  # in fill order, the start room included (exe vector [ebp-0x104])
    for room_id in order:
        room = plan.rooms[room_id]
        filled.append(room_id)
        if room.grid_index == START_GRID_INDEX:
            room.assign(start_entry)
            start_room = room
            continue
        # 1 in 8 rooms on Hard may also use the easy layouts (checked before the draw).
        minimum = 1 if base_min > 1 and level.state & 7 == 0 else base_min
        if state_before_first_pick is None:
            state_before_first_pick = level.state
        seed = level.next()
        query = RoomQuery(
            rules.room_stage, 1, subtype=0, shape=int(room.shape), required_doors=room.doors & 0xFF,
            min_difficulty=minimum, max_difficulty=maximum, min_variant=1 if rules.level_stage == 11 else 0,
        )
        entry = pick_room(catalog, weights, query, seed)
        if entry is None and minimum > 1 and rules.level_stage == 11:
            # Nothing fits the floor's difficulty band: the easy layouts are taken rather than the floor thrown away.
            # Finding nothing costs no draw, so the second try starts from the same seed and the level RNG is untouched.
            # Only the Dark Room / Chest: doing it everywhere scores the same against the game's own room walks and
            # costs G36A T0JJ Dross II, whose walk nothing has recorded yet.
            entry = pick_room(catalog, weights, replace(query, min_difficulty=1), seed)
        if entry is None:
            return False
        plan.assign(room_id, entry, seed)

    if start_room is not None and state_before_first_pick is not None:
        start_room.placement_seed = state_before_first_pick
    for _ in range(len(plan.rooms) - len(order)):  # one draw per room that already had a layout
        level.next()
    if plan.alt_extra_rooms > 0:
        _swap_in_alt_rooms(plan, rules, catalog, weights, filled, base_min, maximum)
    return True


_ALT_SHUFFLE_SHIFT = 41


def _swap_in_alt_rooms(plan: FloorPlan, rules: FloorRules, catalog: RoomCatalog, weights: RoomWeights,
                       filled: list[int], base_min: int, maximum: int) -> None:
    """Downpour/Dross II (1 room) and Mines/Ashpit II with a mineshaft (2 rooms): ordinary rooms get subtype-1 layouts.

    exe 0x33CDDC..0x33D11B: the filled rooms are shuffled with an RNG copied from the level RNG, then walked in that
    order (the start room skipped); each room whose shape and doors fit a subtype-1 layout of the floor's list gets
    it and keeps its placement seed.
    """

    rng = IsaacRng(plan.level_rng.state, _ALT_SHUFFLE_SHIFT)
    rooms = list(filled)
    for i in range(len(rooms) - 1, 0, -1):
        j = rng.random_int(i + 1)
        rooms[i], rooms[j] = rooms[j], rooms[i]
    left = plan.alt_extra_rooms
    for room_id in rooms:
        if left <= 0:
            break
        room = plan.rooms[room_id]
        if room.grid_index == START_GRID_INDEX:
            continue
        minimum = 1 if base_min > 1 and rng.state & 7 == 0 else base_min
        query = RoomQuery(rules.room_stage, 1, subtype=1, shape=int(room.shape), required_doors=room.doors & 0xFF,
                          min_difficulty=minimum, max_difficulty=maximum)
        entry = pick_room(catalog, weights, query, rng.next())
        if entry is None:
            entry = pick_room(catalog, weights, replace(query, min_difficulty=1, max_difficulty=10), rng.next())
        if entry is not None:
            left -= 1
            room.assign(entry)
