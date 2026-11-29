"""Boss pools: which boss a floor gets.

Each chapter pool is shuffled once per run (Mersenne Twister seeded from the run
seed) and has its own persistent RNG. Bosses picked on a floor are blacklisted
for the attempt and permanently removed once the floor is accepted.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..core.rng import IsaacRng
from ..game_data.boss_pools import BossEntry
from .room_pool import f32

POOL_COUNT = 37
_MASTER_SHIFT = 26
_POOL_SHIFT = 17

# Horsemen replace the pool pick on odd chapter floors (1 in 10).
HORSEMAN_BY_LEVEL = {1: 9, 3: 10, 5: 11, 7: 12}  # Famine, Pestilence, War, Death
HEADLESS_HORSEMAN = 22
DEATH = 12
CONQUEST = 38
THE_FALLEN = 23
IT_LIVES, MOMS_HEART = 25, 8
# Levels with a fixed boss: (chapter path, alt path). Mom, It Lives / Mother, ...
# Womb II has It Lives (25) once it is unlocked (achievement 34, exe 0x2292A), Mom's Heart (8) before.
_FIXED_BOSS = {6: (6, 89), 8: (IT_LIVES, 88), 9: (63, 63), 12: (70, 70)}
# Stage 10/11 by stage type: Sheol Satan / Cathedral Isaac, Dark Room The Lamb / Chest ??? (Blue Baby).
_LATE_BOSS = {(10, 0): 24, (10, 1): 39, (11, 0): 54, (11, 1): 40}
# 1 in N chance that a pool with Double Trouble arenas gives one instead (exe 0x22C2B), by level stage.
_DOUBLE_TROUBLE_ODDS = {3: 50, 4: 50, 5: 25, 7: 40}


@dataclass(frozen=True)
class BossUnlocks:
    """What the save and the run allow in the boss pick (a fully progressed save by default)."""

    horsemen: bool = True  # achievement 5
    conquest: bool = True  # achievement 66
    it_lives: bool = True  # achievement 34
    devil_room_visited: bool = False  # game state flag 6: The Fallen can replace the boss


def fixed_boss(level_stage: int, stage_type: int, *, it_lives: bool = True) -> int | None:
    if (level_stage, stage_type) in _LATE_BOSS:
        return _LATE_BOSS[level_stage, stage_type]
    row = _FIXED_BOSS.get(level_stage)
    if row is None:
        return None
    if stage_type in (4, 5):
        return row[1]
    return MOMS_HEART if row[0] == IT_LIVES and not it_lives else row[0]


class _MersenneTwister:
    def __init__(self, seed: int) -> None:
        self.state = [seed & 0xFFFFFFFF]
        for index in range(1, 624):
            previous = self.state[-1]
            self.state.append((0x6C078965 * (previous ^ (previous >> 30)) + index) & 0xFFFFFFFF)
        self.position = 624

    def next(self) -> int:
        if self.position >= 624:
            for index in range(624):
                bits = (self.state[index] & 0x80000000) | (self.state[(index + 1) % 624] & 0x7FFFFFFF)
                value = self.state[(index + 397) % 624] ^ (bits >> 1)
                self.state[index] = value ^ 0x9908B0DF if bits & 1 else value
            self.position = 0
        value = self.state[self.position]
        self.position += 1
        value ^= value >> 11
        value ^= (value << 7) & 0x9D2C5680
        value ^= (value << 15) & 0xEFC60000
        value ^= value >> 18
        return value & 0xFFFFFFFF


def shuffle_pool(entries: tuple[BossEntry, ...], seed: int) -> tuple[BossEntry, ...]:
    values = list(entries)
    twister = _MersenneTwister(seed)
    for index in range(len(values) - 1, 0, -1):
        other = twister.next() % (index + 1)
        values[index], values[other] = values[other], values[index]
    return tuple(values)


def pool_seeds(run_seed: int) -> tuple[int, ...]:
    master = IsaacRng(run_seed, _MASTER_SHIFT, strict=True)
    return tuple(master.next() for _ in range(POOL_COUNT))


@dataclass(frozen=True)
class BossPick:
    boss_id: int  # negative: the double-trouble variant of that boss
    pool_index: int
    pool_state: int  # the pool's persistent RNG state after the pick


class BossPools:
    def __init__(self, run_seed: int) -> None:
        self.seeds = pool_seeds(run_seed)
        self.rngs = [IsaacRng(seed, _POOL_SHIFT, strict=True) for seed in self.seeds]
        self.entries: dict[int, tuple[BossEntry, ...]] = {}
        self.double_trouble: dict[int, int] = {}
        self.removed: set[int] = set()
        self.attempt_blacklist: set[int] = set()

    def load_pool(self, pool_index: int, entries: tuple[BossEntry, ...], double_trouble: int = 0) -> None:
        self.entries[pool_index] = shuffle_pool(entries, self.seeds[pool_index])
        self.double_trouble[pool_index] = double_trouble

    def begin_attempt(self) -> None:
        self.attempt_blacklist.clear()

    def commit_floor(self) -> None:
        self.removed |= self.attempt_blacklist
        self.attempt_blacklist.clear()

    def pick(self, level_stage: int, stage_type: int, pool_index: int, unlocks: BossUnlocks = BossUnlocks()) -> BossPick:
        """``Level::select_boss_id`` (exe 0x22830)."""

        rng = self.rngs[pool_index]
        boss = fixed_boss(level_stage, stage_type, it_lives=unlocks.it_lives)
        if boss is not None:
            return BossPick(boss, pool_index, rng.state)

        rolls = [rng.next() for _ in range(7)]
        horseman = self._horseman(rolls, level_stage, stage_type, unlocks) if unlocks.horsemen else None
        if horseman is not None:
            boss, blacklisted = horseman
            self.attempt_blacklist.update(blacklisted)
            return BossPick(boss, pool_index, rng.state)
        double_trouble = self.double_trouble.get(pool_index, 0)
        odds = _DOUBLE_TROUBLE_ODDS.get(level_stage)
        if double_trouble and odds and rolls[3] % odds == 0:
            return BossPick(-double_trouble, pool_index, rng.state)  # an arena from that variant on (0x22E07)
        if (rolls[4] % 10 == 0 and stage_type not in (4, 5) and unlocks.devil_room_visited
                and THE_FALLEN not in self.removed | self.attempt_blacklist):
            self.attempt_blacklist.add(THE_FALLEN)
            return BossPick(THE_FALLEN, pool_index, rng.state)

        entries = self.entries[pool_index]
        selector = IsaacRng(rng.state, _POOL_SHIFT, strict=True)
        total = f32(0.0)
        for entry in entries:
            total = f32(total + entry.weight)
        for _ in range(10):
            chosen = self._weighted_pick(entries, f32(selector.random_float() * total), total)
            if chosen is not None:
                self.attempt_blacklist.add(chosen.boss_id)
                boss = -chosen.double_trouble_id if chosen.double_trouble_id else chosen.boss_id
                return BossPick(boss, pool_index, rng.state)
            # Everything was taken: make the whole pool available again.
            for entry in entries:
                self.removed.discard(entry.boss_id)
                self.attempt_blacklist.discard(entry.boss_id)
        return BossPick(1, pool_index, rng.state)

    def _available(self, entry: BossEntry) -> bool:
        return (
            entry.weight > 0.0
            and entry.achievement < 0
            and entry.boss_id not in self.removed
            and entry.boss_id not in self.attempt_blacklist
        )

    def _horseman(self, rolls: list[int], level_stage: int, stage_type: int,
                  unlocks: BossUnlocks) -> tuple[int, tuple[int, ...]] | None:
        if level_stage not in HORSEMAN_BY_LEVEL or stage_type in (4, 5) or rolls[1] % 10 != 0:
            return None
        taken = self.removed | self.attempt_blacklist
        if rolls[2] % 10 == 0 and HEADLESS_HORSEMAN not in taken:
            return HEADLESS_HORSEMAN, (HEADLESS_HORSEMAN,)
        boss = HORSEMAN_BY_LEVEL[level_stage]
        if boss in taken:
            return None
        if boss == DEATH and rolls[0] & 1 == 0 and unlocks.conquest:
            return CONQUEST, (DEATH, CONQUEST)
        return boss, (boss,)

    def _weighted_pick(self, entries: tuple[BossEntry, ...], target: float, total: float) -> BossEntry | None:
        """Walk the weights; an unavailable hit re-maps the target inside its slot (up to 10 times)."""

        for tries_left in range(9, -1, -1):
            cumulative = f32(0.0)
            for index, entry in enumerate(entries):
                cumulative = f32(cumulative + entry.weight)
                if not target < cumulative:
                    continue
                if self._available(entry):
                    return entry
                if tries_left == 0:
                    for offset in range(1, len(entries)):
                        fallback = entries[(index + offset) % len(entries)]
                        if self._available(fallback):
                            return fallback
                    return None
                target = f32(f32(f32(cumulative - target) / entry.weight) * total)
                break
            else:
                return None  # the target is past the total; retrying cannot change that
        return None
