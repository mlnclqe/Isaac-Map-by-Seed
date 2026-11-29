"""The Blue Womb (level stage 9): a fixed map, not grown (``Level`` 0x0034A500).

Start room (tall) in the middle, a Shop below it, a Treasure Room on each side
and Hush's 2x2 boss room above. Only the layouts are picked, from ``13.blue womb.stb``.
"""

from __future__ import annotations

from ..core.rng import IsaacRng
from .bosses import BossPick, fixed_boss
from .floor import LEVEL_RNG_SHIFT, AttemptRecord, FloorResult, RunState
from .floor_start import FloorStart
from .grid import RoomShape
from .layout import LayoutRoom, LevelGenerator
from .plan import FloorPlan
from .room_pool import RoomCatalog, RoomQuery, pick_room
from .special_rooms import TAINTED_KEEPER, FloorRules, SpecialRooms

BLUE_WOMB_STAGE = 13  # RoomConfig stage
# (column, line, shape, direction from the start room, room type); the start room comes first.
_ROOMS = (
    (6, 6, RoomShape.ROOMSHAPE_1x2, -1, 1),
    (6, 8, RoomShape.ROOMSHAPE_1x1, 3, 2),  # Shop
    (7, 7, RoomShape.ROOMSHAPE_1x1, 2, 4),  # Treasure Room
    (5, 7, RoomShape.ROOMSHAPE_1x1, 0, 4),  # Treasure Room
    (6, 4, RoomShape.ROOMSHAPE_2x2, 1, 5),  # Hush
)


class BlueWombLayoutMissing(LookupError):
    pass


def generate_blue_womb(run: RunState, start: FloorStart, rules: FloorRules, catalog: RoomCatalog) -> FloorResult:
    level = IsaacRng(start.stage_seed, LEVEL_RNG_SHIFT, strict=True)
    level.next(), level.next()  # Level::Init
    generator = LevelGenerator(level.next())
    for column, line, shape, direction, _type in _ROOMS:
        link = (column, line) if shape != RoomShape.ROOMSHAPE_2x2 else (column, line + 1)
        generator.place(LayoutRoom(column, line, shape, parent_direction=direction, link=link,
                                   distance=0 if direction < 0 else 1))
    generator.find_dead_ends()
    plan = FloorPlan.from_generator(generator, level)
    rooms = plan.rooms

    start_entry = next((entry for entry in catalog.group(BLUE_WOMB_STAGE, 0, 1) if entry.variant == 0), None)
    shop_subtype = 100 if rules.player.character == TAINTED_KEEPER else 0
    entries = [start_entry]
    for room, (_column, _line, shape, _direction, room_type) in zip(rooms[1:], _ROOMS[1:]):
        query = RoomQuery(BLUE_WOMB_STAGE, room_type, subtype=shop_subtype if room_type == 2 else -1, shape=int(shape),
                          required_doors=room.doors & 0xFF, min_difficulty=1, max_difficulty=10)
        entries.append(pick_room(catalog, run.weights, query, level.next()))
    if any(entry is None for entry in entries):
        raise BlueWombLayoutMissing("13.blue womb.stb lacks a start, shop, treasure or boss layout")
    for room, entry in zip(rooms, entries):
        room.assign(entry, level.next())

    boss_id = fixed_boss(rules.level_stage, rules.stage_type) or 63
    pool_state = run.bosses.rngs[rules.room_stage].state
    boss_room = len(rooms) - 1
    specials = SpecialRooms(BossPick(boss_id, rules.room_stage, pool_state), boss_room, entries[-1])
    specials.treasure_rooms = [2, 3]
    specials.shop_room = 1
    record = AttemptRecord("accepted", True, len(rooms) - 1, start.level_rng_draws[1], level.state,
                           start.generator_seed, generator.rng.state)
    return FloorResult(start, rules, plan, specials, [record], pool_state)
