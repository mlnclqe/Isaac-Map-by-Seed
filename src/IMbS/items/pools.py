"""The run's item pools and ``ItemPool::GetCollectible``.

Found in isaac-ng.exe and checked against in-game logs (29 of 29 rolls of a run, pool weights after every floor):

* ``ItemPool::Init`` (0x334F30) takes the 17th draw of RNG(run seed, 27) as its seed. RNG(seed, 3) is drawn once,
  the pool loader draws it twice per pool (62), and the state after those 63 draws seeds a Mersenne Twister that
  shuffles every pool in PoolType order (0x335910: i from n-1 down to 1, j = mt() % (i + 1)).
* ``GetCollectible`` (0x333610): RNG(seed, 4); target = RandomFloat * pool total; the weighted walk (0x332FA0) takes an
  item when ``weight / initial weight > 1 - (overshoot / initial weight)`` and it is available, not removed and not
  exhausted; otherwise the target becomes ``total * overshoot fraction`` and the walk restarts (10 tries, then the
  first usable item after it). The picked item loses ``DecreaseBy`` and is exhausted under ``RemoveOn``. A locked
  pick is re-rolled up to 20 times; when the pool has nothing left the call is made again from the **fallback pool**
  its caller named, and only a caller that names none gets Breakfast (25) -- see ``get_collectible``.
* After the pick, one more draw can replace it with The Bible (33): ``RandomInt(int(pool total))`` against the pool's
  "bible upgrades" (``_bible``), which Rosary Bead and the Rosary put there, and a second one can replace whatever
  came out of that with the Rosary itself (72) while a **golden** Rosary Bead is held (``_rosary``).
* A pedestal's roll seed is RNG(pedestal InitSeed, 35).next().
* Chaos (402) first picks the pool (0x337010): pools 0..15 and 23..30 (16..22 in Greed mode), each weighted by
  int(pool total * 100); RNG(seed, 22).next() drawn once more with shift 35, modulo the weight sum.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Mapping, Sequence

from ..core.rng import IsaacRng
from ..game_data.item_data import PoolItem, f32
from ..generation.bosses import _MersenneTwister

POOL_COUNT = 31
BREAKFAST = 25
BIBLE = 33
TREASURE_POOL = 0  # where GetCollectible falls back when the room's own pool has nothing left
ROSARY_BEAD, ROSARY = 7, 72  # the trinket and the item that add bible upgrades (see ItemPools._bible)
BIBLE_UPGRADE = 5
ROSARY_BEAD_POOLS = (1, 6)  # Shop and Library
_SEED_SEQUENCE_SHIFT, _SEED_DRAW = 27, 17
POOL_RNG_SHIFT, LOADER_DRAWS = 3, 63  # the pool's own RNG(pool seed, 3) and the draws the pool loader spends
_PICK_SHIFT = 4
_PEDESTAL_SHIFT = 35
_WALK_RETRIES = 10
# The flags mask, GetCollectible's **THIRD** argument (`ret 0x14`, five arguments:
# pool, seed, flags, default item, fallback pool -- the recursive call at 0x333B10 proves the last two). It is
# handed straight to the walk (0x333AD0), whose prologue reads it for the retry limit and whose filter
# (0x3330EC..0x33313C) rejects candidates by it:
#   bit 0 (0x1)   -- do NOT decrease the weight (inverted at 0x333681 into the "decrease" flag we take apart)
#   bit 1 (0x2)   -- no ACTIVE items (type 3 rejected, 0x333100), and the walk gets 20 tries instead of 10
#   bit 2 (0x4)   -- skip the tail: no Magic Skin, no Bible, no Rosary (0x333BEB)
#   bit 3 (0x8)   -- ONLY active items (anything but type 3 rejected, 0x33310C)
#   bits 0x10 << quality -- ban that quality (0x333111; each also worth 6/5/4/3/2 more tries)
#   bit 9 (0x200) -- no item tagged "syringe" (tag bit 1 of ItemConfig +0xBC, tested at 0x333125)
# Of the 65 call sites in the exe only a handful pass anything: chests compute theirs, a few machines push 6, 7,
# 9 or 0xc, and **every pedestal path passes 0 or 1** (0x3EC0A0, the layout pedestal). So nothing we predict rolls
# with a filter -- read out of the exe and kept here, but not used by the app. The Crane Game's 0x206, read as a
# mask on 2026-10-24, is its **default item** (518 Buddy in a Box), which is why it was never a mask at all.
NO_ACTIVE, SKIP_TAIL, ONLY_ACTIVE, NO_SYRINGE = 0x2, 0x4, 0x8, 0x200
_ACTIVE_ITEM = 3  # ItemConfig type: 1 passive, 2 trinket, 3 active, 4 familiar
_MANY_RETRIES = 20
_LOCKED_REROLLS = 20
_SAME_TARGET_DIVISOR = f32(3.3731698989868164)  # binary32 at VA 0xBAA714
_CHAOS_SHIFT, _CHAOS_PICK_SHIFT = 22, 35
_CHAOS_POOLS = tuple(range(16)) + tuple(range(23, POOL_COUNT))
_CHAOS_GREED_POOLS = tuple(range(16, 23))


def pool_seed(run_seed: int) -> int:
    rng = IsaacRng(run_seed, _SEED_SEQUENCE_SHIFT)
    value = 0
    for _ in range(_SEED_DRAW):
        value = rng.next()
    return value


def roll_seed(pedestal_init_seed: int) -> int:
    return IsaacRng(pedestal_init_seed, _PEDESTAL_SHIFT).next()


@dataclass
class PoolEntry:
    item_id: int
    initial: float
    weight: float
    decrease_by: float
    remove_on: float
    unlocked: bool


@dataclass
class ItemPools:
    pools: list[list[PoolEntry]]
    totals: list[float]
    exhausted: set[int] = field(default_factory=set)  # ItemPool+0x67c: weight used up (saved with the run)
    removed: set[int] = field(default_factory=set)  # ItemPool+0x68c: taken this session, in every pool
    rolled: set[tuple[int, int]] = field(default_factory=set)  # (pool, item) a roll already handed out there
    off_limits: frozenset[int] = frozenset()  # items this character never rolls, see ``run_pools.off_limits_for``
    chaos: bool = False  # a player holds Chaos: every roll picks its pool first
    greed: bool = False  # Greed mode: Chaos picks among the Greed pools
    is_unlocked: Callable[[int], bool] | None = None  # the save's unlocks, for items asked about outside a roll
    bible_upgrades: list[int] = field(default_factory=lambda: [0] * POOL_COUNT)  # pool+0x30, see _bible
    rosary_bead: int = 0  # trinket 7's multiplier: above 1 (golden, or with Mom's Box) opens _rosary
    item_kinds: Mapping[int, int] = field(default_factory=dict)  # item id -> ItemConfig type, for ``ONLY_ACTIVE``
    syringes: frozenset[int] = frozenset()  # items tagged "syringe", for ``NO_SYRINGE``

    @classmethod
    def new_run(cls, run_seed: int, tables: Sequence[Sequence[PoolItem]], unlocked: Callable[[int], bool]) -> "ItemPools":
        pools, totals = [], []
        for items in tables:
            total = f32(0.0)
            for item in items:
                total = f32(total + item.weight)
            totals.append(total)
            pools.append([PoolEntry(i.item_id, i.weight, i.weight, i.decrease_by, i.remove_on, unlocked(i.item_id)) for i in items])
        rng = IsaacRng(pool_seed(run_seed), POOL_RNG_SHIFT)
        state = 0
        for _ in range(LOADER_DRAWS):
            state = rng.next()
        twister = _MersenneTwister(state)
        for entries in pools:
            for index in range(len(entries) - 1, 0, -1):
                other = twister.next() % (index + 1)
                if other != index:
                    entries[index], entries[other] = entries[other], entries[index]
        return cls(pools, totals, is_unlocked=unlocked)

    def apply_saved(self, weights: Sequence[Sequence[float]], exhausted: set[int]) -> bool:
        """Current weights (in pool order) and exhausted items from the run save; False if the pool sizes differ."""

        if len(weights) != len(self.pools) or any(len(w) != len(p) for w, p in zip(weights, self.pools)):
            return False
        for entries, values in zip(self.pools, weights):
            for entry, value in zip(entries, values):
                entry.weight = f32(value)
        self.exhausted = set(exhausted)
        return True

    # --- GetCollectible --------------------------------------------------------

    def _usable(self, pool: int, entry: PoolEntry, flags: int = 0) -> bool:
        if not (entry.unlocked and entry.item_id not in self.exhausted and entry.item_id not in self.removed
                and (pool, entry.item_id) not in self.rolled and entry.item_id not in self.off_limits):
            return False
        if flags & (ONLY_ACTIVE | NO_ACTIVE):
            active = self.item_kinds.get(entry.item_id, _ACTIVE_ITEM) == _ACTIVE_ITEM
            if active if flags & NO_ACTIVE else not active:
                return False
        return not (flags & NO_SYRINGE and entry.item_id in self.syringes)

    def _walk(self, pool: int, target: float, decrease: bool, flags: int = 0) -> PoolEntry | None:
        entries, total = self.pools[pool], self.totals[pool]
        retries = _MANY_RETRIES if flags & NO_ACTIVE else _WALK_RETRIES
        cumulative = f32(0.0)
        index = 0
        while index < len(entries):
            entry = entries[index]
            cumulative = f32(cumulative + entry.initial)
            if not cumulative > target:
                index += 1
                continue
            overshoot = f32((cumulative - target) / entry.initial)
            if f32(entry.weight / entry.initial) > f32(1.0 - overshoot) and self._usable(pool, entry, flags):
                return self._finish(entry, decrease)
            if retries <= 0:
                return self._fallback(pool, index, decrease)
            retries -= 1
            new_target = f32(total * overshoot)
            target = f32(total / _SAME_TARGET_DIVISOR) if new_target == total else new_target
            cumulative = f32(0.0)
            index = 0
        return None

    def _fallback(self, pool: int, start: int, decrease: bool) -> PoolEntry | None:
        entries = self.pools[pool]
        for offset in range(1, len(entries) + 1):
            entry = entries[(start + offset) % len(entries)]
            if entry.weight > 0.0 and self._usable(pool, entry):
                return self._finish(entry, decrease)
        return None

    def _finish(self, entry: PoolEntry, decrease: bool) -> PoolEntry:
        if entry.weight > 0.0 and decrease:
            entry.weight = f32(entry.weight - entry.decrease_by)
            if entry.remove_on > entry.weight:
                entry.weight = 0.0
                self.exhausted.add(entry.item_id)
        return entry

    def _bible(self, pool: int, rng: IsaacRng) -> bool:
        """``GetCollectible`` 0x333B48: one more draw can hand out The Bible instead of the item that was picked.

        The counter is ``pool+0x30``, the "bible upgrades" of ``ItemPool::AddBibleUpgrade`` (0x336FD0, only a mod ever
        calls it). Two places in the game fill it: **Rosary Bead** (trinket 7) puts 5 on the Library and the Shop
        (0x3AD8B4, taken back at 0x3ADB7C when the trinket leaves), and **Rosary** (item 72) puts 5 on all 31 pools
        (0x360314, never taken back). The Bible is marked taken, so a run gets it this way at most once.

        The draw comes **before** the counter is looked at (0x333BB2, then ``cmp eax, [esi+0x30]``): every roll
        whose Bible is still available spends a number, counter or no counter. That was invisible until the Rosary
        tail (``_rosary``) started drawing after it -- a golden Rosary Bead on 1FQ8 YHWT Basement II showed it.
        """

        if not self.available(BIBLE):
            return False
        return rng.random_int(int(self.totals[pool])) < self.bible_upgrades[pool]

    def _rosary(self, pool: int, rng: IsaacRng) -> bool:
        """``GetCollectible`` 0x333C02: a **golden** Rosary Bead can hand out the Rosary (72) instead of the item.

        The trinket's multiplier (``special_rooms.trinket_multiplier``, exe 0x5BEA80 -> 0x3CB6E0) must be above 1 --
        a plain bead does nothing here -- and then ``RandomInt(int(pool total))`` has to come out below twice the
        multiplier. Unlike the Bible this neither asks whether the Rosary is still available nor marks it taken,
        and it is drawn after the Bible, so it overwrites one that was just handed out.
        """

        if self.rosary_bead <= 1:
            return False
        return rng.random_int(int(self.totals[pool])) < self.rosary_bead * 2

    def chaos_pool(self, seed: int) -> int:
        weighted = [(pool, int(f32(self.totals[pool] * 100.0))) for pool in (_CHAOS_GREED_POOLS if self.greed else _CHAOS_POOLS)]
        weighted = [(pool, weight) for pool, weight in weighted if weight > 0]
        total = sum(weight for _pool, weight in weighted)
        state = IsaacRng(seed, _CHAOS_SHIFT).next()
        target = IsaacRng(state, _CHAOS_PICK_SHIFT).next() % total if total else 0
        for pool, weight in weighted:
            target -= weight
            if target < 0:
                return pool
        return 0

    def get_collectible(self, pool: int, seed: int, *, decrease: bool = True,
                        fallback_pool: int | None = TREASURE_POOL, flags: int = 0, default_item: int = 0) -> int:
        """``fallback_pool``: the pool to roll from instead when this one has nothing left, None for no second try.

        ``default_item`` is the game's fourth argument, and it **wins over the fallback pool**: a walk that comes
        back empty returns it right away (0x333AEF, the test on it comes first). Only a caller that names none
        falls through to the fallback pool. The Crane Game names 518, Buddy in a Box (0x25D9E6).

        It is the fifth argument of the game's ``GetCollectible``: when the walk comes back empty and no default item
        was asked for (0x333AEF), the function calls **itself** with that pool, the same seed and -1 in place of the
        argument, so the fall-back can only happen once (0x333B10); -1 is what gives Breakfast instead (0x333BE6).
        Every caller that rolls a pedestal or a shop slot passes 0, the Treasure pool (0x3EC0C2 for a layout
        pedestal, 0x414DCE for a shop slot; 56 of the 65 call sites in the exe push 0), so that is the default here.

        The second call does its own Bible draw, and the first one's is skipped -- the fall-back jumps past it
        (0x333B17 lands at 0x333BEB) -- but the Rosary tail of the outer call still runs over whatever came back.

        Found 24.10.2026: a Library (pool 6) whose books were all locked or used up handed out Treasure Room items
        instead (`EP3P 47SZ` Dank Depths I: 15, 91, 273, 506 and 575, none of them in pool 6), and the generator was
        calling them Breakfast.
        """

        if self.chaos:
            pool = self.chaos_pool(seed)
        rng = IsaacRng(seed, _PICK_SHIFT)
        total = self.totals[pool]
        entry = self._walk(pool, f32(rng.random_float() * total), decrease, flags)
        rerolls = _LOCKED_REROLLS
        while entry is not None and not entry.unlocked:
            left = rerolls
            rerolls -= 1
            if left <= 0:
                break
            entry = self._walk(pool, f32(rng.random_float() * total), decrease, flags)
        if entry is None:
            if default_item:
                return ROSARY if self._rosary(pool, rng) else default_item
            if fallback_pool is None:
                return BREAKFAST
            item = self.get_collectible(fallback_pool, seed, decrease=decrease, fallback_pool=None,
                                        flags=flags, default_item=default_item)
            return ROSARY if self._rosary(pool, rng) else item
        if decrease:
            self.rolled.add((pool, entry.item_id))
        item = entry.item_id
        if self._bible(pool, rng):
            if decrease:
                self.removed.add(BIBLE)
            item = BIBLE
        if self._rosary(pool, rng):  # drawn after the Bible, and wins over it
            item = ROSARY
        return item

    def available(self, item_id: int) -> bool:
        """``ItemPool`` 0x332D00: unlocked, not used up and not taken yet (a boss's own item is given only then)."""

        return (item_id not in self.exhausted and item_id not in self.removed
                and (self.is_unlocked is None or self.is_unlocked(item_id)))

    def take(self, item_id: int) -> int:
        """An item handed out without a roll (``RemoveCollectible`` 0x333FF0): no pool gives it again."""

        self.removed.add(item_id)
        return item_id

    def copy(self) -> "ItemPools":
        return ItemPools([[PoolEntry(**vars(e)) for e in entries] for entries in self.pools], list(self.totals),
                         set(self.exhausted), set(self.removed), set(self.rolled), self.off_limits, self.chaos,
                         self.greed, self.is_unlocked, list(self.bible_upgrades), self.rosary_bead,
                         self.item_kinds, self.syringes)
