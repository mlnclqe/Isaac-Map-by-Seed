"""Home (level stage 13): a fixed map, not grown (``Level`` 0x0034DE30), rooms from ``35.home.stb``.

Isaac's bedroom in the middle, a hallway below it, the living room, a second hallway, Mom's bedroom and the closet.
After the two Level::Init draws the level RNG gives the generator seed, one pick seed per room, then one placement
seed per room, in the order below (room dumps of 8ZEQ W8F8, PY70 RQEL, J0Q6 PE83). The off-grid rooms picked after
them (Dogma, The Beast, ...) are not on the map.
"""

from __future__ import annotations

from ..core.rng import IsaacRng
from .bosses import BossPick
from .floor import LEVEL_RNG_SHIFT, AttemptRecord, FloorResult, RunState
from .floor_start import FloorStart
from .grid import RoomShape
from .layout import LayoutRoom, LevelGenerator
from .plan import FloorPlan
from .room_pool import RoomCatalog, RoomQuery, pick_room
from .special_rooms import FloorRules, SpecialRooms

HOME_LEVEL, HOME_STAGE = 13, 35  # level stage, RoomConfig stage
_UP, _RIGHT, _LEFT, _DOWN = 1, 2, 0, 3
# (column, line, generator shape, link column, link line, direction, layout shape, layout subtype); start room first.
_ROOMS = (
    (6, 6, RoomShape.ROOMSHAPE_1x1, -1, -1, -1, 1, 0),  # Isaac's Bedroom
    (6, 7, RoomShape.ROOMSHAPE_1x2, 6, 7, _DOWN, 5, 1),  # Hallway
    (5, 8, RoomShape.ROOMSHAPE_1x2, 5, 8, _LEFT, 4, 3),  # Living Room
    (4, 7, RoomShape.ROOMSHAPE_1x2, 4, 8, _LEFT, 5, 1),  # Hallway
    (4, 6, RoomShape.ROOMSHAPE_1x1, 4, 6, _UP, 1, 2),  # Mom's Bedroom
    (7, 7, RoomShape.ROOMSHAPE_IH, 7, 7, _RIGHT, 2, 10),  # Closet
)


class HomeLayoutMissing(LookupError):
    pass


def generate_home(run: RunState, start: FloorStart, rules: FloorRules, catalog: RoomCatalog) -> FloorResult:
    level = IsaacRng(start.stage_seed, LEVEL_RNG_SHIFT, strict=True)
    level.next(), level.next()  # Level::Init
    generator = LevelGenerator(level.next())
    for column, line, shape, link_column, link_line, direction, _shape, _subtype in _ROOMS:
        link = (column, line) if link_column < 0 else (link_column, link_line)
        generator.place(LayoutRoom(column, line, shape, parent_direction=direction, parent_slot=direction, link=link,
                                   distance=0 if direction < 0 else 1))
    generator.find_dead_ends()
    plan = FloorPlan.from_generator(generator, level)
    entries = []
    for *_placement, shape, subtype in _ROOMS:
        # The default difficulty range keeps out the "Dogma Test" living room (variant 1000, difficulty 0).
        query = RoomQuery(HOME_STAGE, 1, subtype=subtype, shape=shape)
        entries.append(pick_room(catalog, run.weights, query, level.next()))
    if any(entry is None for entry in entries):
        raise HomeLayoutMissing("35.home.stb lacks one of Home's rooms")
    for room, entry in zip(plan.rooms, entries):
        room.assign(entry, level.next())
        room.shape = RoomShape(entry.shape)  # the hallways are narrow (IIV) on the same two cells as the generator's 1x2

    pool_state = run.bosses.rngs[rules.room_stage].state
    living_room = 2
    specials = SpecialRooms(BossPick(0, -1, pool_state), living_room, entries[living_room])
    record = AttemptRecord("accepted", True, len(plan.rooms) - 1, start.level_rng_draws[1], level.state,
                           start.generator_seed, generator.rng.state)
    return FloorResult(start, rules, plan, specials, [record], pool_state)
