"""The Ascent (the way back up after Dad's Note): ``Level`` 0x00342EF0 and its room pass 0x00341E60.

A floor of the Ascent has the same stage seed as the floor that was played on the way down. After the two Level::Init
draws the level RNG gives the layout generator's seed; the generator grows ``12 - stage`` rooms (+2 on Hard, +6 if
the floor was XL), with at least two dead ends, in the shapes the ``36.backwards`` list has for that chapter. Then,
each with the next level draw as its placement seed:

1. the boss room(s) of the floor on the way down, same layout (the first in the farthest dead end that fits, an XL
   floor's second one grown next to it);
2. its Treasure Room(s), same layouts, in the next dead ends that fit;
3. every other room in the generator's order: the start room an "Exit" layout (subtype 0, difficulty 0), the rest
   ``36.backwards`` layouts of the chapter's subtype (difficulty 1..10, 15 on Hard) that fit the room's doors, each
   picked with its own placement seed.

The backwards list's weights carry over between the Ascent floors (``run.generate`` climbs the chapter's second
floor first). Checked against 13 dumped Ascent floors of 8ZEQ W8F8, PY70 RQEL and J0Q6 PE83: 153 of 153 rooms with
their cell, layout and placement seed. Not done: the Ascent's first floor after Mom (Mausoleum / Gehenna II).
"""

from __future__ import annotations

from ..core.rng import IsaacRng
from .floor import LEVEL_RNG_SHIFT, MAX_ATTEMPTS, AttemptRecord, FloorNotGenerated, FloorResult, RunState
from .floor_start import FloorStart
from .grid import RoomShape, door_target, grid_index
from .layout import LayoutRoom, LevelGenerator
from .plan import FloorPlan, FloorRoom, take_end_room
from .room_pool import RoomCatalog, RoomQuery, pick_room
from .special_rooms import BOSS, TREASURE, FloorRules, SpecialRooms

ASCENT_STAGE = 36  # RoomConfig stage of the Ascent's rooms
_START = (6, 6)
_REQUIRED_DEAD_ENDS = 2
_EXIT_SUBTYPE = 0
# Chapter (by level stage) -> the backwards rooms' subtype: the RoomConfig stage of the chapter's first floor.
_CHAPTER_SUBTYPE = {1: 1, 2: 1, 3: 4, 4: 4, 5: 7, 6: 7}
_ALT_CHAPTER_SUBTYPE = {1: 27, 2: 27, 3: 29, 4: 29, 5: 31, 6: 31}  # Downpour / Mines / Mausoleum lists


def ascent_room_count(level_stage: int, difficulty: str, is_xl: bool, alt_path: bool = False) -> int:
    stage = level_stage + alt_path
    return 12 - stage + (2 if difficulty == "HARD" else 0) + (6 if is_xl else 0)


def generate_ascent(run: RunState, start: FloorStart, rules: FloorRules, catalog: RoomCatalog, original: FloorResult,
                    *, alt_path: bool = False) -> FloorResult:
    level = IsaacRng(start.stage_seed, LEVEL_RNG_SHIFT, strict=True)
    level.next(), level.next()  # Level::Init
    generator = LevelGenerator(level.next())
    subtype = (_ALT_CHAPTER_SUBTYPE if alt_path else _CHAPTER_SUBTYPE)[rules.level_stage]
    shapes = 0
    for entry in catalog.group(ASCENT_STAGE, 0, 1):
        if entry.subtype == subtype:
            shapes |= 1 << entry.layout.shape
    target = ascent_room_count(rules.level_stage, rules.difficulty, rules.is_xl, alt_path)
    max_difficulty = 15 if rules.difficulty == "HARD" else 10
    first_boss = original.rooms[original.specials.boss_room]
    bosses = [first_boss.entry] + [room.entry for room in original.rooms
                                   if room.room_type == BOSS and room.entry is not None and room is not first_boss]
    treasures = [room.entry for room in original.rooms if room.room_type == TREASURE and room.entry is not None]
    attempts: list[AttemptRecord] = []
    for number in range(1, MAX_ATTEMPTS + 1):
        level_start, generator_start = level.state, generator.rng.state
        generator.generate(target, _REQUIRED_DEAD_ENDS, shapes, LayoutRoom(*_START, RoomShape.ROOMSHAPE_1x1))
        if len(generator.dead_ends) < _REQUIRED_DEAD_ENDS:
            attempts.append(AttemptRecord("Topology dead-end requirement", False, target, level_start, level.state,
                                          generator_start, generator.rng.state))
            if number >= 10 and number % 5 == 0 and target < 64:
                target += 1
            continue
        plan = FloorPlan.from_generator(generator, level)
        result = _fill(plan, rules, catalog, run, bosses, treasures, subtype, max_difficulty)
        attempts.append(AttemptRecord("accepted" if result else "Ascent rooms", True, target, level_start, level.state,
                                      generator_start, generator.rng.state))
        if result is not None:
            boss_room = result
            pool_state = run.bosses.rngs[rules.room_stage].state
            specials = SpecialRooms(original.specials.boss, boss_room, plan.rooms[boss_room].entry)
            specials.treasure_rooms = [room.index for room in plan.rooms if room.room_type == TREASURE]
            return FloorResult(start, rules, plan, specials, attempts, pool_state)
    raise FloorNotGenerated(f"no accepted Ascent layout for level stage {start.level_stage}")


def _grow_next_to(plan: FloorPlan, boss_room: int, entry) -> int:
    """An XL floor's second boss room (0x5B0B00 / 0x5B0180 / 0x5B0440 / 0x5AF980): the first spot next to the first
    boss room with the layout's shape, free, touching no other room, whose doors the layout has. Unlike the way down
    the candidates are not shuffled (8ZEQ W8F8 Basement XL)."""

    plan.sync_generator()
    generator = plan.generator
    options = generator.candidates_around(boss_room, force_big_rooms=True)
    placed_index = -1
    for option in options:
        if int(option.shape) != entry.shape or not generator.is_free((option.column, option.line), option.shape):
            continue
        if generator.neighbor_count(option.link) >= 2:
            continue
        doors = 0
        for slot in range(8):
            index = grid_index(door_target(option.column, option.line, option.shape, slot))
            if index >= 0 and generator.room_map[index] >= 0:
                doors |= 1 << slot
        if doors & entry.door_mask != doors:
            continue
        placed = generator.place(option)
        placed.dead_end = True
        placed_index = placed.index
        break
    for layout_room in generator.rooms:
        generator.refresh_doors(layout_room)
    for room in plan.rooms:
        room.doors = generator.rooms[room.index].doors
        room.neighbors = set(generator.rooms[room.index].neighbors)
    if placed_index >= 0:
        r = generator.rooms[placed_index]
        plan.rooms.append(FloorRoom(r.index, r.column, r.line, r.shape, r.parent_direction, r.link, r.distance, r.doors,
                                    set(r.neighbors)))
        plan.room_map[:] = generator.room_map
    return placed_index


def _fill(plan: FloorPlan, rules: FloorRules, catalog: RoomCatalog, run: RunState, bosses: list, treasures: list,
          subtype: int, max_difficulty: int) -> int | None:
    """Place the saved rooms, then pick every other room; the first boss room's index, None when a room fails."""

    level = plan.level_rng
    boss_room = -1
    for number, entry in enumerate(bosses):
        if number == 0:
            room = take_end_room(plan, entry)
        else:
            room = _grow_next_to(plan, boss_room, entry)
        if room < 0:
            return None
        plan.rooms[room].assign(entry, level.next())
        if number == 0:
            boss_room = room
    for entry in treasures:
        room = take_end_room(plan, entry)
        if room < 0:
            return None
        plan.rooms[room].assign(entry, level.next())
    for room_id in list(plan.non_dead_ends) + list(plan.dead_ends):  # the order the ordinary rooms are filled in
        room = plan.rooms[room_id]
        if room.entry is not None:
            continue
        seed = level.next()
        if (room.column, room.line) == _START:
            query = RoomQuery(ASCENT_STAGE, 1, subtype=_EXIT_SUBTYPE, shape=int(room.shape), required_doors=room.doors & 0xFF,
                              min_difficulty=0, max_difficulty=0)
        else:
            query = RoomQuery(ASCENT_STAGE, 1, subtype=subtype, shape=int(room.shape), required_doors=room.doors & 0xFF,
                              min_difficulty=1, max_difficulty=max_difficulty)
        entry = pick_room(catalog, run.weights, query, seed)
        if entry is None:
            return None
        room.assign(entry, seed)
    return boss_room
