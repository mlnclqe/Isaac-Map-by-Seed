"""Greed / Greedier floors: a fixed map (``Level`` 0x00343550), rooms from ``rooms/greed/``.

Not checked against the game yet (no dumps). Level::Init draws the same two level-RNG values as on a normal floor
(the curse roll uses the Normal chances, Labyrinth never applies), then:

* Greed stages 1..6: generator seed; rooms added at fixed cells (LevelGenerator add_room 0x5ADD30); a Super Secret
  Room grown next to a shuffled room (0x5ADDF0); then one pick seed per room -- start (floor list, 1x2), Shop
  (2x1, special rooms), two Treasure Rooms (not on The Shop floor; a RandomInt(100) roll each before its seed),
  Curse Room, the exit room (type 23), Super Secret -- and one placement seed per existing room in the same order.
* Stage 7 (Ultra Greed): start (variant 0), a 1x1 boss room (variants 0..999) and Ultra Greed's tall room (variant 1000),
  all from ``25.ultra greed``.
"""

from __future__ import annotations

from ..core.rng import IsaacRng
from .bosses import BossPick
from .floor import LEVEL_RNG_SHIFT, AttemptRecord, FloorResult, RunState
from .floor_start import FloorStart
from .grid import RoomShape
from .layout import LayoutRoom, LevelGenerator
from .plan import FloorPlan
from .room_pool import RoomCatalog, RoomQuery, pick_room, pick_room_or_fallback
from .special_rooms import FloorRules, SpecialRooms

SHOP_FLOOR, ULTRA_GREED_FLOOR = 6, 7
ULTRA_GREED_STAGE = 25
ULTRA_GREED_BOSS = 62
START, SHOP, TREASURE, CURSE, EXIT, SUPER_SECRET, BOSS = 1, 2, 4, 10, 23, 8, 5
_UP, _RIGHT, _LEFT, _DOWN = 1, 2, 0, 3
# (column, line, shape, link column, link line, direction, room type); the start room first.
_GREED_ROOMS = (
    (6, 6, RoomShape.ROOMSHAPE_1x2, -1, -1, -1, START),
    (5, 5, RoomShape.ROOMSHAPE_2x1, 6, 5, _UP, SHOP),
    (7, 7, RoomShape.ROOMSHAPE_1x1, 7, 7, _RIGHT, TREASURE),
    (7, 6, RoomShape.ROOMSHAPE_1x1, 7, 6, _RIGHT, TREASURE),
    (5, 6, RoomShape.ROOMSHAPE_1x1, 5, 6, _LEFT, CURSE),
    (6, 8, RoomShape.ROOMSHAPE_1x1, 6, 8, _DOWN, EXIT),
)
_ULTRA_GREED_ROOMS = (
    (6, 6, RoomShape.ROOMSHAPE_1x1, -1, -1, -1, START),
    (6, 5, RoomShape.ROOMSHAPE_1x1, 6, 5, _UP, BOSS),
    (6, 3, RoomShape.ROOMSHAPE_1x2, 6, 4, _UP, BOSS),
)
_TREASURE_ROLL = 100
_EXTRA_DRAWS = 12  # level seeds stored for later (Level+0x18338)


class GreedLayoutMissing(LookupError):
    pass


def _add_rooms(generator: LevelGenerator, rooms) -> list[LayoutRoom]:
    placed = []
    for column, line, shape, link_column, link_line, direction, _type in rooms:
        link = (column, line) if link_column < 0 else (link_column, link_line)
        placed.append(generator.place(LayoutRoom(column, line, shape, parent_direction=direction, parent_slot=direction,
                                                 link=link, distance=0 if direction < 0 else 1)))
    return placed


def _grow_super_secret(generator: LevelGenerator) -> LayoutRoom | None:
    """0x5ADDF0: shuffle the room indices, then the first 1x1 spot next to a room that touches only one room."""

    order = list(range(len(generator.rooms)))
    for index in range(len(order) - 1, 0, -1):
        other = generator.rng.next() % (index + 1)
        order[index], order[other] = order[other], order[index]
    for room_index in order:
        for option in generator.candidates_around(room_index, force_big_rooms=True):
            if option.shape != RoomShape.ROOMSHAPE_1x1:
                continue
            if generator.is_free((option.column, option.line), option.shape) and generator.neighbor_count(option.link) < 2:
                return generator.place(option)
    return None


def generate_greed(run: RunState, start: FloorStart, rules: FloorRules, catalog: RoomCatalog) -> FloorResult:
    level = IsaacRng(start.stage_seed, LEVEL_RNG_SHIFT, strict=True)
    level.next(), level.next()  # Level::Init
    generator_seed = level.next()
    generator = LevelGenerator(generator_seed)
    generator.allowed_shapes = (1 << 13) - 1  # the constructor allows every shape (0x5ADB85)
    ultra = rules.level_stage == ULTRA_GREED_FLOOR
    layout = _ULTRA_GREED_ROOMS if ultra else tuple(
        room for room in _GREED_ROOMS if not (rules.level_stage == SHOP_FLOOR and room[6] == TREASURE))
    _add_rooms(generator, layout)
    types = [room[6] for room in layout]
    super_secret = None if ultra else _grow_super_secret(generator)
    if super_secret is not None:
        types.append(SUPER_SECRET)
    for room in generator.rooms:
        generator.refresh_doors(room)
    generator.find_dead_ends()
    plan = FloorPlan.from_generator(generator, level)
    rooms = plan.rooms

    entries = []
    if ultra:
        fixed = lambda room_type, variant: next((e for e in catalog.group(ULTRA_GREED_STAGE, 0, room_type)  # noqa: E731
                                                 if e.variant == variant), None)
        entries.append(fixed(START, 0))
        entries.append(pick_room(catalog, run.weights, RoomQuery(ULTRA_GREED_STAGE, BOSS, shape=1, min_variant=0,
                                                                 max_variant=999, required_doors=rooms[1].doors & 0xFF,
                                                                 min_difficulty=1, max_difficulty=10), level.next()))
        entries.append(fixed(BOSS, 1000))
    else:
        for room, room_type in zip(rooms, types):
            doors = room.doors & 0xFF
            if room_type == START:
                query = RoomQuery(rules.room_stage, START, shape=int(room.shape), required_doors=doors,
                                  min_difficulty=1, max_difficulty=10)
                entries.append(pick_room(catalog, run.weights, query, level.next()))
            elif room_type == TREASURE:
                level.random_int(_TREASURE_ROLL)  # the Silver Treasure Room roll; needs items not modelled
                query = RoomQuery(rules.room_stage, TREASURE, subtype=0, shape=1, required_doors=doors,
                                  min_difficulty=1, max_difficulty=10)
                entries.append(pick_room_or_fallback(catalog, run.weights, query, level.next(), 0))
            elif room_type != SUPER_SECRET:
                query = RoomQuery(0, room_type, shape=int(room.shape), required_doors=doors, min_difficulty=1,
                                  max_difficulty=10)
                entries.append(pick_room(catalog, run.weights, query, level.next()))
        # The Super Secret pick is made even without its room.
        seed = level.next()
        if super_secret is not None:
            query = RoomQuery(0, SUPER_SECRET, shape=1, required_doors=rooms[-1].doors & 0xFF, min_difficulty=1,
                              max_difficulty=10)
            entries.append(pick_room(catalog, run.weights, query, seed))
    if any(entry is None for entry in entries):
        raise GreedLayoutMissing(f"no Greed layout for one of the rooms of stage {rules.level_stage}")
    for room, entry in zip(rooms, entries):
        room.assign(entry, level.next())
    if not ultra:
        for _ in range(_EXTRA_DRAWS):
            level.next()

    boss_room = len(rooms) - 1 if ultra else types.index(EXIT)
    pool_state = 0
    specials = SpecialRooms(BossPick(ULTRA_GREED_BOSS if ultra else 0, -1, pool_state), boss_room, entries[boss_room])
    if not ultra:
        specials.treasure_rooms = [i for i, room_type in enumerate(types) if room_type == TREASURE]
        specials.shop_room = types.index(SHOP)
        if super_secret is not None:
            specials.super_secret_rooms = [len(rooms) - 1]
    record = AttemptRecord("accepted", True, len(rooms) - 1, start.level_rng_draws[1], level.state, generator_seed,
                           generator.rng.state)
    return FloorResult(start, rules, plan, specials, [record], pool_state)
