"""What the shop slots (pickup 5.150) of a room turn into.

Found in isaac-ng.exe and checked on 26 shops and 9 Greed shops of the mod's room dumps:

* The first shop slot of a room fills a table of 8 slot kinds (``Room`` 0x413D90), from RNG(room award seed, 35):
  - a normal shop: kinds 0..8 shuffled (i from 8 down to 1, j = next() % (i + 1)), the first 8 kept, then slot
    ``next() & 1`` becomes kind 8 (an item from the room's pool) -- so one or two items;
  - Greed mode: key, heart, item (greedShop), item (greedBoss), then 4 kinds from ``next() % 10`` (0x413D00).
* Each slot spawned takes the next kind, in the layout's spawn order (``RoomDescriptor`` +0xAC, wrapping after 8).
* A kind that is an item rolls ``GetCollectible`` with the pedestal roll seed, RNG(InitSeed, 35).next() (0x414A50).

Not modelled: Angel / Devil / Black Market rooms (not on the map) and the random subtype of cards, pills and hearts.
The ordinary shop's sale slot is ``shop_sale_slot``; prices themselves are below (``base_price``).
"""

from __future__ import annotations

from ..core.rng import IsaacRng

SHOP_SLOT = (5, 150)
COLLECTIBLE = 100  # pickup variant 5.100, the only slot whose price comes from the item itself
_SHOP_SHIFT = 35
_KINDS = 9
ROOM_POOL_ITEM = 8  # an item from the room's own pool (the shop pool in a shop)
# Slot kind -> PoolType of the item it holds (Greed mode swaps each for its Greed pool, like the rooms).
ITEM_KINDS = {9: 2, 10: 0, 12: 3, 13: 4, 14: 5, 17: 1, 18: 28}
BABY_SHOP_KIND = 18
ADOPTION_PAPERS = 184  # trinket: shop items come from the Baby Shop pool
_GREED_FIXED = (3, 0, ROOM_POOL_ITEM, 9)
_GREED_RANDOM = (3, 1, 0, 4, 8, 10, 5, 2, 6, 11)  # next() % 10 -> kind (VA 0x813D5C)
# Slot kind -> the pickup (variant, subtype) it becomes (0x414A50); subtype 0 = one the game rolls.
PICKUP_KINDS = {0: (10, 1), 1: (40, 1), 2: (70, 0), 3: (30, 1), 4: (10, 3), 5: (90, 1), 6: (300, 0), 7: (69, 1),
                11: (350, 0), 15: (10, 0), 16: (300, 0), 19: (10, 4), 21: (300, 92)}
HEART = 10
KEEPER, TAINTED_KEEPER = 14, 33  # get a bomb or a key where a heart would be


_BOMB, _KEY = (40, 1), (30, 1)


def pickup_of_kind(kind: int, character: int = 0, roll: int | None = None) -> tuple[int, int] | None:
    """The pickup a non-item slot kind shows, None when it is not known (an item, kind 20).

    Keeper and Tainted Keeper get no hearts (exe 0x2DFE43): with ``roll`` (the slot's RNG(InitSeed, 35).next()) the
    next draw of RNG(roll, 35) picks a bomb when odd, a key when even (6 of 6 Keeper shop dumps)."""

    pickup = PICKUP_KINDS.get(kind)
    if pickup is not None and pickup[0] == HEART and character in (KEEPER, TAINTED_KEEPER):
        if roll is None:
            return None
        return _BOMB if IsaacRng(roll, _SHOP_SHIFT).next() & 1 else _KEY
    return pickup


_KEEPER_SHOP_KINDS = (11, 3, 1, 6, 5, 2)  # Tainted Keeper's shops (subtype 100..119), exe 0x4140B6


def _shuffle(values: list[int], rng: IsaacRng) -> None:
    for index in range(len(values) - 1, 0, -1):
        other = rng.next() % (index + 1)
        values[index], values[other] = values[other], values[index]


def _normal_slots(rng: IsaacRng) -> list[int]:
    kinds = list(range(_KINDS))
    _shuffle(kinds, rng)
    slots = kinds[:8]
    slots[rng.next() & 1] = ROOM_POOL_ITEM
    return slots


def shop_slot_kinds(award_seed: int, *, greed: bool = False, keeper_shop: bool = False) -> list[int]:
    rng = IsaacRng(award_seed, _SHOP_SHIFT)
    if keeper_shop:
        # Two picks of the shuffled list, three items (shop, boss, treasure), then the list with its first two turned
        # into items is shuffled again for two more slots, and the last slot is a treasure item.
        kinds = list(_KEEPER_SHOP_KINDS)
        _shuffle(kinds, rng)
        slots = [kinds[0], kinds[1], ROOM_POOL_ITEM, 9, 10]
        kinds[0], kinds[1] = ROOM_POOL_ITEM, 10
        _shuffle(kinds, rng)
        return slots + [kinds[0], kinds[1], 10]
    if greed:
        return list(_GREED_FIXED) + [_GREED_RANDOM[rng.next() % 10] for _ in range(4)]
    return _normal_slots(rng)


def shop_sale_slot(award_seed: int) -> int | None:
    """The ordinary shop's discounted slot (RoomDescriptor +0xAE): 0..7, or None when the sale roll says no.

    The same RNG(award seed, 35) first builds the slot-kind list; the sale rolls come immediately after that
    (exe 0x413D90..0x41473D): RandomInt(3) == 0 means no sale, otherwise RandomInt(6) is the slot index.
    """

    rng = IsaacRng(award_seed, _SHOP_SHIFT)
    _normal_slots(rng)
    if rng.random_int(3) == 0:
        return None
    return rng.random_int(6)


def item_pool_of_kind(kind: int, room_pool: int, *, adoption_papers: bool = False) -> int | None:
    """The pool a slot kind rolls from, None for a plain pickup. ``room_pool`` is the room's (Greed-mapped) pool."""

    if adoption_papers and kind in (ROOM_POOL_ITEM, 17):
        kind = BABY_SHOP_KIND
    if kind == ROOM_POOL_ITEM:
        return room_pool
    return ITEM_KINDS.get(kind)


# --- what a shop asks for its wares (exe 0x4151E0, the one function that reads ItemConfig's prices) ------------
# The base price is a table on the pickup, and only a collectible asks the item itself:
#   * a red heart (10.1 / 10.2) costs 3 (0x415577);
#   * a golden key (30.2) and a golden bomb (40.4) cost 10 (0x4155D9);
#   * a Grab Bag / Black Sack (5.69) costs 7, everything else 5 (0x415689, `edi == 0x45` picks the 7);
#   * a collectible (5.100) costs what ``items.xml`` says in ``shopprice`` -- ItemConfig +0x7E, read signed at
#     0x415655 -- and 15 when it says nothing. In an **Angel Room** an item of price 15 whose ``devilprice`` is 2
#     costs 30 instead (0x415659: room type 15, both values checked).
# A price of 0 means the game gives it away; this layer only prices what a shop sells.
PRICE_DEFAULT_ITEM = 15
PRICE_ANGEL_ITEM = 30  # an Angel Room item with devilprice 2 (0x415677)
PRICE_PICKUP = 5  # the fallback for every other pickup (0x415689)
GRAB_BAG = 69  # 5.69 Grab Bag / Black Sack: 7 coins
PRICE_GRAB_BAG = 7
_PRICE_BY_PICKUP = {(10, 1): 3, (10, 2): 3, (30, 2): 10, (40, 4): 10}  # red hearts, a golden key, a golden bomb
ANGEL_ROOM, DEVIL_PRICE_TWO = 15, 2


def base_price(variant: int, subtype: int = 0, *, item_price: int = 0, devil_price: int = 0,
               room_type: int = 2) -> int:
    """What a shop slot costs before any discount. ``item_price``/``devil_price`` are the item's own numbers."""

    if variant == COLLECTIBLE:
        price = item_price or PRICE_DEFAULT_ITEM
        if (room_type == ANGEL_ROOM and price == PRICE_DEFAULT_ITEM
                and devil_price == DEVIL_PRICE_TWO):
            return PRICE_ANGEL_ITEM
        return price
    if variant == GRAB_BAG:
        return PRICE_GRAB_BAG
    return _PRICE_BY_PICKUP.get((variant, subtype), PRICE_PICKUP)


def discounted(price: int, discounts: int = 1) -> int:
    """A sale slot (or Steam Sale) cuts the price: one discount halves it, more divide by that many plus one.

    Exe 0x4163A8: one discount is an integer halving that rounds toward zero (15 -> 7, 10 -> 5), and anything
    above that goes through ``price / (discounts + 1)`` in floating point and is rounded (0x4163C6).
    """

    if discounts <= 0 or price <= 0:
        return price
    if discounts == 1:
        return price // 2
    return round(price / (discounts + 1))
