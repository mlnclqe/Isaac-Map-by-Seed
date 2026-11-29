"""Item pools for the app: the game's tables from the extracted files, the run's saved pool state, item names."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from ..core.progress import FULL_PROGRESS, SaveProgress
from ..game_data.game_state import SavedItemPools
from ..core.rng import IsaacRng
from ..game_data.item_data import (ENGLISH, OFFENSIVE, RUSSIAN, ItemInfo, PoolItem, parse_item_names, parse_item_pools,
                                   parse_item_quality, parse_item_tags, parse_items)
from ..game_data.resources import REPENTOGON_ITEM_POOLS, GameResources
from .pools import ItemPools


@dataclass(frozen=True)
class RunPools:
    pools: ItemPools
    exact: bool  # from the run save (or the run's first floor); otherwise earlier floors' picks are not known


@lru_cache(maxsize=4)
def _tables(root: str) -> tuple[tuple[tuple[PoolItem, ...], ...], ...]:
    resources = GameResources(root)
    found = []
    for name in ("itempools.xml", REPENTOGON_ITEM_POOLS):
        text = resources.text(name)
        if text:
            found.append(parse_item_pools(text))
    return tuple(found)


@lru_cache(maxsize=4)
def _items(root: str) -> dict[int, ItemInfo]:
    text = GameResources(root).text("items.xml")
    return parse_items(text) if text else {}


@lru_cache(maxsize=4)
def item_names(root: str) -> dict[int, str]:
    resources = GameResources(root)
    table = resources.text("stringtable.sta")
    names = parse_item_names(table, ENGLISH) if table else {}
    return {item_id: names.get(info.name_key, f"#{item_id}") for item_id, info in _items(root).items()}


@lru_cache(maxsize=4)
def item_descriptions(root: str, column: int = RUSSIAN) -> dict[int, str]:
    """The line the game shows when an item is picked up ("Поток кровавого лазера")."""

    table = GameResources(root).text("stringtable.sta")
    strings = parse_item_names(table, column) if table else {}
    return {item_id: info.description(strings) for item_id, info in _items(root).items()}


def pool_tables(resources: GameResources | None = None) -> tuple[tuple[tuple[PoolItem, ...], ...], ...]:
    """The game's pool tables as the files give them: vanilla first, REPENTOGON's own copy last when it is there."""

    return _tables(str((resources or GameResources()).root))


def item_unlocks(progress: SaveProgress | None = None, resources: GameResources | None = None):
    """``item id -> is it unlocked`` for a save's progress, the way a run's pools are built."""

    items = _items(str((resources or GameResources()).root))
    progress = progress or FULL_PROGRESS

    def unlocked(item_id: int) -> bool:
        info = items.get(item_id)
        return info is None or info.achievement is None or progress.unlocked(info.achievement)

    return unlocked


MAX_COLLECTIBLE = 732  # the highest collectible id in Repentance+; ids above it are mods'
TAINTED_LOST = 31  # PlayerType: the character with a whitelist of his own
KEEPERS = (14, 33)  # Keeper and Tainted Keeper, whose runs refuse the ``nokeeper`` tag
THE_LOST = 10
BIRTHRIGHT, SACRED_ORB = 619, 691
NO_GREED, NO_KEEPER, NO_LOST_BIRTHRIGHT = "nogreed", "nokeeper", "nolostbr"
_LOST_QUALITY, _LOST_ODDS, _LOST_SHIFT = 2, 5, 18  # see ``off_limits_for``
_ORB_QUALITY, _ORB_ODDS, _ORB_SHIFT = 2, 3, 19  # Sacred Orb, the same shape one triple further along


def off_limits_for(character: int, run_seed: int = 0, resources: GameResources | None = None, *,
                   greed: bool = False, collectibles: frozenset[int] = frozenset()) -> frozenset[int]:
    """Items this run never rolls out of a pool.

    Every rule here lives in ``ItemConfig::Item``'s availability check (**0x3300d0**), which the weighted walk
    calls for each candidate, and each one reads the item's tag field (**+0xB8**, whose names are in
    ``items_metadata.xml``'s ``tags=``) or its quality (**+0xC0**):

    * **Greed and Greedier refuse ``nogreed``** (tag 0x20000; 0x33043D compares the difficulty with 2 and 3).
    * **Keeper and Tainted Keeper refuse ``nokeeper``** (0x200000; 0x33049D asks whether a player of type 14 or
      33 is in the run).
    * **The Lost with Birthright refuses ``nolostbr``** (0x400000; 0x3304CF walks the players for type 10 holding
      collectible 619, which is what the tag's name means).
    * **Sacred Orb (691) drops the cheap items** (0x3305AF): quality **below 2** is unavailable outright, and
      quality **exactly 2** is unavailable on a ``RandomInt(3)`` of zero.
    * **the Tainted Lost rolls a whitelist** (0x330500, run only when a player of type 31 is in the run): without
      the ``offensive`` tag (0x100000) an item is not available -- the game's own ``enums.lua`` calls that tag
      "Whitelisted item for Lost B" -- and an item of quality **below 2** is dropped on a ``RandomInt(5)`` of zero.

    Both quality draws are seeded by the **run** seed plus the item's id, not by the roll (shift 18 for the Lost,
    19 for the Orb -- the triples at VA 0xB1F5A0 and 0xB1F5AC), so the answer holds for the whole run: an item is
    either gone for it or not. One wrinkle is read but not modelled: a predicate on the item (0x330548 /
    0x3305E3) adds 1000 to that seed when it comes out false, and every roll measured so far has it true.

    Measured on five walked runs of the Tainted Lost (2026-10-24): of 151 rolls replayed from the game's own pool
    state, 103 matched with neither of his rules, 141 with the whitelist alone, and **151 of 151** with both.
    """

    banned = set()
    if greed:
        banned.add(NO_GREED)
    if character in KEEPERS:
        banned.add(NO_KEEPER)
    if character == THE_LOST and BIRTHRIGHT in collectibles:
        banned.add(NO_LOST_BIRTHRIGHT)
    orb = SACRED_ORB in collectibles
    if character != TAINTED_LOST and not banned and not orb:
        return frozenset()
    resources = resources or GameResources()
    text = resources.text("items_metadata.xml")
    if text is None:  # an older extraction, before the file was on the list: better no filter than a wrong one
        return frozenset()
    tags = parse_item_tags(text)
    quality = parse_item_quality(text)
    off_limits = set()
    for item in range(1, MAX_COLLECTIBLE + 1):
        names = tags.get(item, frozenset())
        rank = quality.get(item, 0)
        if banned & names:
            off_limits.add(item)
        elif orb and (rank < _ORB_QUALITY
                      or (rank == _ORB_QUALITY and _fixed_draw(run_seed, item, _ORB_ODDS, _ORB_SHIFT))):
            off_limits.add(item)
        elif character == TAINTED_LOST and OFFENSIVE not in names:
            off_limits.add(item)
        elif (character == TAINTED_LOST and rank < _LOST_QUALITY
              and _fixed_draw(run_seed, item, _LOST_ODDS, _LOST_SHIFT)):
            off_limits.add(item)
    return frozenset(off_limits)


def _fixed_draw(run_seed: int, item: int, odds: int, shift: int) -> bool:
    """One of the per-run quality draws above, seeded exactly as 0x330572 and 0x330604 do it."""

    seed = (run_seed + item) & 0xFFFFFFFF
    if seed == 0:  # the game's own guard (cmovne at 0x330581) falls back to 1 + the id
        seed = (1 + item) & 0xFFFFFFFF
    return IsaacRng(seed or 1, shift).next() % odds == 0


_ITEM_KINDS = {"passive": 1, "active": 3, "familiar": 4}  # ItemConfig type, as the walk's filter reads it
SYRINGE = "syringe"  # TAG_SYRINGE = 1 << 1 in the game's enums.lua


@lru_cache(maxsize=4)
def _item_facts(root: str) -> tuple[dict[int, int], frozenset[int]]:
    resources = GameResources(root)
    kinds = {item_id: _ITEM_KINDS.get(info.kind, 1) for item_id, info in _items(root).items()}
    text = resources.text("items_metadata.xml")
    tags = parse_item_tags(text) if text is not None else {}
    return kinds, frozenset(item for item, names in tags.items() if SYRINGE in names)


def item_prices(resources: GameResources | None = None) -> dict[int, tuple[int, int]]:
    """Item id -> (shop price, devil price) out of ``items.xml``, which is what a shop charges (``shop.base_price``)."""

    return {item_id: (info.shop_price, info.devil_price)
            for item_id, info in _items(str((resources or GameResources()).root)).items()
            if info.shop_price or info.devil_price}


def item_kinds(resources: GameResources | None = None) -> dict[int, int]:
    """Item id -> ItemConfig type (1 passive, 3 active, 4 familiar), which ``ONLY_ACTIVE`` rolls filter on."""

    return _item_facts(str((resources or GameResources()).root))[0]


def syringe_items(resources: GameResources | None = None) -> frozenset[int]:
    """Items carrying the game's ``syringe`` tag, which a ``NO_SYRINGE`` roll refuses."""

    return _item_facts(str((resources or GameResources()).root))[1]


def run_pools(run_seed: int, *, level_stage: int, progress: SaveProgress | None = None,
              saved: SavedItemPools | None = None, resources: GameResources | None = None,
              character: int = 0, greed: bool = False,
              collectibles: frozenset[int] = frozenset()) -> RunPools | None:
    """The pools at the start of a floor: the saved state when the run save has it, else the run's fresh pools
    (exact on the first floor only). The game copy is chosen by the saved pool sizes (REPENTOGON has its own)."""

    resources = resources or GameResources()
    root = str(resources.root)
    tables = _tables(root)
    if not tables:
        return None
    progress = progress or FULL_PROGRESS
    items = _items(root)
    off_limits = off_limits_for(character, run_seed, resources, greed=greed, collectibles=collectibles)
    # What a roll with a flags mask would need (``pools.NO_ACTIVE`` and friends); no caller we predict passes
    # one. Both tables are per installation, so they are read once and handed to the pools.
    kinds = item_kinds(resources)
    syringes = syringe_items(resources)

    def unlocked(item_id: int) -> bool:
        info = items.get(item_id)
        return info is None or info.achievement is None or progress.unlocked(info.achievement)

    if saved is not None:
        sizes = [len(pool) for pool in saved.weights]
        for table in tables:
            if [len(pool) for pool in table] == sizes:
                pools = ItemPools.new_run(run_seed, table, unlocked)
                pools.off_limits, pools.item_kinds, pools.syringes = off_limits, kinds, syringes
                if pools.apply_saved(saved.weights, set(saved.exhausted)):
                    return RunPools(pools, True)
    # No save: REPENTOGON's copy first when it is there, since that is the game its users start.
    fresh = ItemPools.new_run(run_seed, tables[-1], unlocked)
    fresh.off_limits, fresh.item_kinds, fresh.syringes = off_limits, kinds, syringes
    return RunPools(fresh, level_stage == 1)
