"""Taking the player straight from the game's run save (game_data.game_state) instead of asking for it."""

from __future__ import annotations

from ..game_data.game_state import GOLDEN_TRINKET, RunSnapshot
from ..generation.run import (ASCENT_PREFIX, FLOORS, FLOOR_ALIASES, GREED_DIFFICULTIES, floor_for_stage, greed_floor_for,
                              greed_floor_for_stage)
from ..generation.special_rooms import (BROKEN_GLASSES, GOLDEN_HORSE_SHOE, SAVED_RUN_BITS, PlayerState,
                                        is_low_health, trinket_multiplier)
from . import theme as t

BIRTHRIGHT, CRYSTAL_BALL, MAGIC_8_BALL, MOMS_BOX = 619, 158, 194, 439
TELESCOPE_LENS, ROSARY_BEAD = 152, 7
# Characters without red heart containers (the setup card's "no red hearts" group): always count as full health.
NO_RED_HEARTS = frozenset({4, 10, 16, 17, 25, 31, 35, 36})


def snapshot_floor(snapshot: RunSnapshot) -> str | None:
    if snapshot.difficulty in GREED_DIFFICULTIES:
        return greed_floor_for_stage(snapshot.level_stage)
    name = floor_for_stage(snapshot.level_stage, snapshot.stage_type)
    if name is not None and snapshot.ascent:
        return ASCENT_PREFIX + name
    return name


def snapshot_matches(snapshot: RunSnapshot | None, seed: str, floor_name: str) -> bool:
    """The save is of this run and was written on entering this floor (or an XL floor covering it)."""

    if snapshot is None or snapshot.seed_text != seed.strip().upper():
        return False
    if snapshot.difficulty in GREED_DIFFICULTIES:
        return greed_floor_for(floor_name) is not None and greed_floor_for(floor_name) == snapshot_floor(snapshot)
    saved_name = snapshot_floor(snapshot) or ""
    if floor_name.startswith(ASCENT_PREFIX) != saved_name.startswith(ASCENT_PREFIX):
        return False  # the way down and the way back up are different floors
    floor_name, saved_name = floor_name.removeprefix(ASCENT_PREFIX), saved_name.removeprefix(ASCENT_PREFIX)
    floor = FLOORS.get(FLOOR_ALIASES.get(floor_name, floor_name))
    saved = FLOORS.get(saved_name)
    return floor is not None and saved is not None and floor.name == saved.name


def character_group(snapshot: RunSnapshot) -> str:
    if snapshot.player_type == 2 and BIRTHRIGHT in snapshot.collectibles:
        return "cain_birthright"
    if snapshot.player_type in (8, 11):
        return "lazarus"
    if snapshot.player_type == 33:
        return "tainted_keeper"
    if snapshot.player_type in NO_RED_HEARTS:
        return t.CHARACTER_NO_RED_HEARTS
    return t.CHARACTER_OTHER


def telescope_lens(snapshot: RunSnapshot) -> int:
    lens = next((trinket for trinket in snapshot.trinkets if trinket & 0x7FFF == TELESCOPE_LENS), None)
    if lens is None:
        return 0
    golden, box = bool(lens & GOLDEN_TRINKET), MOMS_BOX in snapshot.collectibles
    return 1 + (golden or box) + (golden and box)


def player_state(snapshot: RunSnapshot) -> PlayerState:
    return PlayerState(
        keys=snapshot.keys, coins=snapshot.coins,
        full_health=snapshot.full_health or snapshot.player_type in NO_RED_HEARTS,
        character=snapshot.player_type, birthright=BIRTHRIGHT in snapshot.collectibles,
        crystal_ball=CRYSTAL_BALL in snapshot.collectibles, magic_8_ball=MAGIC_8_BALL in snapshot.collectibles,
        telescope_lens=telescope_lens(snapshot),
        trinkets=frozenset(trinket & 0x7FFF for trinket in snapshot.trinkets),
        collectibles=snapshot.collectibles, devil_room_visited=snapshot.devil_room_visited,
        low_health=is_low_health(snapshot.hearts, snapshot.max_hearts, snapshot.soul_hearts,
                                 snapshot.bone_hearts, snapshot.player_type),
        horse_shoe=trinket_multiplier(snapshot.trinkets, snapshot.collectibles, GOLDEN_HORSE_SHOE),
        broken_glasses=trinket_multiplier(snapshot.trinkets, snapshot.collectibles, BROKEN_GLASSES),
        rosary_bead=trinket_multiplier(snapshot.trinkets, snapshot.collectibles, ROSARY_BEAD),
        donations=snapshot.donations,
    )


def used_bits(snapshot: RunSnapshot) -> set[int] | None:
    """The game state flags generation reads (sins and Krampus already spawned, the Library flag); None for an old save
    without the flag block."""

    flags = snapshot.game_flags
    if len(flags) <= max(SAVED_RUN_BITS):
        return None
    return {bit for bit in SAVED_RUN_BITS if flags[bit]}


def summary(snapshot: RunSnapshot) -> str:
    return t.RUN_IMPORT_SUMMARY.format(seed=snapshot.seed_text, floor=snapshot_floor(snapshot) or "?",
                                       coins=snapshot.coins, keys=snapshot.keys, treasures=snapshot.treasure_rooms)
