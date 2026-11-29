"""The run in progress (``gamestate<N>.dat``), read only: seed, floor and what the first player carries.

The game rewrites this file when a floor is entered (and on Save & Quit), so the values are those the floor was
generated with. The file is a long versioned serialization (reader at exe 0x5CC1F0); instead of replaying all of it,
three self-checking anchors are used:

* the seed, stored as text ("X0JQ PRA4");
* the floor: ``int32 level stage, int32 stage type, int32 room, ...`` with the level's own stage seed 0x18 bytes on,
  which must equal the seed derived from the run seed, so a false match is practically impossible;
* the first player: the collectible table (``uint32 733`` then one uint32 per item, low word = count) follows the
  player's saved fields at a fixed distance. Field order from the restore code (exe 0x3AEEF5..0x3AF25F):
  +0 player type, +4 red hearts, +8 red heart containers, +0xC soul hearts, +0x14 bone hearts, +0x20 coins,
  +0x24 keys, +0x28 bombs
  (checked against the mod's dumps of two floors of the same run: Keeper 4/6 hearts, 83 coins, 5 keys, 5 bombs, 21 items);
  the two trinket slots sit 0x30 / 0x2C bytes before the table.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass, field
from pathlib import Path

from ..core.rng import IsaacRng
from ..core.seeds import STAGE_COUNT, InvalidSeedError, decode_seed, floor_seed_slot, reseeded, stage_seed, stepped_slot
from .save_file import save_dirs, save_files

HEADER = b"ISAACNG_GSR"
COLLECTIBLE_COUNT = 733  # CollectibleType.NUM - 1 in Repentance+
_SEED_TEXT = re.compile(rb"[A-Z0-9]{4} [A-Z0-9]{4}")
# How far the player's fields sit before the collectible table, newest layout first. A REPENTOGON session leaves a
# run save of format ISAACNG_GSR0163 where the game's own launcher writes 0169, and 0169 has twelve more bytes between
# the two. Found from a known run (VDQX KFS6, Azazel at the start: 3 black hearts, nothing else) by searching the file
# for those very numbers -- the block is 341 bytes before the table there, 353 in 0169.
_PLAYER_BEFORE_TABLE = (0x161, 0x155)
_TRINKETS_BEFORE_TABLE = (0x30, 0x2C)
GOLDEN_TRINKET = 0x8000
DEVIL_ROOM_VISITED_FLAG = 6
ASCENT_FLAG = 48
_LEVEL_RNG_SHIFT, _LEVEL_RNG_DRAWS = 35, 5000  # the level RNG after generating the floor (83 and 91 draws seen)
_GRID_CELLS = 169
_MAX_RESEEDS = 10  # R Key uses looked for
_MAX_REROLLS = 3  # Dice Room five-pip uses on one floor looked for


class GameStateError(ValueError):
    pass


@dataclass(frozen=True)
class RunSnapshot:
    seed_text: str
    level_stage: int
    stage_type: int
    player_type: int
    max_hearts: int  # red heart containers, in half hearts
    hearts: int
    soul_hearts: int
    bone_hearts: int
    coins: int
    keys: int
    bombs: int
    trinkets: tuple[int, ...]  # raw ids, golden bit included
    collectibles: frozenset[int]
    difficulty: str | None = None  # "NORMAL", "HARD", "GREED", "GREEDIER"
    treasure_rooms: int = 0  # Treasure Rooms entered so far this run (Game+0x26558)
    planetariums: int = 0  # Planetariums entered so far (Game+0x2655C)
    game_flags: bytes = b""  # one byte per game state flag (Game+0x26548 bits)
    item_pools: "SavedItemPools | None" = None
    source: str = ""
    saved_at: float = 0.0
    reseeds: int = 0  # R Key uses: every stage seed stepped that often (core.seeds.reseeded)
    rerolls: int = 0  # Dice Room five-pip uses on this floor: only its own seed stepped (core.seeds.stepped_slot)
    devil_deals: int = 0  # deals with the devil taken this run (Game+0x26568)
    donations: int = 0  # coins given to the Donation Machine since the last Greed roll (Game+0x2656C)
    data: bytes = field(default=b"", repr=False, compare=False)  # the file as read (the app keeps copies of it)

    @property
    def full_health(self) -> bool:
        return self.hearts + self.soul_hearts >= self.max_hearts

    @property
    def devil_room_visited(self) -> bool:
        """Game state flag 6: a Devil Room was entered this run, so The Fallen can replace a boss (exe 0x22CA6)."""

        return len(self.game_flags) > DEVIL_ROOM_VISITED_FLAG and self.game_flags[DEVIL_ROOM_VISITED_FLAG] != 0

    @property
    def ascent(self) -> bool:
        """Game state flag 48 (Game+0x2654C bit 16, ``Level::IsAscent`` 0x34F090): the way back up, levels 1..6."""

        return (len(self.game_flags) > ASCENT_FLAG and self.game_flags[ASCENT_FLAG] != 0
                and 1 <= self.level_stage <= 6)


def _u32(data: bytes, offset: int) -> int:
    return struct.unpack_from("<I", data, offset)[0]


def _i32(data: bytes, offset: int) -> int:
    return struct.unpack_from("<i", data, offset)[0]


def _find_seed(data: bytes) -> tuple[str, int]:
    for match in _SEED_TEXT.finditer(data):
        text = match.group().decode()
        try:
            return text, decode_seed(text)
        except (InvalidSeedError, ValueError):
            continue
    raise GameStateError("no run seed in the file")


def _find_floor(data: bytes, run_seed: int) -> tuple[int, int, int, int]:
    """(level, stage type, R Key uses, Dice Room rerolls): the stage seed in the level block tells how often the run
    was reseeded, and whether a Dice Room's five pips stepped this floor's own seed (``core.seeds.stepped_slot``)."""

    for reseeds in range(_MAX_RESEEDS + 1):
        with reseeded(reseeds):
            found = _find_floor_block(data, run_seed, fallback=False)
        if found is not None:
            return (*found, reseeds, 0)
    for rerolls in range(1, _MAX_REROLLS + 1):
        for reseeds in range(_MAX_RESEEDS + 1):
            for slot in range(1, STAGE_COUNT):
                with reseeded(reseeds), stepped_slot(slot, rerolls):
                    found = _find_floor_block(data, run_seed, fallback=False, slot=slot)
                if found is not None:
                    return (*found, reseeds, rerolls)
    for reseeds in range(_MAX_RESEEDS + 1):
        with reseeded(reseeds):
            found = _find_floor_block(data, run_seed)
        if found is not None:
            return (*found, reseeds, 0)
    raise GameStateError("the current floor was not found")


def _find_floor_block(data: bytes, run_seed: int, *, fallback: bool = True, slot: int | None = None) -> tuple[int, int] | None:
    """``slot``: only the floors using that stage-seed slot; ``fallback``: also look the block up by its level RNG."""

    expected = {}
    for level in range(1, 14):
        for stage_type in range(6):
            try:
                if slot is not None and floor_seed_slot(level, stage_type) != slot:
                    continue
                expected[(level, stage_type)] = stage_seed(run_seed, floor_seed_slot(level, stage_type))
            except ValueError:
                continue
    by_seed: dict[int, set[tuple[int, int]]] = {}
    for key, seed in expected.items():  # several floors share a seed slot (a level and the alt floor one level up)
        by_seed.setdefault(seed, set()).add(key)
    for seed, keys in by_seed.items():  # the fields before it vary in size, so search byte by byte for the seed
        needle = struct.pack("<I", seed)
        position = data.find(needle)
        while position != -1:
            offset = position - 0x18
            if offset >= 0 and (_i32(data, offset), _i32(data, offset + 4)) in keys:
                return _i32(data, offset), _i32(data, offset + 4)
            position = data.find(needle, position + 1)
    if not fallback:
        return None
    # Later in a run the game can replace that seed field (KEMN 0NTS, Hard, Dank Depths II after a Devil Room: the
    # field held the 4th draw of RNG(stage seed, 2) and the flag at +0x20 was set). The level RNG at +0x14 still runs
    # from the floor's stage seed, some hundred draws on: find the block by that instead.
    states: dict[int, frozenset[int]] = {}
    for offset in range(0, len(data) - 0x1C):
        key = (_i32(data, offset), _i32(data, offset + 4))
        if key not in expected or not 0 <= _i32(data, offset + 8) < _GRID_CELLS:
            continue
        seed = expected[key]
        if seed not in states:
            rng = IsaacRng(seed, _LEVEL_RNG_SHIFT)
            states[seed] = frozenset(rng.next() for _ in range(_LEVEL_RNG_DRAWS))
        if _u32(data, offset + 0x14) in states[seed]:
            return key
    return None


def _find_player(data: bytes) -> dict:
    needle = struct.pack("<I", COLLECTIBLE_COUNT)
    position = data.find(needle)
    while position != -1:
        table = position + 4
        for before in _PLAYER_BEFORE_TABLE:
            base = position - before
            if base < 0 or table + 4 * COLLECTIBLE_COUNT > len(data):
                continue
            fields = {name: _i32(data, base + offset) for name, offset in (
                ("player_type", 0), ("hearts", 4), ("max_hearts", 8), ("soul_hearts", 0xC),
                ("bone_hearts", 0x14), ("coins", 0x20), ("keys", 0x24), ("bombs", 0x28))}
            counts = [_u32(data, table + 4 * index) & 0xFFFF for index in range(COLLECTIBLE_COUNT)]
            plausible = (0 <= fields["player_type"] < 64 and 0 <= fields["max_hearts"] <= 48 and 0 <= fields["hearts"] <= 48
                         and 0 <= fields["soul_hearts"] <= 48 and 0 <= fields["bone_hearts"] <= 24
                         and 0 <= fields["coins"] <= 999
                         and 0 <= fields["keys"] <= 99 and 0 <= fields["bombs"] <= 99 and all(c < 100 for c in counts))
            if plausible:
                fields["collectibles"] = frozenset(index for index, count in enumerate(counts) if count)
                # Still read relative to the table: which side of the twelve added bytes the trinket slots sit on is
                # unknown, and the run that showed the 0163 layout held none. The id range filter drops a wrong guess.
                fields["trinkets"] = tuple(t for t in (_u32(data, position - d) for d in _TRINKETS_BEFORE_TABLE)
                                           if 0 < t & 0x7FFF < 1000)
                return fields
        position = data.find(needle, position + 1)
    raise GameStateError("the player block was not found")


DIFFICULTIES = ("NORMAL", "HARD", "GREED", "GREEDIER")
# The fixed start of the file (the save struct filled at exe 0x2F90A1..0x2F9138): after the 15-character header and
# two bytes, int32 challenge, byte, byte, int32 difficulty, uint16 flag count, the flag bytes, then int32 fields of which
# the second and third count the Treasure Rooms and Planetariums entered. Checked on a Normal and a Hard run.
_DIFFICULTY_AT, _FLAG_COUNT_AT = 23, 27
_DEVIL_DEALS_AT = 20  # after the flag bytes
_DONATIONS_AT = 24  # Game+0x2656C, the next counter: coins given to the Donation Machine since the last
# Greed roll, which that roll zeroes (raised at exe 0x304B30 from the machine's handler 0x2616C3)


def _run_counters(data: bytes) -> dict:
    if len(data) < _FLAG_COUNT_AT + 2:
        return {}
    difficulty = _i32(data, _DIFFICULTY_AT)
    flags = struct.unpack_from("<H", data, _FLAG_COUNT_AT)[0]
    counters_at = _FLAG_COUNT_AT + 2 + flags
    if not 0 <= difficulty < len(DIFFICULTIES) or flags > 256 or counters_at + 12 > len(data):
        return {}
    game_flags = bytes(data[_FLAG_COUNT_AT + 2:counters_at])
    treasures, planetariums = _i32(data, counters_at + 4), _i32(data, counters_at + 8)
    if not (0 <= treasures < 100 and 0 <= planetariums < 100):
        return {"difficulty": DIFFICULTIES[difficulty], "game_flags": game_flags}
    counters = {"difficulty": DIFFICULTIES[difficulty], "treasure_rooms": treasures, "planetariums": planetariums,
                "game_flags": game_flags}
    # Game+0x26568 (saved at 0x2F914D, 20 bytes on): devil deals taken this run (raised at 0x2ECDBA on a heart price).
    if counters_at + _DEVIL_DEALS_AT + 4 <= len(data) and 0 <= _i32(data, counters_at + _DEVIL_DEALS_AT) < 1000:
        counters["devil_deals"] = _i32(data, counters_at + _DEVIL_DEALS_AT)
    if counters_at + _DONATIONS_AT + 4 <= len(data) and 0 <= _i32(data, counters_at + _DONATIONS_AT) < 1000:
        counters["donations"] = _i32(data, counters_at + _DONATIONS_AT)
    return counters


@dataclass(frozen=True)
class SavedItemPools:
    """The item pools as saved (exe 0x3367D0): per pool the current weights in pool order, and the used-up items;
    the trinket pool's RNG (ItemPool+0x664) and which trinkets it still holds (by id, list size ``trinket_count``)."""

    weights: tuple[tuple[float, ...], ...]
    exhausted: frozenset[int]
    seed: int
    trinket_seed: int | None = None
    trinkets_left: frozenset[int] = frozenset()
    trinket_count: int = 0


_POOL_COUNT = 31
_POOL_SEED_SHIFT, _POOL_SEED_DRAW = 27, 17


def _flag_list(data: bytes, at: int) -> tuple[set[int], int | None]:
    """``uint32 count`` + one byte per entry: the indexes whose byte is set, and where the list ends (None: no list)."""

    if at + 4 > len(data):
        return set(), None
    count = _u32(data, at)
    if not 0 < count <= 4096 or at + 4 + count > len(data):
        return set(), None
    return {index for index in range(count) if data[at + 4 + index]}, at + 4 + count


def _find_item_pools(data: bytes, run_seed: int) -> SavedItemPools | None:
    """31 float vectors, 31 ints, then the pools' seed (the 17th draw of RNG(run seed, 27): a self-check), the last
    pool, two RNG seeds (item pools, trinkets), two floats, then two flag lists written as ``uint32 count`` and one
    byte per entry (reader 0x5CE96B): used-up items, trinkets still in the pool."""

    rng = IsaacRng(run_seed, _POOL_SEED_SHIFT)
    for _ in range(_POOL_SEED_DRAW):
        pool_seed = rng.next()
    needle = struct.pack("<I", pool_seed)
    seed_at = data.find(needle)
    while seed_at != -1:
        vectors_end = seed_at - 4 * _POOL_COUNT
        for start in range(max(0, vectors_end - 0x4000), vectors_end):
            weights, position = [], start
            while len(weights) < _POOL_COUNT and position + 4 <= vectors_end:
                count = _u32(data, position)
                if not 0 < count <= 1000 or position + 4 + 4 * count > vectors_end:
                    break
                weights.append(struct.unpack_from(f"<{count}f", data, position + 4))
                position += 4 + 4 * count
            if len(weights) == _POOL_COUNT and position == vectors_end:
                if not all(0.0 <= w <= 100.0 for pool in weights for w in pool):
                    continue
                exhausted, trinkets_at = _flag_list(data, seed_at + 24)
                trinkets_left, _end = _flag_list(data, trinkets_at) if trinkets_at else (set(), None)
                trinket_count = _u32(data, trinkets_at) if trinkets_left else 0
                return SavedItemPools(tuple(tuple(pool) for pool in weights), frozenset(exhausted), pool_seed,
                                      trinket_seed=_u32(data, seed_at + 12) if trinkets_left else None,
                                      trinkets_left=frozenset(trinkets_left), trinket_count=trinket_count)
        seed_at = data.find(needle, seed_at + 1)
    return None


def parse_game_state(data: bytes, source: str = "", saved_at: float = 0.0) -> RunSnapshot:
    if not data.startswith(HEADER):
        raise GameStateError("not a Repentance+ run save (unexpected header)")
    seed_text, run_seed = _find_seed(data)
    level, stage_type, reseeds, rerolls = _find_floor(data, run_seed)
    player = _find_player(data)
    return RunSnapshot(seed_text, level, stage_type, source=source, saved_at=saved_at, reseeds=reseeds, rerolls=rerolls,
                       **player,
                       **_run_counters(data),
                       item_pools=_find_item_pools(data, run_seed), data=bytes(data))


def read_game_state(path: Path | str) -> RunSnapshot:
    path = Path(path)
    return parse_game_state(path.read_bytes(), str(path), path.stat().st_mtime)


def find_run_snapshot(slot: int | None = None) -> RunSnapshot | None:
    """The run saved last (or in ``slot``); None when there is none or it cannot be read."""

    files = [path for folder in save_dirs() for path in save_files(folder, "gamestate[123].dat")]
    if slot is not None:
        files = [path for path in files if path.stem.endswith(str(slot))]
    for path in sorted(files, key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            return read_game_state(path)
        except (OSError, GameStateError, struct.error):
            continue
    return None
