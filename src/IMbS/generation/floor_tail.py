"""What an accepted floor does after its map is final (``0x0033D1D6..0x0033D925``).

It sets up the off-grid rooms (Error Room, Black Market, Crawlspace, Boss Rush,
Mega Satan, Blue Womb, Devil/Angel shop layouts). The map itself no longer
changes; what matters for the next floor is that these picks lower room weights.
"""

from __future__ import annotations

from ..core.rng import IsaacRng
from .room_pool import RoomCatalog, RoomQuery, RoomWeights, pick_room

LEVEL_RNG_SHIFT = 35
_SHOP_SHIFT = 19
_ANGEL_SHIFT = 20

# (grid index, room type, stage, subtype): Error Room, Black Market, Crawlspace,
# Boss Rush, Mega Satan boss room, Blue Womb entrance.
_OFF_GRID_ROOMS = ((-2, 3, 0, -1), (-6, 22, 0, -1), (-4, 16, 0, -1), (-5, 17, 0, -1), (-7, 5, 0, 55), (-8, 1, 13, 1))


def _off_grid_pick(rng: IsaacRng, catalog: RoomCatalog, weights: RoomWeights, room_type: int, stage: int, subtype: int) -> None:
    for _ in range(3):  # decoration / spawn / award seeds of the descriptor
        rng.next()
    blue_womb = stage == 13
    query = RoomQuery(stage, room_type, subtype=subtype, min_difficulty=0 if blue_womb else 1, max_difficulty=0 if blue_womb else 10)
    pick_room(catalog, weights, query, rng.next())


def run_floor_tail(level_rng_state: int, catalog: RoomCatalog, weights: RoomWeights) -> int:
    """Mutates ``weights``; returns the final level RNG state."""

    rng = IsaacRng(level_rng_state, LEVEL_RNG_SHIFT, strict=True)
    rng.next()  # two door-chance rolls; their doors only exist on later floors
    rng.next()
    for _grid_index, room_type, stage, subtype in _OFF_GRID_ROOMS:
        _off_grid_pick(rng, catalog, weights, room_type, stage, subtype)

    shop_rng = IsaacRng(rng.next(), _SHOP_SHIFT, strict=True)  # grid index -13: Devil deal shop
    subtype = shop_rng.random_int(1) + shop_rng.random_int(1)
    _off_grid_pick(shop_rng, catalog, weights, 2, 0, subtype)

    angel_rng = IsaacRng(rng.next(), _ANGEL_SHIFT, strict=True)  # grid index -18: Angel room
    _off_grid_pick(angel_rng, catalog, weights, 15, 0, 1)
    return rng.state
