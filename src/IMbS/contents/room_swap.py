"""Rooms the game swaps for another layout on the first visit.

A Treasure Room entered for the first time while a player holds More Options (exe 0x33E3E7..0x33E660) takes a
random layout of the next subtype (0 -> 1, the two-item "double" layouts; Pay to Win's 2 -> 3) with the same shape
and doors, **from the same room list the Treasure Room itself came from**: the special rooms list on a chapter
floor, but the floor's own list on the alt path, which has its own "double t" layouts. The pick's seed is one draw
of RNG(spawn seed, 1); the new layout's spawns roll from the same spawn seed. YK2T G2T2 Hard Caves I: variant 21
became "double t" (45) with items 481 and 137, init seeds and items exactly as logged. PY70 RQEL Hard, Ascent
Mausoleum II room 110: variant 5 became Mausoleum's own "double t" 19, as the dump has it (2026-09-23).
"""

from __future__ import annotations

from ..core.rng import IsaacRng
from ..generation.room_pool import RoomCatalog, RoomQuery, RoomWeights, pick_room
from .spawns import room_seeds

MORE_OPTIONS = 414
TREASURE = 4
_PICK_SHIFT = 1


def more_options_entry(catalog: RoomCatalog, room):
    """The layout a Treasure Room turns into when a player with More Options enters it first; None: it stays."""

    if room.room_type != TREASURE or room.subtype not in (0, 2) or room.placement_seed is None or room.entry is None:
        return None
    stage = room.entry.key.stage  # the list this Treasure Room came from: 0 on a chapter floor, 27..32 on the alt path
    weights = RoomWeights()
    weights.reset(catalog.stage_entries(stage))
    seed = IsaacRng(room_seeds(room.placement_seed).spawn, _PICK_SHIFT).next()
    query = RoomQuery(stage, TREASURE, subtype=room.subtype + 1, shape=int(room.shape),
                      required_doors=room.doors & 0xFF, reduce_weight=False)
    return pick_room(catalog, weights, query, seed)
