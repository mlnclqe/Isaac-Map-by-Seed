"""Which items the pedestals of a generated floor will hold.

A room's pedestals get their items when the room is first entered, from the pool state at that moment. Each room is
predicted from the pool state at the floor's start, so an item can only be off when two rooms of the floor want the
same item or a roll in an earlier room used up the last of it.

* Layout pedestals (5.100.0) roll with RNG(InitSeed, 35).next(); the InitSeed comes from the room's spawn seed
  (``contents.spawns``). Checked on Treasure Rooms of four floors.
* A random pickup (5.0.0) that becomes an item (contents.room_contents.random_pickup_variant) rolls with the second
  draw of RNG(InitSeed, 35).
* The boss room's reward rolls with the first draw of RNG(room award seed, 35) (the pedestal's InitSeed is the third);
  a Double Trouble room's second reward rolls with the fourth draw. Some bosses give their own item instead
  (``boss_own_rewards``: Mom's Polaroid and Negative, Steven, Gish, C.H.A.D., the horsemen, ...).
* The pool comes from the room (exe 0x3EBE20 -> ItemPool::GetPoolForRoom 0x332DC0): a table by room type, the Treasure
  pool for every other room; a boss challenge uses the Boss pool, The Fallen's room the Devil pool. Greed mode swaps
  the table for its Greed pools, and there only the Treasure Room at cell 85 (Game+0x18370, set at 0x343ADD) keeps the
  Treasure pool: the other one rolls from the Boss pool.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Mapping

from ..contents.room_contents import COLLECTIBLE, random_pickup_variant
from ..contents.spawns import room_seeds, roll_spawns
from ..core.rng import IsaacRng
from .pools import (BIBLE_UPGRADE, POOL_COUNT, ROSARY, ROSARY_BEAD, ROSARY_BEAD_POOLS,
                    ItemPools, roll_seed)
from .shop import (ADOPTION_PAPERS, SHOP_SLOT, base_price, discounted, item_pool_of_kind, pickup_of_kind,
                   shop_sale_slot, shop_slot_kinds)

PEDESTAL = (5, 100)
RANDOM_PICKUP = (5, 0)
# The Crane Game holds one item and rolls it on entering the room, straight from its OWN InitSeed -- no RNG step
# in between, unlike a pedestal (02TE R2C2 GREED The Shop: the slot's init_seed 3053737787 is the seed the game
# logged for the roll). Its two call sites (0x25D9E6, 0x25E8C2) roll pool 23 with no flags, the Treasure pool
# behind it and **518 Buddy in a Box** as the default item, which is what the pushed 0x206 really is.
CRANE_GAME, CRANE_POOL, CRANE_DEFAULT = (6, 16), 23, 518
SHOP = 2
_KEEPER_SHOPS = 100  # Tainted Keeper's shop layouts (subtype 100..119) fill their slots another way
# Room type -> PoolType (ItemPool+0x69C, filled at 0x2F1366); a room type not listed rolls from the Treasure pool.
ROOM_POOLS = {2: 1, 4: 0, 5: 2, 7: 5, 8: 5, 10: 12, 12: 6, 14: 3, 15: 4, 20: 8, 22: 1, 24: 26, 29: 24}
# Greed mode's copy of the table (ItemPool+0x718, 0x2F1430): these pools become their Greed versions.
GREED_POOLS = {0: 16, 1: 18, 2: 17, 3: 19, 4: 20, 5: 22, 12: 21}
TREASURE, BOSS, CHALLENGE, DEVIL = 4, 5, 11, 14
GREED_TREASURE_CELL = 85
THE_FALLEN = 23  # boss id: his room's reward comes from the Devil pool
DEVILS_CROWN = 146  # trinket
_NO_CROWN_SUBTYPE = 34
_BOSS_CHALLENGE = 1
_AWARD_SHIFT = 35
_DOUBLE_TROUBLE_VARIANTS = range(3700, 3850)
THERES_OPTIONS = 249
STEAM_SALE = 64  # collectible: every shop price is one discount lower
CHAOS, TMTRAINER = 402, 721
# Damocles puts a second pedestal beside every one the room places; 656 is the passive copy the run keeps.
DAMOCLES = (577, 656)
_DAMOCLES_SHIFT = 21


def damocles_seed(init_seed: int) -> int:
    """The InitSeed of the pedestal Damocles adds next to one: the third draw of RNG(its InitSeed, 21).

    Read off 7REA Y3QT (Hard), which carried Damocles from Depths II on: 7 copies over Depths II's Treasure and
    Secret Rooms, the two Blue Womb Treasure Rooms and a Mausoleum dungeon, each with the item the log shows.
    The copies are rolled after every pedestal of the room, in the same order and from the same pool; where the
    copy lands is a free-space search (usually the next cell), so it is not predicted.
    """

    rng = IsaacRng(init_seed, _DAMOCLES_SHIFT)
    rng.next()
    rng.next()
    return rng.next()


@dataclass(frozen=True)
class PredictedItem:
    room_index: int
    grid_index: int
    room_type: int
    item_id: int
    source: str  # "pedestal" (room layout), "shop" (a shop slot that holds an item), "shop pickup",
                 # "boss reward", "damocles" or "crane" (the item inside a Crane Game)
    fixed: bool = False  # the layout names the item itself
    cell: tuple[int, int] | None = None  # the pedestal's grid cell in the layout (None for a boss reward)
    pickup: tuple[int, int] | None = None  # "shop pickup": the pickup (variant, subtype) instead of an item (item_id 0)
    price: int = 0  # what a shop asks for it (``shop.base_price``); 0 where nothing is for sale


def boss_reward_seeds(award_seed: int, second_reward: bool) -> list[int]:
    draws = IsaacRng(award_seed, _AWARD_SHIFT)
    values = [draws.next() for _ in range(4)]
    return [values[0], values[3]] if second_reward else [values[0]]


# Bosses that give their own item instead of a roll while it is still available (exe 0x3FD052..0x3FD2EC, the room
# award's boss branch): Conquest, Headless Horseman, C.H.A.D., Gish. (Baby Plum's Plum Flute needs a flag set in the
# fight, so her room is predicted as a plain roll: 5 of 5 logged rooms rolled.)
_OWN_ITEM = {38: 181, 22: 130, 21: 96, 19: 99}
STEVEN, STEVEN_ITEM, LITTLE_STEVEN = 20, 50, 100  # Little Steven unless RandomInt(6) is 0, then Steven
_HORSEMEN = (9, 10, 11, 12, 22, 38)  # and the two pony riders once their pony is gone
CUBE_OF_MEAT, BALL_OF_BANDAGES = 73, 207  # a horseman's piece: one the player already has first, else RandomInt(2)
MOM_BOSSES = (6, 89)  # Mom (and Mausoleum's Mom): The Polaroid and The Negative, no roll (16 of 16 logged)
POLAROID, NEGATIVE, DADS_NOTE = 327, 328, 668
MAUSOLEUM_MOM = 89  # through Depths II's Strange Door she leaves Dad's Note instead (J0Q6 PE83), which starts the Ascent


def boss_own_rewards(boss_id: int, state: ItemPools, award_seed: int, collectibles: frozenset[int], *,
                     strange_door: bool = False) -> list[int] | None:
    """The items a boss gives in place of the pool roll, or None when it rolls like any boss (checked on the logs:
    Steven 2/2, Mom 16/16, Gish; the RNG draw is the first of RNG(award seed, 35), the one a plain roll would use).
    ``strange_door``: the floor was entered through Depths II's Strange Door."""

    first = IsaacRng(award_seed, _AWARD_SHIFT).next()
    if boss_id == MAUSOLEUM_MOM and strange_door:
        return [DADS_NOTE]
    if boss_id in MOM_BOSSES:
        return [item for item in (POLAROID, NEGATIVE) if state.is_unlocked is None or state.is_unlocked(item)] or None
    item = _OWN_ITEM.get(boss_id)
    if item is not None and state.available(item):
        return [state.take(item)]
    if boss_id == STEVEN and (state.available(STEVEN_ITEM) or state.available(LITTLE_STEVEN)):
        return [state.take(LITTLE_STEVEN if state.available(LITTLE_STEVEN) and first % 6 else STEVEN_ITEM)]
    if boss_id in _HORSEMEN:
        piece = BALL_OF_BANDAGES if first % 2 else CUBE_OF_MEAT
        if CUBE_OF_MEAT in collectibles:
            piece = CUBE_OF_MEAT
        elif BALL_OF_BANDAGES in collectibles:
            piece = BALL_OF_BANDAGES
        return [state.take(piece)]
    return None


def room_pool(room_type: int, subtype: int, grid_index: int, *, greed: bool = False, devil_crown: bool = False) -> int:
    """``devil_crown``: a player held Devil's Crown when the floor was made, so its Treasure Rooms are devil ones
    (flag 0x800 set in PlaceRoom 0x338BC8 via 0x34D8D0: type 4, not subtype 34, in Greed only the cell-85 one)."""

    if room_type == TREASURE and devil_crown and subtype != _NO_CROWN_SUBTYPE and (not greed or grid_index == GREED_TREASURE_CELL):
        room_type = DEVIL
    elif room_type == BOSS and subtype == THE_FALLEN:
        room_type = DEVIL
    elif room_type == CHALLENGE and subtype == _BOSS_CHALLENGE:
        room_type = BOSS
    elif room_type == TREASURE and greed and grid_index != GREED_TREASURE_CELL:
        room_type = BOSS
    pool = ROOM_POOLS.get(room_type, 0)
    return GREED_POOLS.get(pool, pool) if greed else pool


def bible_upgrades(collectibles: frozenset[int], trinkets: frozenset[int]) -> list[int]:
    """Each pool's bible-upgrade counter for a player holding these items (``ItemPools._bible``)."""

    upgrades = [BIBLE_UPGRADE if ROSARY in collectibles else 0] * POOL_COUNT
    if ROSARY_BEAD in trinkets:
        for pool in ROSARY_BEAD_POOLS:
            upgrades[pool] += BIBLE_UPGRADE
    return upgrades


def predict_floor(rooms: Iterable, pools: ItemPools, *, collectibles: frozenset[int] = frozenset(),
                  trinkets: frozenset[int] = frozenset(), rosary_bead: int = 0, character: int = 0, greed: bool = False,
                  first_boss_room: int | None = None, strange_door: bool = False,
                  item_facts: Mapping[int, tuple[int, int]] | None = None) -> list[PredictedItem]:
    """Items for every room with pedestals, shop items (or a boss reward); each room is rolled from its own copy of
    the pools.

    ``collectibles``: what the player holds; There's Options (249) adds a second boss reward, like Double Trouble;
    Steam Sale (64) discounts every shop price; Chaos (402) rolls every item from a random pool; TMTRAINER (721)
    makes glitched items, so nothing is predicted.
    ``trinkets``: Adoption Papers (184) fills the shop from the Baby Shop pool, Devil's Crown (146) the Treasure Rooms
    from the Devil pool, Rosary Bead (7) gives the Shop and the Library a chance of The Bible (the Rosary, item 72,
    gives it to every pool). ``rosary_bead``: that trinket's multiplier -- above 1 (a golden copy, or Mom's Box)
    every roll can come out as the Rosary itself (``ItemPools._rosary``).
    ``character``: Keeper's shops sell bombs and keys instead of hearts.

    ``first_boss_room``: the boss room an XL floor's second one is reached through. The second boss is always fought
    after it, so its reward rolls from the pool without the first reward (J0Q6 PE83 Basement XL: 14, then 29).
    ``strange_door``: a Mausoleum / Gehenna II entered through Depths II's Strange Door (Mom leaves Dad's Note).
    ``item_facts``: item id -> (shop price, devil price) out of ``items.xml``, which is what a shop charges for it
    (``shop.base_price``); without it every item is priced as the usual 15."""

    item_facts = item_facts or {}

    def asking_price(item_id: int, room_type: int) -> int:
        """What a shop wants for that item; 0 anywhere a room does not sell what it holds."""

        if room_type != SHOP:
            return 0
        price, devil = item_facts.get(item_id, (0, 0))
        return base_price(PEDESTAL[1], item_price=price, devil_price=devil, room_type=room_type)

    if TMTRAINER in collectibles:
        return []
    pools = pools.copy()
    pools.chaos, pools.greed = CHAOS in collectibles, greed
    # Rosary Bead (trinket 7) and the Rosary (item 72) give the pools a chance of The Bible instead of the item
    # that was rolled (see ItemPools._bible). The counter is not in the run save, so what the player holds is all
    # there is to go on: it is set here, not added to, so predicting the same floor twice gives the same chance.
    pools.bible_upgrades = bible_upgrades(collectibles, trinkets)
    pools.rosary_bead = rosary_bead
    rooms = list(rooms)
    steam_sale = STEAM_SALE in collectibles
    bosses = sorted((room for room in rooms if room.room_type == BOSS), key=lambda room: room.index != first_boss_room)
    boss_state = None  # the pools after the boss rooms before, in the order they are fought
    found: list[PredictedItem] = []
    for room in [room for room in rooms if room.room_type != BOSS] + bosses:
        if room.placement_seed is None or room.entry is None:
            continue
        pool = room_pool(room.room_type, room.subtype, room.grid_index, greed=greed, devil_crown=DEVILS_CROWN in trinkets)
        seeds = room_seeds(room.placement_seed)
        state = (boss_state if room.room_type == BOSS and boss_state is not None else pools).copy()
        shop_kinds = None
        if room.room_type == SHOP:
            keeper_shop = _KEEPER_SHOPS <= room.subtype < _KEEPER_SHOPS + 20
            shop_kinds = shop_slot_kinds(seeds.award, greed=greed and not keeper_shop, keeper_shop=keeper_shop)
            sale_slot = None if greed or keeper_shop else shop_sale_slot(seeds.award)
        else:
            sale_slot = None
        shop_slots = 0
        damocles = [] if any(item in collectibles for item in DAMOCLES) else None
        for outcome in roll_spawns(seeds.spawn, room.contents_entry.layout.spawns):
            point = room.contents_entry.layout.spawns[outcome.point_index]
            cell = (point.grid_x, point.grid_y)
            if (outcome.entity_type, outcome.variant) == SHOP_SLOT and shop_kinds is not None:
                slot_index = shop_slots
                kind = shop_kinds[slot_index % len(shop_kinds)]
                shop_slots += 1
                kind_pool = item_pool_of_kind(kind, pool, adoption_papers=ADOPTION_PAPERS in trinkets)
                if kind_pool is not None:
                    if greed and kind_pool != pool:
                        kind_pool = GREED_POOLS.get(kind_pool, kind_pool)
                    item = state.get_collectible(kind_pool, roll_seed(outcome.init_seed))
                    price = asking_price(item, room.room_type)
                    discounts = (1 if steam_sale else 0) + (1 if sale_slot is not None and slot_index == sale_slot else 0)
                    if discounts:
                        price = discounted(price, discounts)
                    found.append(PredictedItem(room.index, room.grid_index, room.room_type, item, "shop", cell=cell,
                                               price=price))
                elif (pickup := pickup_of_kind(kind, character, roll_seed(outcome.init_seed))) is not None:
                    price = base_price(pickup[0], pickup[1], room_type=room.room_type)
                    discounts = (1 if steam_sale else 0) + (1 if sale_slot is not None and slot_index == sale_slot else 0)
                    if discounts:
                        price = discounted(price, discounts)
                    found.append(PredictedItem(room.index, room.grid_index, room.room_type, 0, "shop pickup", cell=cell,
                                               pickup=pickup, price=price))
                continue
            if (outcome.entity_type, outcome.variant) == RANDOM_PICKUP and outcome.roll:
                # A random pickup that turns into an item rolls it from the room's pool with the second draw of
                # RNG(InitSeed, 35), the draw that picked "item" (3 of 3 dumped).
                if random_pickup_variant(outcome.roll, outcome.subtype) == COLLECTIBLE:
                    draws = IsaacRng(outcome.init_seed, _AWARD_SHIFT)
                    draws.next()
                    item = state.get_collectible(pool, draws.next())
                    found.append(PredictedItem(room.index, room.grid_index, room.room_type, item, "pedestal", cell=cell,
                                               price=asking_price(item, room.room_type)))
                continue
            if (outcome.entity_type, outcome.variant) == CRANE_GAME and outcome.init_seed:
                item = state.get_collectible(CRANE_POOL, outcome.init_seed, default_item=CRANE_DEFAULT)
                found.append(PredictedItem(room.index, room.grid_index, room.room_type, item, "crane", cell=cell))
                continue
            if (outcome.entity_type, outcome.variant) != PEDESTAL:
                continue
            if outcome.subtype > 0:
                found.append(PredictedItem(room.index, room.grid_index, room.room_type, outcome.subtype, "pedestal",
                                           True, cell, price=asking_price(outcome.subtype, room.room_type)))
                continue
            item = state.get_collectible(pool, roll_seed(outcome.init_seed))
            found.append(PredictedItem(room.index, room.grid_index, room.room_type, item, "pedestal", cell=cell,
                                       price=asking_price(item, room.room_type)))
            if damocles is not None:
                damocles.append(outcome.init_seed)
        # Damocles' copies are rolled after every pedestal of the room, in the same order and from the same pool.
        for init_seed in damocles or ():
            item = state.get_collectible(pool, roll_seed(damocles_seed(init_seed)))
            found.append(PredictedItem(room.index, room.grid_index, room.room_type, item, "damocles"))
        if room.room_type == BOSS and not greed:  # Greed's boss waves pay out elsewhere
            second = room.variant in _DOUBLE_TROUBLE_VARIANTS or THERES_OPTIONS in collectibles
            own = boss_own_rewards(room.subtype, state, seeds.award, collectibles, strange_door=strange_door)
            rolls = boss_reward_seeds(seeds.award, second)
            if own is not None:  # the own item replaces the first roll (Mom's room has no roll at all)
                rolls = [] if room.subtype in MOM_BOSSES else rolls[1:]
            for item in own or ():
                found.append(PredictedItem(room.index, room.grid_index, room.room_type, item, "boss reward", True))
            for seed in rolls:
                item = state.get_collectible(pool, seed)
                found.append(PredictedItem(room.index, room.grid_index, room.room_type, item, "boss reward"))
            if first_boss_room is not None:
                boss_state = state
    return found
