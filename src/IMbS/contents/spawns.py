"""From a room's placement seed to the entities that actually spawn in it.

- ``Level::PlaceRoom`` / ``RoomDescriptor::InitSeeds``: RNG(placement seed, 12)
  gives the decoration, spawn and award seeds.
- ``Room::Init``: RNG(spawn seed, 11) draws once per spawn point, in file order.
  The draw picks the weighted option; RNG(draw, 35).next() is the entity's
  InitSeed. Shopkeepers draw twice: 1 in 4 get coin eyes, and the second value
  % 9 + 1 is the skin.
- ``GridEntityRock::TryMerge``: neighbouring rocks may merge into big rocks.
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass
from typing import Sequence

from ..core.rng import MASK32, IsaacRng
from ..game_data.rooms import SpawnPoint
from ..generation.special_rooms import is_repentogon_build

_DESCRIPTOR_SHIFT = 12
_ROOM_SPAWN_SHIFT = 11
_ENTITY_SHIFT = 35
SHOPKEEPER = 17
_KEEPER_SKINS = 9
_COIN_EYES_OFFSET = 3  # keeper variant 0 -> 3, hanging keeper 1 -> 4
ROCK = 1000
_UNIT = 2.3283064365386963e-10  # 1 / 2^32


@dataclass(frozen=True)
class RoomSeeds:
    decoration: int
    spawn: int
    award: int


def room_seeds(placement_seed: int) -> RoomSeeds:
    rng = IsaacRng(placement_seed, _DESCRIPTOR_SHIFT)
    return RoomSeeds(rng.next(), rng.next(), rng.next())


DICE_ROOM = 21
_DICE_FLOOR_SHIFT = 35

# Minecarts are not in any room file except the mineshaft entrance's own one (965.10 at a fixed cell): the game
# puts one on every rail whose variant carries bit 4 or 5. The mineshaft's own rails (variant 64 and up) use those
# bits for their art instead and never carry a cart. Checked on all 25 rail rooms the mod dumped.
MINECART = 965
RAIL, RAIL_PIT = 6000, 6001
_MINESHAFT_RAIL = 64
_RAIL_CART_BITS = 0x30


def rail_carries_minecart(entity_type: int, variant: int) -> bool:
    return entity_type in (RAIL, RAIL_PIT) and variant < _MINESHAFT_RAIL and bool(variant & _RAIL_CART_BITS)


def dice_floor_face(placement_seed: int | None) -> int | None:
    """Pips (1-6) on a Dice Room's floor slab: effect 1000.76 with subtype RNG(spawn seed, 35).next() % 6 (exe 0x3F5A51).
    Checked against 6 in-game room dumps."""

    if placement_seed is None:
        return None
    return IsaacRng(room_seeds(placement_seed).spawn, _DICE_FLOOR_SHIFT).next() % 6 + 1


@dataclass(frozen=True)
class SpawnOutcome:
    point_index: int
    option_index: int
    entity_type: int
    variant: int
    subtype: int
    init_seed: int
    roll: int  # also the grid entity's own seed (Desc.SpawnSeed)


def _weighted_choice(roll: int, weights: Sequence[float]) -> int:
    total = sum(weights)
    if len(weights) <= 1 or total <= 0:
        return 0
    target = roll * _UNIT * total
    running = 0.0
    for index, weight in enumerate(weights):
        running += weight
        if target < running:
            return index
    return len(weights) - 1


def roll_spawns(spawn_seed: int, points: Sequence[SpawnPoint]) -> list[SpawnOutcome]:
    rng = IsaacRng(spawn_seed, _ROOM_SPAWN_SHIFT)
    outcomes = []
    for point_index, point in enumerate(points):
        roll = rng.next()
        if not point.options:
            continue
        option_index = _weighted_choice(roll, [option.weight for option in point.options])
        option = point.options[option_index]
        entity_rng = IsaacRng(roll, _ENTITY_SHIFT)
        variant, subtype = option.variant, option.subtype
        if option.entity_type == SHOPKEEPER and variant in (0, 1):
            coin_eyes = entity_rng.next() % 4 == 0
            init_seed = entity_rng.next()
            variant += _COIN_EYES_OFFSET if coin_eyes else 0
            subtype = init_seed % _KEEPER_SKINS + 1
        else:
            init_seed = entity_rng.next()
        outcomes.append(SpawnOutcome(point_index, option_index, option.entity_type, variant, subtype, init_seed, roll))
    return outcomes


# Room-file ids of the rocks a plain rock (1000) can turn into when the room is first entered.
# Poop: the room file has an id per kind, and the switch that spawns them (exe 0x3EE228, the jump table at VA
# 0x7EE700 / 0x7EE6D0) turns each into a grid entity of type 14 with its own variant. Only the plain one rolls.
POOP_KINDS = {1490: 1, 1494: 4, 1495: 2, 1496: 3, 1497: 5, 1498: 6, 1499: 7, 1500: 0, 1501: 11}
_POOP_IDS = {variant: file_id for file_id, variant in POOP_KINDS.items()}
PLAIN_POOP, CORN_POOP, CHARMING_POOP = 1500, 1495, 1501
_CORN_ODDS, _CHARMING_ODDS = 40, 100
# What a CORN poop rolls next, from its own RandomInt(40) (exe 0x3EE333, the jump table at VA 0x7EE768/0x7EE774):
# 1 or 2 golden, 5..7 rainbow, anything else stays corn.
_CORN_BECOMES = {1: 3, 2: 3, 5: 4, 6: 4, 7: 4}
CHARMING_POOP_ACHIEVEMENT = 605  # without it the 1-in-100 does nothing (exe 0x3EE2F8)
BLACK_POOP, MECONIUM, _MECONIUM_SHIFT = 1497, 91, 13
# Meconium (trinket 91, exe 0x3EE37E): whatever the chain decided, the poop turns black this often in 100 --
# by the trinket's multiplier, one copy / a golden one / both.
_MECONIUM_ODDS = {1: 33, 2: 66, 3: 100}
BOMB_ROCK, ALT_ROCK, TINTED_ROCK, SUPER_TINTED_ROCK = 1001, 1002, 1003, 1004
# A converted Fool's Gold rock has no room-file id of its own, so 1005 (unused by the game, whose grid ids skip
# 1005-1007) names it here; 1011 is the real id, which Mines and Ashpit layouts place directly.
GOLD_ROCK, LAYOUT_GOLD_ROCK = 1005, 1011
FOOLS_GOLD = 612  # the achievement that lets gold rocks appear at all (Mega Satan as Tainted Lilith)
_TINTED_ROOM_SHIFT = 17
_TINTED_CELL_SHIFT = 3
# Interior cells a tinted rock may be looked for in, per room shape: (x0, y0, x1, y1) with x1/y1 exclusive;
# L shapes have two rectangles (exe table 0xC35B80).
_TINTED_BOUNDS = {
    1: ((1, 1, 13, 7),), 2: ((1, 3, 13, 5),), 3: ((5, 1, 9, 7),), 4: ((1, 1, 13, 14),), 5: ((5, 1, 9, 14),),
    6: ((1, 1, 26, 7),), 7: ((1, 3, 26, 5),), 8: ((1, 1, 26, 14),),
    9: ((14, 1, 26, 7), (1, 8, 26, 14)), 10: ((1, 1, 13, 7), (1, 8, 26, 14)),
    11: ((1, 1, 26, 7), (14, 8, 26, 14)), 12: ((1, 1, 26, 7), (1, 8, 13, 14)),
}


def tinted_rock_cell(spawn_seed: int, shape: int, grid_width: int, *, hard: bool) -> int:
    """The one cell whose plain rock becomes tinted, or -1 (``Room::Init`` 0x3F390F, ``0x41ECC0``, ``0x41FB70``).

    On Hard (and Greedier) half the rooms get none. Otherwise a random interior cell is chosen; it only matters
    when the room file puts a plain rock there.
    """

    rng = IsaacRng(spawn_seed, _TINTED_ROOM_SHIFT)
    if rng.random_int(2 if hard else 1) != 0:
        return -1
    bounds = _TINTED_BOUNDS.get(shape)
    if bounds is None:
        return -1
    chooser = IsaacRng(rng.next(), _TINTED_CELL_SHIFT)
    if len(bounds) == 2:  # an L-shaped room: pick a rectangle by area, then a cell in it
        areas = [abs((x1 - x0) * (y1 - y0)) for x0, y0, x1, y1 in bounds]
        first = chooser.random_int(sum(areas)) < areas[0]
        x0, y0, x1, y1 = bounds[0] if first else bounds[1]
    else:
        x0, y0, x1, y1 = bounds[0]
    x = chooser.random_int(x1 - x0) + x0
    y = chooser.random_int(y1 - y0) + y0
    return y * grid_width + x


_GOLD_ROOM_SHIFT = 19
_GOLD_STAGES = (29, 30)  # Mines and Ashpit (their .stb numbers) get a bigger vein than every other floor
_DEGREES = 0.01745329238474369  # the game's binary32 pi/180


def _f32(value: float) -> float:
    return struct.unpack("<f", struct.pack("<f", value))[0]


def gold_rock_cells(decoration_seed: int, grid_width: int, grid_height: int, *, room_stage: int = 0) -> frozenset[int]:
    """The cells of the room's "gold vein", whose plain rocks become Fool's Gold rocks (exe 0x3EE247).

    Once the Fool's Gold achievement is unlocked, RNG(decoration seed, 19) gives one room in ten a vein: an
    ellipse with a random centre anywhere in the grid, a short and a long radius (each the sum of two draws) and
    a random rotation. Mines and Ashpit get a larger one. Cells are tested by their grid position, so the vein
    is the same for every rock in the room. Note the exe calls ``cos`` first and ``sin`` second but keeps them in
    the other order (0x3EE3EA), so the short axis runs along ``dx*sin + dy*cos``.

    **Which draw is which, and the build difference (settled 2026-10-23).** The exe multiplies the first draw by
    ``Room+0x10`` and the second by ``Room+0xc`` (0x3EDEB0..0x3EDF04) and subtracts the first product from the row,
    the second from the column (0x3EE020); ``Room+0xc`` is the divisor of the grid index, so it is the width. The
    two radii follow in the order short (its scale and its 0.3 are the same constant, 0x3EDF3F..0x3EDF6C) then long
    (0x3EDF71..0x3EDF9E), and last the angle. That is this function with ``repentogon_build()`` **off**, and the
    four vanilla dumps with a Fool's Gold rock agree, all four exactly.

    Under REPENTOGON **every pair of draws is consumed the other way round**: the first makes the column's centre
    and the second the row's, and the long radius is drawn before the short. The angle is a single draw and is not
    affected. Searched over all 128 combinations of (which draw makes which centre) x (which radius first) x (angle
    sign) x (reading the grid index by height instead of width) x (swapping the two axes) x (testing the cell's
    middle instead of its corner), scored against every rock in 6000 room dumps: this one names **all 34** gold
    rocks and puts a vein under no plain rock the game left alone, and the next best names 29 and invents 3. Before
    the radii were swapped too, this layer was those 29 -- the five it missed sat one cell outside the vein (1.09 to
    1.68 against the 1.0 the test allows) and three plain rocks fell just inside it.

    **It is not a difference between the two exe files** -- both binaries on disk are byte-identical from 0x3EDE60
    to 0x3EE100 (the first byte they differ in is at RVA 0x5061C0), there is no second copy of this code (the only
    other place that loads both 1.25 and 1.8 is RVA 0x6F090, which scales entity fields), and REPENTOGON does not
    hook ``Room::SpawnGridEntity`` for it (its one hook there refuses stairs under Curse of the Mist) nor mention it
    in its changelog. Swapping every pair is what a different evaluation order of the same source produces, so this
    is REPENTOGON running its own build of the function; for us it stays a measurement rather than a reading.
    """

    rng = IsaacRng(decoration_seed, _GOLD_ROOM_SHIFT)
    if rng.random_int(10) != 0:
        return frozenset()
    long_scale, short_scale = (1.8, 0.5) if room_stage in _GOLD_STAGES else (1.25, 0.3)
    if is_repentogon_build():  # every pair of draws the other way round, see the docstring
        centre_x = _f32(rng.random_float() * grid_width)
        centre_y = _f32(rng.random_float() * grid_height)
        long_ = _f32(_f32(rng.random_float() + rng.random_float()) * long_scale + 0.5)
        short = _f32(_f32(rng.random_float() + rng.random_float()) * short_scale + 0.3)
    else:
        centre_y = _f32(rng.random_float() * grid_height)
        centre_x = _f32(rng.random_float() * grid_width)
        short = _f32(_f32(rng.random_float() + rng.random_float()) * short_scale + 0.3)
        long_ = _f32(_f32(rng.random_float() + rng.random_float()) * long_scale + 0.5)
    angle = _f32(-_f32(rng.random_float() * 360.0) * _DEGREES)
    cosine, sine = math.cos(angle), math.sin(angle)
    cells = set()
    for cell in range(grid_width * grid_height):
        y, x = divmod(cell, grid_width)
        dx, dy = x - centre_x, y - centre_y
        along = (dx * sine + dy * cosine) / short
        across = (dx * cosine - dy * sine) / long_
        if along * along + across * across <= 1.0:
            cells.add(cell)
    return frozenset(cells)


def poop_kind(file_id: int, roll: int, unlocked, trinkets: dict[int, int] | None = None) -> int:
    """The poop this room-file id really spawns as: exe 0x3EE2A4..0x3EE373, off RNG(roll, 35) like a rock.

    A **plain** poop (1500) draws ``RandomInt(40)``: 0 makes it a Corn Poop (1495). Otherwise ``RandomInt(100)``
    == 0 makes it a Charming Poop (1501), which needs achievement 605 -- no dumped run of a save without it has
    ever held that variant. Then any **corn** poop, the room file's own as much as a rolled one, draws another
    ``RandomInt(40)``: 1 or 2 turn it golden (1496), 5 to 7 rainbow (1494), anything else leaves it corn. Every
    other id keeps the kind the file asked for.

    Measured on the 1923 dumped poops the comparison can pair up: 1905 matched before the corn follow-up was read
    and every one of the 18 that did not was a corn poop the game had turned golden or rainbow.

    Last of all, the trinket **Meconium** (91) turns the poop black whatever the chain decided -- including a kind
    the room file asked for, which is why a red poop can come out black. The roll is ``RandomInt(100)`` against
    33 / 66 / 100 by the trinket's multiplier, off an RNG of its own (shift 13) seeded with the chain's own state:
    the draws above have moved it, and a poop that drew nothing uses the spawn roll itself. 21 black poops of the
    walked run ``JYNP WZQ3`` (2026-10-16) are what settled it.
    """

    variant = POOP_KINDS.get(file_id)
    if variant is None:
        return file_id
    rng = IsaacRng(roll, _ENTITY_SHIFT)
    if variant == 0:
        if rng.random_int(_CORN_ODDS) == 0:
            variant = 2
        elif rng.random_int(_CHARMING_ODDS) == 0 and unlocked(CHARMING_POOP_ACHIEVEMENT):
            variant = POOP_KINDS[CHARMING_POOP]
    if variant == 2:
        variant = _CORN_BECOMES.get(rng.random_int(_CORN_ODDS), 2)
    meconium = (trinkets or {}).get(MECONIUM)
    if meconium and IsaacRng(rng.state, _MECONIUM_SHIFT).random_int(100) < _MECONIUM_ODDS.get(meconium, 33):
        variant = POOP_KINDS[BLACK_POOP]
    return _POOP_IDS[variant]


def converted_rock(roll: int, cell: int, tinted_cell: int, *, in_gold_vein: bool = False) -> int:
    """What a plain rock with this spawn roll becomes (``Room::SpawnGridEntity`` 0x3EE06D).

    ``RandomInt(1001)`` from RNG(roll, 35): the tinted cell becomes a tinted rock (1 in 20 super tinted), else
    below 10 a bomb rock, then a Fool's Gold rock inside the room's gold vein (``gold_rock_cells``), else below
    16 the floor's alt rock (urn, mushroom, skull, ...), else it stays a rock.
    """

    rng = IsaacRng(roll, _ENTITY_SHIFT)
    value = rng.random_int(1001)
    if cell == tinted_cell:
        return SUPER_TINTED_ROCK if rng.random_int(20) == 0 else TINTED_ROCK
    if value < 10:
        return BOMB_ROCK
    if in_gold_vein:
        return GOLD_ROCK
    if value < 16:
        return ALT_ROCK
    return ROCK


# Neighbour bits (right 1, down 2, diagonal 4) -> merged rock and its pieces (dx, dy, frame of "big").
_MERGED_ROCK = {1: "wide", 5: "wide", 2: "tall", 3: "tall", 6: "tall", 7: "square"}
_ROCK_PIECES = {
    "wide": ((0, 0, 0), (1, 0, 1)),
    "tall": ((0, 0, 2), (0, 1, 3)),
    "square": ((0, 0, 4), (1, 0, 5), (0, 1, 6), (1, 1, 7)),
}


def rock_frames(grid_width: int, rock_rolls: dict[int, int], decoration_seed: int) -> dict[int, tuple[str, int]]:
    """Cell index -> ("big", piece) for merged rocks or ("normal", frame 0..2).

    Rocks are visited in cell order. Each unmerged rock stays single 1 time in 4;
    otherwise its unmerged right/down/diagonal rock neighbours form a mask. A full
    mask keeps the 2x2 rock 1 time in 4 and otherwise becomes 7 - RandomInt(7).
    """

    frames: dict[int, tuple[str, int]] = {}
    for cell in sorted(rock_rolls):
        if cell in frames or not rock_rolls[cell]:
            continue
        rng = IsaacRng(rock_rolls[cell], _ENTITY_SHIFT)
        if rng.random_int(4) == 0:
            continue
        has_right = cell % grid_width + 1 < grid_width
        neighbours = ((1, cell + 1 if has_right else -1), (2, cell + grid_width), (4, cell + grid_width + 1 if has_right else -1))
        mask = 0
        for bit, other in neighbours:
            if other in rock_rolls and other not in frames:
                mask |= bit
        if mask == 7 and rng.random_int(4) != 0:
            mask = 7 - rng.random_int(7)
        shape = _MERGED_ROCK.get(mask)
        if shape is None:
            continue
        for dx, dy, piece in _ROCK_PIECES[shape]:
            frames[cell + dx + dy * grid_width] = ("big", piece)
    for cell in rock_rolls:
        if cell not in frames:
            rng = IsaacRng(((decoration_seed + cell) & MASK32) | 1, _ENTITY_SHIFT)
            frames[cell] = ("normal", rng.random_int(3))
    return frames
