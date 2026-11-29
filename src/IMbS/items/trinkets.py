"""The next trinket the game hands out (a random trinket 5.350.0, and anything else that asks the trinket pool).

ItemPool keeps one RNG for trinkets (+0x664) and a list indexed by trinket id (+0x794) with a "still in the pool" flag.
ItemPool::GetTrinket (exe 0x333CA0):

* nothing left in the pool -> the list is refilled (0x336A90): every trinket in items.xml except Perfection (145);
* ``RandomInt(list size)`` on the pool RNG (the only draw kept); a trinket that is out of the pool or locked is re-rolled
  up to size/2 times with a local xorshift (shift 35) of that value, then the list is scanned from a last local
  ``RandomInt`` on; the chosen trinket leaves the pool.

At the start of a run the RNG is RNG(pool seed, 3).next() with shift 2 (ItemPool::Init 0x334F30); the run save keeps its
seed and the flags. Every trinket handed out moves both on, so the prediction is the trinket the game gives NEXT: right
for a room's random trinket only while nothing else on the floor took one first. Checked on a run save of level 6:
five draws from the run start land exactly on the saved RNG, and take the five trinkets missing from its pool.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from typing import Callable

from ..core.rng import IsaacRng
from ..game_data.game_state import SavedItemPools
from ..game_data.item_data import ENGLISH, RUSSIAN, ItemInfo, parse_item_names, parse_trinkets
from ..game_data.resources import GameResources
from .pools import pool_seed

RANDOM_TRINKET = (5, 350, 0)
PERFECTION = 145
_POOL_RNG_SHIFT, _TRINKET_RNG_SHIFT, _RETRY_SHIFT = 3, 2, 35


@lru_cache(maxsize=4)
def trinket_table(root: str) -> dict[int, ItemInfo]:
    text = GameResources(root).text("items.xml")
    return parse_trinkets(text) if text else {}


@lru_cache(maxsize=4)
def trinket_names(root: str) -> dict[int, str]:
    table = GameResources(root).text("stringtable.sta")
    names = parse_item_names(table, ENGLISH) if table else {}
    return {trinket_id: names.get(info.name_key, f"#{trinket_id}") for trinket_id, info in trinket_table(root).items()}


@lru_cache(maxsize=4)
def trinket_descriptions(root: str, column: int = RUSSIAN) -> dict[int, str]:
    table = GameResources(root).text("stringtable.sta")
    strings = parse_item_names(table, column) if table else {}
    return {trinket_id: info.description(strings) for trinket_id, info in trinket_table(root).items()}


@dataclass
class TrinketPool:
    seed: int
    size: int  # the list's length: the highest trinket id + 1
    left: set[int] = field(default_factory=set)

    @classmethod
    def new_run(cls, run_seed: int, trinkets: dict[int, ItemInfo]) -> "TrinketPool":
        pool = cls(IsaacRng(pool_seed(run_seed), _POOL_RNG_SHIFT).next(), max(trinkets, default=0) + 1)
        pool.refill(trinkets)
        return pool

    @classmethod
    def from_save(cls, saved: SavedItemPools) -> "TrinketPool | None":
        if saved.trinket_seed is None or not saved.trinket_count:
            return None
        return cls(saved.trinket_seed, saved.trinket_count, set(saved.trinkets_left))

    def refill(self, trinkets: dict[int, ItemInfo]) -> None:
        self.left = {trinket_id for trinket_id in trinkets if trinket_id != PERFECTION and trinket_id < self.size}

    def next(self, unlocked: Callable[[int], bool], trinkets: dict[int, ItemInfo]) -> int:
        """Hand out the next trinket (it leaves the pool); 0 when there is none to give."""

        usable = lambda trinket_id: trinket_id in self.left and unlocked(trinket_id)  # noqa: E731
        if not any(usable(trinket_id) for trinket_id in self.left):
            self.refill(trinkets)
        self.seed = IsaacRng(self.seed, _TRINKET_RNG_SHIFT).next()
        pick, local = self.seed % self.size, self.seed
        for _ in range(self.size // 2):
            if usable(pick):
                return self._take(pick)
            local = IsaacRng(local, _RETRY_SHIFT).next()
            pick = local % self.size
        start = IsaacRng(local, _RETRY_SHIFT).next() % self.size
        for step in range(1, self.size + 1):
            pick = (start + step) % self.size
            if usable(pick):
                return self._take(pick)
        return 0

    def _take(self, trinket_id: int) -> int:
        self.left.discard(trinket_id)
        return trinket_id


def trinket_unlocked(trinkets: dict[int, ItemInfo], progress) -> Callable[[int], bool]:
    def unlocked(trinket_id: int) -> bool:
        info = trinkets.get(trinket_id)
        return info is not None and (info.achievement is None or progress is None or progress.unlocked(info.achievement))

    return unlocked
