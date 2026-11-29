"""Special rooms, placed into dead ends in the executable's order (0x00339480..0x0033CB24).

Most rooms follow one pattern: draw a selector seed from the level RNG, pick a
layout, take a dead end that fits it, then roll whether the room really
appears. A room that does not appear gives its dead end back (at the end of the
list), and its layout weight stays lowered anyway.
"""

from __future__ import annotations

import struct
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Iterable, Iterator

from ..core.rng import IsaacRng
from .bosses import BossPick, BossPools, BossUnlocks
from .plan import FloorPlan, FloorRoom, block_boss_surroundings, reshape_end_room, take_end_room, take_xl_boss_room
from .room_pool import (RoomCatalog, RoomEntry, RoomQuery, RoomWeights, f32, pick_room,
                        pick_room_or_fallback, shape_door_mask)
from .secret_rooms import place_secret_room, place_ultra_secret_room, secret_excluded_cells, ultra_excluded_cells

_BOSS_PICK_SHIFT = 39
_SUPER_SECRET_SHIFT = 9
_SHOP_SHIFT = 19
_CURSE_SHIFT = 66
_ULTRA_PICK_SHIFT = 71  # the Ultra Secret's layout seed, stepped off the secret seed (VA 0xB1F81C, exe 0x33C941)
_SECOND_SECRET_SHIFT = 1  # Luna's second Secret Room steps the secret seed with this one (VA 0xB1F4D4, exe 0x33C7D5)
_MINESHAFT_SHIFT = 34
_SURPRISE_BOTH_SHIFT = 12  # the 1-in-1000 that lets a floor have two Greed rooms (VA 0xB1F558)
_GLASSES_ROLL_SHIFT = 61  # Broken Glasses' 1-in-2, off the room's own spawn seed (VA 0xB1F7A4, exe 0x33E435)
_REPENTANCE_STAGE_TYPES = frozenset({4, 5})  # Downpour .. Corpse: the glasses do nothing there (exe 0x33E422)
_DESCRIPTOR_SHIFT = 12  # a room's placement seed -> decoration, spawn, award (``contents.spawns.room_seeds``)
MIRROR_ROOM_SUBTYPE, MINESHAFT_ROOM_SUBTYPE = 34, 10
GRAVE_ROOM_VARIANT = 3  # "Grave Room" in the special rooms file; 4..9 are its bonus graves
KNIFE_PIECE_1 = 626
BLACK_CANDLE = 260  # no curse roll at all (floor_start)
LUNA = 589  # a second Super Secret Room (exe 0x338ED9), which moves every special placed after it
VOODOO_HEAD = 599  # a second Curse Room
BIRTHRIGHT = 619  # on Cain: the Arcade on every floor, its own layout, free (``PlayerState.cain_birthright``)
BROKEN_GLASSES = 187  # trinket: one more item in the Treasure Room (``place_broken_glasses``)
FRAGMENTED_CARD = 102  # trinket: a second Secret Room, like Luna's (exe 0x33C522). One copy is enough --
# the block asks the multiplier and throws the answer away -- and holding both it and Luna still gives
# two, because each writes the same loop count (Luna at 0x33C6CC, the card at 0x33C549).
_FLOAT_SCALE = struct.unpack("<f", struct.pack("<I", 0x2F7FFFFE))[0]
_DOUBLE_BOSS_VARIANTS = range(3700, 3850)  # two-boss arenas, re-rolled up to 50 times
VOID_STAGE = 12
_VOID_BOSS_LIMIT = 70
# Mom, Mega Satan, Ultra Greed, Hush, then the table at VA 0xBAB5D0.. (repeats kept out of the set).
_VOID_EXCLUDED_BOSSES = frozenset({6, 55, 62, 63, 60, 43, 50, 23, 67, 69, 61, 57, 44, 64, 56, 65, 47, 45, 52, 9, 10, 18, 32,
                                   36, 27, 13, 14, 20, 17, 28, 2, 1, 21, 3, 4, 34, 37, 29, 26})
# MiniBoss subtype -> "already used this run" bit (Game+0x26548), in the game's order.
_MINIBOSS_USED_BITS = ((2, 9), (3, 10), (1, 11), (0, 12), (5, 13), (6, 14))
_SUPER_MINIBOSS = {2: 9, 3: 10, 1: 8, 0: 7, 5: 12, 6: 13}  # the "super" layouts of each sin (exe 0x33B5C3)
_KRAMPUS, _KRAMPUS_USED_BIT = 14, 32
# Game state flags generation reads: the sins and Krampus already spawned (set while a floor is made) and flag 8,
# which makes a Library 1 in 4 (exe 0x33B0BA; not set by generation).
# Flags 15 and 16: the run has already met Greed / Super Greed in a Shop or a Secret Room. The game marks them when
# such a room is entered and its layout is built (exe 0x33E6CD, 0x33E6C1), and generation reads them: once both are
# marked no room is turned into a Greed room again, and the room that is picks Super Greed. They stay out of
# GENERATION_BITS -- the guesser that reconstructs the sins a floor started from must not juggle them (it costs two
# floors of the dumped corpus), and marking them is a guess anyway, since the room has to be entered for real.
GREED_USED_BIT, SUPER_GREED_USED_BIT = 15, 16
# Game state flags a machine's payout raises; the Greed roll adds them to its chance and clears them (0x33D212).
GREED_BONUS_BITS = {30: 0.1, 31: 0.02}
# The Greed roll starts a little higher while the player is carrying money (exe 0x33D1EF: player + 0x1368,
# the coin count, against 20; the base at .rdata 0xBAA47C is 1.05 instead of 0xBAA454's 1.0).
GREED_RICH_COINS, GREED_RICH_BASE = 20, 1.05
SURPRISE_BITS = frozenset({GREED_USED_BIT, SUPER_GREED_USED_BIT})
GENERATION_BITS = frozenset({bit for _, bit in _MINIBOSS_USED_BITS} | {_KRAMPUS_USED_BIT})
LIBRARY_BIT = 8
# Game state flag 47 (Game+0x2654C & 0x8000): the way back up was begun -- set when Mausoleum / Gehenna II is entered
# through Depths II's Strange Door (J0Q6 PE83, PY70 RQEL, 8ZEQ W8F8; not on the alt-path chain). Mom's room there is
# then Mausoleum's own boss layout, not the special list's (exe 0x339282).
BACKWARDS_PATH_BIT = 47
SAVED_RUN_BITS = GENERATION_BITS | SURPRISE_BITS | set(GREED_BONUS_BITS) | {LIBRARY_BIT, BACKWARDS_PATH_BIT}
_MOM_MAUSOLEUM = 89
# The stage that branch asks for is the constant 31 (`push 0x1f` at exe 0x3392C1), not the floor's own list: Gehenna
# (32) has no boss room at all, and its Mom comes from Mausoleum's list just the same (NB62 TFYZ, 1AKV H9VS).
_MAUSOLEUM_ROOM_STAGE = 31

# REPENTOGON ships its own isaac-ng.exe -- an older build of the game (linked 2025-05-02, against the current
# 2026-04-21 one), kept in the "Repentogon" folder and launched instead of the Steam executable. Two things it does
# differently reach the floors, and both only matter for dumps, because the app predicts the game the user runs:
#
# * the Library draws its layout seed BEFORE the subtype: vanilla (0x33AF8E) calls RandomInt and then advances the
#   level RNG inline for the seed, while REPENTOGON's build (file offset 0x3348B2) advances into esi first and calls
#   RandomInt after it. The layout decides which dead end the Library reshapes, so the swap can move every special
#   room placed after it;
# * the Telescope Lens raises the Planetarium chance by a flat 0.15 + 0.09 (0x347D2A..0x347D41), with no step for a
#   golden lens or Mom's Box. The current build splits that step into 0.09 / 0.18 / 0.33 (0x34DDD8..0x34DDF5).
_REPENTOGON_BUILD: ContextVar[bool] = ContextVar("repentogon_build", default=False)


@contextmanager
def repentogon_build() -> Iterator[None]:
    """Inside the block the floor is made the way the executable REPENTOGON ships makes it."""

    token = _REPENTOGON_BUILD.set(True)
    try:
        yield
    finally:
        _REPENTOGON_BUILD.reset(token)


def is_repentogon_build() -> bool:
    """Whether the floor is being made the way REPENTOGON's own build does (see ``repentogon_build``)."""

    return _REPENTOGON_BUILD.get()


def lens_planetarium_step(lens: int) -> float:
    """What a held Telescope Lens adds to the Planetarium chance on top of its flat 0.15 (exe 0x34DDD8).

    ``lens`` is ``trinket_multiplier``: 1 plain, 2 golden or with Mom's Box, 3 both. REPENTOGON's older build knows
    none of that and always adds 0.09.
    """

    if _REPENTOGON_BUILD.get():
        return 0.09
    return 0.33 if lens >= 3 else 0.18 if lens == 2 else 0.09

# Room types.
BOSS, SUPER_SECRET, SHOP, TREASURE, SECRET, ULTRA_SECRET = 5, 8, 2, 4, 7, 29
PLANETARIUM, DICE, SACRIFICE, LIBRARY, CURSE, MINIBOSS, CHALLENGE = 24, 21, 13, 12, 10, 6, 11
CHEST, ARCADE, ISAACS, BARREN = 20, 9, 18, 19
# Player types the special rooms check (exe 0x33ADBE, 0x33BD82, 0x339FE1).
CAIN, LAZARUS, LAZARUS_RISEN, TAINTED_KEEPER = 2, 8, 11, 33
# Trinkets that let a Shop / Treasure Room appear from the Womb on (exe 0x339C0A, 0x33A2C3).
SILVER_DOLLAR, BLOODY_CROWN, HOLY_CROWN, WICKED_CROWN = 110, 111, 155, 161


def late_room_allowed(level_stage: int, stage_type: int, trinkets: frozenset[int], womb_trinket: int) -> bool:
    """Stages 7-8 need ``womb_trinket``; Sheol needs the Wicked Crown, the Cathedral the Holy Crown; stages 9, 11+ never."""

    if level_stage < 7:
        return True
    if level_stage < 9:
        return womb_trinket in trinkets
    if level_stage == 10 and stage_type in (0, 1):
        return (WICKED_CROWN if stage_type == 0 else HOLY_CROWN) in trinkets
    return False


class AttemptFailed(Exception):
    """This layout attempt cannot host the floor; the floor is generated again."""

    def __init__(self, step: str) -> None:
        super().__init__(step)
        self.step = step


GOLDEN_HORSE_SHOE, PAY_TO_WIN = 82, 112  # trinkets read by the Treasure Room pick (exe 0x33A47E, 0x33A5A8)
_MOMS_BOX, _GOLDEN_TRINKET = 439, 0x8000


def trinket_multiplier(raw_trinkets: Iterable[int], collectibles: Iterable[int], trinket_id: int) -> int:
    """0 without the trinket, 1 plain, 2 golden or with Mom's Box, 3 both (raw ids: golden bit included)."""

    held = next((trinket for trinket in raw_trinkets if trinket & 0x7FFF == trinket_id), None)
    if held is None:
        return 0
    golden, box = bool(held & _GOLDEN_TRINKET), _MOMS_BOX in set(collectibles)
    return 1 + (golden or box) + (golden and box)


def is_low_health(hearts: int, max_hearts: int, soul_hearts: int, bone_hearts: int = 0,
                  character: int | None = None) -> bool:
    """Exe 0x33C268, in half hearts: less than one red heart and no soul heart, or no containers and at most one
    soul heart. The loop reads red hearts at player+0x1344 and containers at +0x1340 -- they were the other way round
    here until YLD0 27X0 Caves II (one red heart of six containers, no soul) showed the game give its bedroom.
    For every health type but soul (???) and coin (Keeper) the containers count bone hearts twice (+0x1d88)."""

    if character not in (4, 14, 25, 33):
        max_hearts += bone_hearts * 2
    return (hearts < 2 and soul_hearts <= 0) or (max_hearts <= 0 and soul_hearts <= 2)


@dataclass(frozen=True)
class PlayerState:
    """What the player carries when entering the floor; only these thresholds matter."""

    keys: int = 0
    coins: int = 0
    full_health: bool = True
    character: int = 0  # PlayerType id (0 Isaac, 2 Cain, 8 Lazarus, 11 Lazarus Risen, 33 Tainted Keeper, ...)
    birthright: bool = False
    # Items that change the Planetarium chance (exe 0x34DBD0).
    crystal_ball: bool = False  # collectible 158
    magic_8_ball: bool = False  # collectible 194
    telescope_lens: int = 0  # trinket 152: 0 none, 1 plain, 2 golden or with Mom's Box, 3 both
    trinkets: frozenset[int] = frozenset()  # held trinket ids; the crowns and Silver Dollar open late shops/treasure
    collectibles: frozenset[int] = frozenset()  # held item ids that change generation (Knife Piece 1 -> mineshaft)
    devil_room_visited: bool = False  # this run (game state flag 6): The Fallen can replace a chapter boss
    low_health: bool = False  # see ``is_low_health``: lets a bedroom appear 1 in 5 (The Lost always is)
    horse_shoe: int = 0  # trinket 82 Golden Horse Shoe, counted like the Telescope Lens (``trinket_multiplier``)
    broken_glasses: int = 0  # trinket 187, counted the same way: 2 (golden) always wins its 1-in-2
    rosary_bead: int = 0  # trinket 7, counted the same way: above 1 a roll can hand out the Rosary (ItemPools._rosary)
    # Coins put into the Donation Machine since the last Greed roll (Game+0x2656C): each takes 0.05 off it.
    donations: int = 0

    @property
    def cain_birthright(self) -> bool:
        return self.character == CAIN and self.birthright


@dataclass(frozen=True)
class FloorRules:
    level_stage: int
    stage_type: int
    difficulty: str
    room_stage: int  # RoomConfig stage of the floor's own .stb
    is_xl: bool
    planetarium_chance: float
    player: PlayerState = PlayerState()
    ultra_stage: int | None = None  # list tried before the special rooms for the Ultra Secret layout
    blocked_cells: tuple[int, ...] = ()  # grid cells no room may use
    shop_levels: tuple[int, int] = (3, 3)  # store upgrades of a fully progressed save
    # 1 in N MiniBoss rooms from stage 3 on is a "super" sin: 80 on a new save, then 30 / 10 / 5 as the save
    # progresses (exe 0x33B410); a fully progressed save has 5.
    super_miniboss_odds: int = 5
    library_choices: int = 5  # Library subtype = RandomInt(this): 1 + highest store upgrade (exe 0x33AF88)
    planetariums_unlocked: bool = True  # achievement 406: a rolled Planetarium is placed (exe 0x33AACF)
    strange_door: bool = True  # achievement 635: Depths II gets its way into Mausoleum/Gehenna (exe 0x33C663)
    boss_unlocks: BossUnlocks = BossUnlocks()
    double_trouble_locked: frozenset[int] = frozenset()  # boss subtypes a Double Trouble arena may not hold (0x3390E3)
    forgotten_graves: bool = True  # achievement 390: the Dark Room grave room can be a "bonus" grave (0x33C863)
    # Coins given to the Donation Machine since the last Greed roll (Game+0x2656C): each takes 0.05 off its chance.
    donations: int = 0

    @property
    def adjusted_stage(self) -> int:
        """Alt-path floors count one stage further in these rules."""

        return self.level_stage + (self.stage_type in (4, 5))


@dataclass
class SpecialRooms:
    boss: BossPick
    boss_room: int
    boss_entry: RoomEntry
    super_secret_rooms: list[int] = field(default_factory=list)
    shop_room: int = -1
    treasure_rooms: list[int] = field(default_factory=list)
    secret_seed: int = 0
    secret_room: int = -1
    last_secret_room: int = -1  # with Luna the second one; what ``place_surprise_minibosses`` reads
    miniboss_placed: bool = False  # a sin (or Krampus) really appeared: no Greed room then (exe 0x33BAC1)
    ultra_room: int = -1


def _unit(value: int) -> float:
    return f32(f32(float(value)) * _FLOAT_SCALE)


GREED_SUBTYPE, SUPER_GREED_SUBTYPE = 4, 11
_SURPRISE_THIRD = f32(1.0 / 3.0)
# A Secret Room needs a level stage above 4, a Shop above 3 (exe 0x33D302, 0x33D3AC).
_SURPRISE_SECRET_ABOVE, _SURPRISE_SHOP_ABOVE = 4, 3


def surprise_miniboss_chance(donated: int = 0, used_bits: Iterable[int] = (), coins: int = 0) -> float:
    """How likely a Shop or a Secret Room is turned into a Greed room (exe 0x33D1D6..0x33D2AC).

    The game starts from 1.0, or **1.05 while the first player holds 20 coins or more**, adds 0.1 for game state
    flag 30 and 0.02 for flag 31, takes 0.05 off for each of up to five coins given to the Donation Machine since
    the last such roll (``Game + 0x2656C``, which this very roll zeroes), then divides the lot by three. Both flags
    are raised by a machine paying out (bit 30 at exe 0x26483B, bit 31 at 0x2C247B) and are taken off again by this
    very roll, so they say "a machine paid since the last Greed roll" and nothing more.

    **The coin threshold was the last unread piece, and it was read 2026-10-23.** ``0x33D1EA`` asks the game for
    player 0 and compares ``player + 0x1368`` with 20; that offset is the coin count (the same field the Arcade's
    "five coins" test reads), so no new dump field was needed -- the mod has always written the coins down. 315 of
    the 2538 single-player floor dumps carry 20 coins or more, and the corpus stays whole with the higher base,
    which is as much of a measurement as this layer allows: no dumped floor's roll falls between 1/3 and 0.35.

    Nothing in the corpus donates or carries those flags, so those two bonuses are still reading, not measurement.
    """

    chance = f32(GREED_RICH_BASE if coins >= GREED_RICH_COINS else 1.0)
    for bit, bonus in GREED_BONUS_BITS.items():
        if bit in used_bits:
            chance = f32(chance + bonus)
    return f32(f32(chance - f32(f32(float(min(donated, 5))) * 0.05)) * _SURPRISE_THIRD)


def _surprise_layout(room: FloorRoom, catalog: RoomCatalog, weights: RoomWeights,
                     used_bits: set[int]) -> RoomEntry | None:
    """The MiniBoss layout a flagged room is built from (exe 0x33E678..0x33E713).

    Greed while the run has not met him, Super Greed afterwards. The pick asks the special rooms list for the room's
    own shape and difficulty 1, seeded with the room's spawn seed stepped once by shift 1, and it asks for a layout
    with **every door slot the shape has** -- not the doors this room really opened. The weights are taken as they
    stand and the run's own table is left alone, hence ``weights.copy()``.

    **The door requirement is what the last four disagreements were (2026-10-23).** Of the 36 Greed rooms in the
    corpus the family was always right and the variant right in 32; the four misses were all Super Greed, and in
    each ours was exactly one variant later than the game's. The cause is layout **2143** (``Super Greed (copy)``),
    the only one of the ten Greed and Super Greed layouts whose door mask is 0x0d rather than 0x0f: the game never
    picks it, so its four fellows are the whole pool and the roll lands one place earlier. Asking for the shape's
    full door mask drops it, and then all 36 agree -- Greed's own five layouts are 0x0f already, which is why that
    family was right all along. Every dumped Greed room is a 1x1, so 0x0f is the only mask measured; the shape's own
    slots are what the game must be asking for, since the layout replaces the whole room and has to carry whatever
    door the floor opened.
    """

    if room.placement_seed is None:
        return None
    descriptor = IsaacRng(room.placement_seed, _DESCRIPTOR_SHIFT, strict=True)
    descriptor.next()  # the decoration seed; the spawn seed is the second draw
    seed = IsaacRng(descriptor.next(), _SECOND_SECRET_SHIFT, strict=True).next()
    subtype = SUPER_GREED_SUBTYPE if GREED_USED_BIT in used_bits else GREED_SUBTYPE
    query = RoomQuery(0, MINIBOSS, subtype=subtype, shape=int(room.shape),
                      required_doors=shape_door_mask(int(room.shape)), min_difficulty=1, max_difficulty=1)
    return pick_room(catalog, weights.copy(), query, seed)


def place_surprise_minibosses(plan: FloorPlan, rules: FloorRules, specials: SpecialRooms, catalog: RoomCatalog,
                              weights: RoomWeights, used_bits: set[int]) -> None:
    """Greed in a Shop or a Secret Room (exe 0x33D1D6..0x33D3E8), the last thing the placement does.

    Two draws off the level RNG, one room each and in this order: the Secret Room first, then the Shop. The room that
    gets one blocks the other unless a 1-in-1000 roll says otherwise, so a floor normally has one at most. Because
    this happens after the layout is final it moves no room -- the room keeps its type, its variant and its place on
    the map, and only its contents come from the MiniBoss layout, which is why a dump of such a room reads as a
    Secret Room holding Super Greed.

    Two things shut the gate. A floor whose MiniBoss room really appeared gets nothing: placing it zeroes this very
    gate (exe 0x33BAC1, right after the room is added), and that is what shuts out most floors. A run that has met
    both Greed and Super Greed gets nothing either (exe 0x33D150). That second test is reached on every floor: the
    branch at 0x33CDE3 jumps straight into it while ``alt_extra_rooms`` is zero, and otherwise the extra-room loop
    runs first and counts the local down (``dec`` at 0x33D0AB) until the test at 0x33D121 lets it fall through at
    0x33D125 into the very same place.

    The bit the room marks is really marked when the room is **entered**, not here: a dumped room the pilot never
    opened is flagged while bits 15/16 stay clear. So marking it here assumes the player goes in, and ``used_bits``
    read out of a save is the state *after* that floor -- it already holds the bit this floor's own room set. The
    comparison tools allow for that; a live run's save is written before the floor and needs no allowance.
    """

    level = plan.level_rng
    chance = surprise_miniboss_chance(rules.donations, used_bits, rules.player.coins)
    allowed = not specials.miniboss_placed and not SURPRISE_BITS <= used_bits
    for room_id, above in ((specials.last_secret_room, _SURPRISE_SECRET_ABOVE),
                           (specials.shop_room, _SURPRISE_SHOP_ABOVE)):
        # Both rolls are drawn whatever came of the other room (exe 0x33D361).
        if not _unit(level.next()) < chance:
            continue
        if not allowed or room_id < 0 or rules.level_stage <= above:
            continue
        entry = _surprise_layout(plan.rooms[room_id], catalog, weights, used_bits)
        if entry is None:
            continue  # no layout: the game takes the flag off again (exe 0x33E722)
        plan.rooms[room_id].surprise_entry = entry
        used_bits.add(SUPER_GREED_USED_BIT if entry.subtype == SUPER_GREED_SUBTYPE else GREED_USED_BIT)
        if IsaacRng(level.state, _SURPRISE_BOTH_SHIFT, strict=True).random_int(1000) != 0:
            allowed = False


def place_broken_glasses(plan: FloorPlan, rules: FloorRules, specials: SpecialRooms, catalog: RoomCatalog,
                         weights: RoomWeights) -> None:
    """One more item in the Treasure Room while a player holds Broken Glasses (exe 0x33E40B..0x33E666).

    Not a placement at all: the room is placed and kept as it is, and when it is BUILT the game asks the floor's own
    room file for a layout of the next subtype up -- 0 (one item) becomes 1, and 2 (Pay to Win's restock layouts)
    becomes 3, while a room that already offers two is left alone (0x33E60E). The descriptor keeps its own variant,
    exactly like a Greed room, so the floor dump shows the plain Treasure Room and only the room dump shows the
    swap: measured on `RM8N E0GM` 2026-10-16, where three of five Treasure Rooms were created as 7.4.0 / 5.4.0 /
    10.4.0 and entered as 45.4.1 / 38.4.1 / 46.4.1.

    The roll is 1 in 2 (not the 33% the wiki gives), drawn off the room's own spawn seed with the shift triple at
    VA 0xB1F7A4, and the trinket's multiplier is the bar it has to beat: a golden one (2) always wins. On the
    alternate path (stage types 4 and 5) the whole block is skipped.

    **The door requirement, settled 2026-10-24.** The pick wants a layout with every door slot the shape has, not
    the doors this room really opened -- the same thing the Greed swap wanted, found there first. Of the nine
    two-item Treasure layouts of shape 1 only five carry 0x0f (36, 38, 42, 45, 46), and asking for the room's own
    doors let the other four into the pool and shifted the roll. That is what the old note here called "right only
    if variant 42's weight were already 0.1": `RM8N E0GM` Basement II wanted 45 and this picked 42, its neighbour
    in the five. With the shape's mask the corpus has no two-item Treasure Room left that this gets wrong, and no
    walked run is needed after all.
    """

    multiplier = rules.player.broken_glasses
    if not multiplier or rules.stage_type in _REPENTANCE_STAGE_TYPES:
        return
    for room_id in specials.treasure_rooms:
        room = plan.rooms[room_id]
        if room.entry is None or room.placement_seed is None or room.entry.subtype not in (0, 2):
            continue
        descriptor = IsaacRng(room.placement_seed, _DESCRIPTOR_SHIFT, strict=True)
        descriptor.next()  # the decoration seed; the spawn seed the pick uses is the second draw
        spawn = descriptor.next()
        if IsaacRng(spawn, _GLASSES_ROLL_SHIFT, strict=True).random_int(2) >= multiplier:
            continue
        seed = IsaacRng(spawn, _SECOND_SECRET_SHIFT, strict=True).next()
        # The pick asks for layouts that carry **every door slot the shape has** -- the same requirement the Greed
        # swap turned out to have (found there on 2026-10-23), and what makes every dumped swap agree.
        query = RoomQuery(rules.room_stage, TREASURE, subtype=room.entry.subtype + 1, shape=int(room.shape),
                          required_doors=shape_door_mask(int(room.shape)))
        # The room is rebuilt from scratch on every visit, so the run's own weights are left alone. The fallback to
        # stage 0 is where the Treasure Rooms actually live -- no floor's own .stb holds one, the same as the first
        # pick in ``_treasure``.
        entry = pick_room_or_fallback(catalog, weights.copy(), query, seed, 0)
        if entry is not None:
            room.swapped_entry = entry


def shop_subtype(rolls: list[int], rules: FloorRules) -> int:
    """Shop level 0..4, 10/11 for the rare good/bad shops, +100 for Tainted Keeper."""

    first, second = rules.shop_levels
    level = rolls[0] % first + rolls[1] % second
    if rolls[2] & 1 == 0 or rules.difficulty != "HARD":
        level = first - 2 + second
    low = rolls[3] & 0xFF
    subtype = 11 if low == 0 else 10 if low == 1 and level >= 2 else level
    return subtype + 100 if rules.player.character == TAINTED_KEEPER else subtype


class SpecialRoomPlacer:
    def __init__(self, plan: FloorPlan, rules: FloorRules, catalog: RoomCatalog, weights: RoomWeights,
                 bosses: BossPools, used_bits: set[int]) -> None:
        self.plan = plan
        self.rules = rules
        self.catalog = catalog
        self.weights = weights
        self.bosses = bosses
        self.used_bits = used_bits
        self.miniboss_placed = False
        self.level = plan.level_rng
        # The exe keeps the dead end a block took and the layout it picked in two stack slots ([ebp-0xe4] and
        # [ebp-0xec]). A block that jumps past its own take -- the MiniBoss with every sin used -- still reads them,
        # so they have to outlive the block that filled them (see ``_miniboss``).
        self._slot: tuple[int, RoomEntry | None] = (-1, None)

    # --- helpers -------------------------------------------------------------

    def _pick(self, seed: int, room_type: int, **query) -> RoomEntry:
        entry = pick_room(self.catalog, self.weights, RoomQuery(0, room_type, **query), seed)
        if entry is None:
            raise LookupError(f"the special rooms file has no layout of room type {room_type} ({query})")
        return entry

    def _place_or_return(self, room_id: int, entry: RoomEntry, appears: bool, seed: int | None) -> None:
        if room_id < 0:
            return
        if appears:
            self.plan.assign(room_id, entry, seed)
        else:
            # Handed back as it is, still carrying the shape the layout grew it into: undoing that reshape costs
            # 23 of the 142 walk-dump floors (133 -> 110), so the game keeps it too.
            self.plan.dead_ends.append(room_id)

    def _boss_layout(self, boss: BossPick) -> tuple[RoomEntry | None, int]:
        """Exe 0x339080. A boss id: its arenas, re-rolled while a Double Trouble one comes up. A negative id: a Double
        Trouble arena from that variant on (50 of them), re-rolled while it holds a boss the save has not unlocked."""

        seed = self.level.next()
        private = IsaacRng(seed, _BOSS_PICK_SHIFT, strict=True)
        if boss.boss_id == _MOM_MAUSOLEUM and BACKWARDS_PATH_BIT in self.used_bits:
            query = RoomQuery(_MAUSOLEUM_ROOM_STAGE, BOSS, subtype=boss.boss_id)
            return pick_room(self.catalog, self.weights, query, private.next()), seed
        if boss.boss_id < 0:
            first = -boss.boss_id
            query = RoomQuery(0, BOSS, min_variant=first, max_variant=first + 49)
            redo = lambda entry: entry.subtype in self.rules.double_trouble_locked  # noqa: E731
        else:
            query = RoomQuery(0, BOSS, subtype=boss.boss_id)
            redo = lambda entry: entry.variant in _DOUBLE_BOSS_VARIANTS  # noqa: E731
        for retries_left in range(50, -1, -1):
            entry = pick_room(self.catalog, self.weights, query, private.next())
            if entry is None or not redo(entry) or retries_left == 0:
                return entry, seed
        raise AssertionError("unreachable")

    # --- the sequence ----------------------------------------------------------

    def place_all(self) -> SpecialRooms:
        specials = self._bosses()
        self._super_secret(specials)
        specials.secret_seed = self.level.next()  # saved; seeds the Secret and Ultra Secret picks later
        self._shop(specials)
        self._treasure(specials)
        self._planetarium()
        if self.rules.level_stage < 11:  # the Dark Room / Chest skip straight to the bedroom check (exe 0x33AB4B)
            self._dice_or_sacrifice()
            self._library()
            self._curse()
            self._miniboss()
            self._challenge()
            self._chest_or_arcade()
        if self.rules.level_stage < 7:  # no bedrooms from the Womb on (exe 0x33C0F0)
            self._isaacs()
        self._alt_path_end_room()
        self._secret(specials)
        self._grave_room()
        self._ultra_secret(specials)
        specials.miniboss_placed = self.miniboss_placed
        return specials

    def _bosses(self) -> SpecialRooms:
        rules, plan = self.rules, self.plan
        boss = self.bosses.pick(rules.level_stage, rules.stage_type, rules.room_stage, rules.boss_unlocks)
        entry, seed = self._boss_layout(boss)
        if entry is None:
            raise AttemptFailed("Boss RoomConfig")
        room = take_xl_boss_room(plan, entry) if rules.is_xl else take_end_room(plan, entry, farther_than=1)
        if room < 0:
            raise AttemptFailed("Boss geometry")
        if not reshape_end_room(plan, room, entry.shape, entry.door_mask):
            raise AttemptFailed("Boss geometry validation")
        plan.rooms[room].assign(entry, seed)
        specials = SpecialRooms(boss, room, entry)
        if rules.level_stage == VOID_STAGE:
            self._void_bosses()

        last_boss_room = room
        if rules.is_xl:
            # XL floors get a second boss room grown next to the first one.
            second_room = self._grow_second_boss_room(room, entry.door_mask)
            level_state = self.level.state
            second = self.bosses.pick(rules.level_stage + 1, rules.stage_type, rules.room_stage, rules.boss_unlocks)
            second_entry, second_seed = self._boss_layout(second)
            if second_entry is None:
                raise AttemptFailed("Boss[1] RoomConfig")
            if second_room < 0 or not reshape_end_room(plan, second_room, second_entry.shape, second_entry.door_mask):
                raise AttemptFailed("Boss[1] geometry")
            # The room keeps the seed it drew (spawn and award seeds of both boss rooms match 17 dumped XL floors),
            # so it has its own contents and boss reward; the level draw itself is rolled back on success.
            plan.rooms[second_room].assign(second_entry, second_seed)
            self.level.state = level_state
            last_boss_room = second_room
        if rules.level_stage == 3:
            block_boss_surroundings(plan, last_boss_room)
        return specials

    def _void_bosses(self) -> None:
        """The Void's extra boss rooms after Delirium (exe 0x33953C..0x3397C6).

        5 + RandomInt(4) rooms. The candidates are boss ids 0..69 except Mom, Mega Satan, Ultra Greed, Hush and a fixed
        list (the Horsemen, first chapter bosses, ...), shuffled with the level RNG (i from n-1 down, j = next() % (i+1));
        each takes a boss layout and a dead end. A missing layout, or a missing dead end before the fifth room, throws
        the layout attempt away."""

        count = self.level.random_int(4) + 5
        candidates = [boss for boss in range(_VOID_BOSS_LIMIT) if boss not in _VOID_EXCLUDED_BOSSES]
        for index in range(len(candidates) - 1, 0, -1):
            other = self.level.next() % (index + 1)
            candidates[index], candidates[other] = candidates[other], candidates[index]
        for placed in range(count):
            entry, seed = self._boss_layout(BossPick(candidates[placed], -1, 0))
            if entry is None:
                raise AttemptFailed("Void boss RoomConfig")
            room = take_end_room(self.plan, entry, farther_than=1)
            if room < 0 or not reshape_end_room(self.plan, room, entry.shape, entry.door_mask):
                if placed >= 5:
                    return
                raise AttemptFailed("Void boss geometry")
            self.plan.rooms[room].assign(entry, seed)

    def _grow_second_boss_room(self, boss_room: int, boss_doors: int) -> int:
        plan = self.plan
        plan.sync_generator()
        generator = plan.generator
        options = generator.candidates_around(boss_room)
        generator.shuffle(options)
        placed_index = -1
        for option in options:
            if not generator.is_free((option.column, option.line), option.shape):
                continue
            if generator.neighbor_count(option.link) >= 2 or not boss_doors & (1 << option.parent_slot):
                continue
            placed = generator.place(option)
            placed.dead_end = True
            placed_index = placed.index
            break
        for layout_room in generator.rooms:
            generator.refresh_doors(layout_room)
        for room in plan.rooms:
            room.doors = generator.rooms[room.index].doors
            room.neighbors = set(generator.rooms[room.index].neighbors)
        if placed_index >= 0:
            r = generator.rooms[placed_index]
            plan.rooms.append(FloorRoom(r.index, r.column, r.line, r.shape, r.parent_direction, r.link, r.distance, r.doors, set(r.neighbors)))
            plan.room_map[:] = generator.room_map
        return placed_index

    def _super_secret(self, specials: SpecialRooms) -> None:
        """Exe 0x338ED9..0x338F99. Luna asks for a SECOND Super Secret Room: the block is a loop over a count that is
        2 while the player holds it and 1 otherwise, and each turn draws its own layout and takes its own dead end.

        A later room that finds no dead end only ends the loop; the attempt is thrown away just when the FIRST one
        cannot be placed (exe 0x338FA1). Because this runs second, right after the boss, a second room here moves every
        special after it -- which is how a Luna run's Shop and Curse Room end up swapped.
        """

        private = IsaacRng(self.level.next(), _SUPER_SECRET_SHIFT, strict=True)
        wanted = 2 if LUNA in self.rules.player.collectibles else 1
        for placed in range(wanted):
            seed = private.next()
            entry = pick_room(self.catalog, self.weights, RoomQuery(0, SUPER_SECRET), seed)
            if entry is None:
                raise AttemptFailed("RoomType8 RoomConfig")
            room = take_end_room(self.plan, entry)
            if room < 0:
                if placed:
                    return
                raise AttemptFailed("RoomType8 geometry")
            self.plan.rooms[room].assign(entry, seed)
            specials.super_secret_rooms.append(room)

    def _shop(self, specials: SpecialRooms) -> None:
        rules = self.rules
        if not late_room_allowed(rules.level_stage, rules.stage_type, rules.player.trinkets, SILVER_DOLLAR):
            return
        private = IsaacRng(self.level.next(), _SHOP_SHIFT, strict=True)
        subtype = shop_subtype([private.next() for _ in range(4)], self.rules)
        seed = self.level.next()
        entry = pick_room(self.catalog, self.weights, RoomQuery(0, SHOP, subtype=subtype), seed)
        if entry is None:
            raise AttemptFailed("Shop RoomConfig")
        room = take_end_room(self.plan, entry)
        if room < 0:
            raise AttemptFailed("Shop geometry")
        self.plan.rooms[room].assign(entry, seed)
        specials.shop_room = room

    def _treasure(self, specials: SpecialRooms) -> None:
        rules = self.rules
        if not late_room_allowed(rules.level_stage, rules.stage_type, rules.player.trinkets, BLOODY_CROWN):
            return
        first_level_state = None
        for iteration in range(2 if rules.is_xl else 1):
            name = "Treasure" if iteration == 0 else f"Treasure[{iteration}]"
            # Exe 0x33A424: 1 in 100 the two-item layouts (subtype 1); else a second roll gives them 15 in
            # 100 / multiplier while a player holds Golden Horse Shoe. Pay to Win adds 2 (its restock layouts).
            # The count in the exe comes from 0x5BEA80 -> 0x3CB6E0 and does NOT match our multiplier on every run:
            # HT4V J0P2 (plain shoe) only fits a divisor of 50, XYAL MJRT (plain shoe, Mom's Purse, Pay to Win)
            # only fits 100, and NGV2 BCXD (shoe + Mom's Box) only fits 33 -- see docs/tasks.md.
            player = rules.player
            if self.level.next() % 100 == 0:
                double = True
            else:
                divisor = 100 // max(1, player.horse_shoe)
                double = self.level.next() % divisor < 15 and player.horse_shoe > 0
            subtype = int(double) + (2 if PAY_TO_WIN in player.trinkets else 0)
            seed = self.level.next()
            entry = pick_room_or_fallback(self.catalog, self.weights, RoomQuery(rules.room_stage, TREASURE, subtype=subtype), seed, 0)
            if entry is None:
                raise AttemptFailed(f"{name} RoomConfig")
            room = take_end_room(self.plan, entry)
            if room < 0:
                raise AttemptFailed(f"{name} geometry")
            # The XL floor's second Treasure Room keeps its own seed too, though its draws are rolled back below
            # (room dumps of 8ZEQ W8F8 and J0Q6 PE83 Basement XL).
            self.plan.rooms[room].assign(entry, seed)
            specials.treasure_rooms.append(room)
            if iteration == 0:
                first_level_state = self.level.state
        if rules.is_xl:
            self.level.state = first_level_state

    def _planetarium(self) -> None:
        rules = self.rules
        seed = self.level.next()
        entry = self._pick(seed, PLANETARIUM)
        room = take_end_room(self.plan, entry)
        appears = False
        if room >= 0:
            # Rolled even at chance 0 (Womb without a Telescope Lens, ...), exe 0x33AA55.
            seed = self.level.next()
            appears = _unit(seed) < f32(rules.planetarium_chance) and rules.planetariums_unlocked
        # Like the Dice Room, the room is placed with its appear roll as the seed (spawn seeds of 4 room dumps).
        self._place_or_return(room, entry, appears, seed)

    def _dice_or_sacrifice(self) -> None:
        player = self.rules.player
        if self.level.next() % 50 == 0:
            room_type = DICE
        else:
            room_type = DICE if self.level.next() % 5 == 0 and player.keys > 1 else SACRIFICE
        seed = self.level.next()
        entry = self._pick(seed, room_type)
        room = take_end_room(self.plan, entry)
        # The rolls come before the end-room check (exe 0x33AD80): they are drawn even when no dead end was free.
        roll = self.level.next()
        appears = roll % 7 == 0
        if not appears:
            # Lazarus (either form) passes the health check on any health.
            allowed = player.full_health or player.character in (LAZARUS, LAZARUS_RISEN)
            roll = self.level.next()
            appears = roll & 3 == 0 and allowed
        # The room is placed with the last appear roll as its seed, not the layout pick seed: the Dice Room's floor
        # slab (from the spawn seed) matches 3/3 in-game dumps only this way.
        self._place_or_return(room, entry, appears, roll)

    def _library(self) -> None:
        if _REPENTOGON_BUILD.get():
            seed = self.level.next()
            subtype = self.level.next() % self.rules.library_choices
        else:
            subtype = self.level.next() % self.rules.library_choices
            seed = self.level.next()
        entry = self._pick(seed, LIBRARY, subtype=subtype, reduce_weight=False)
        room = take_end_room(self.plan, entry)
        # Drawn even without a free dead end (exe 0x33B04F); only the placement needs the room.
        seed = self.level.next()
        appears = seed % 20 == 0
        if not appears:
            seed = self.level.next()
            appears = seed & 3 == 0 and 8 in self.used_bits
        self._place_or_return(room, entry, appears, seed)  # the last appear roll seeds the room (room dumps)

    def _curse(self) -> None:
        """Exe 0x33B129: one Curse Room, two with Voodoo Head, which also tries its own layouts (subtype 1) first."""

        private = IsaacRng(self.level.next(), _CURSE_SHIFT, strict=True)
        voodoo = VOODOO_HEAD in self.rules.player.collectibles
        for _ in range(2 if voodoo else 1):
            entry = None
            if voodoo:
                entry = pick_room(self.catalog, self.weights, RoomQuery(0, CURSE, subtype=1), private.next())
            if entry is None:
                entry = self._pick(private.next(), CURSE, subtype=0)
            room = take_end_room(self.plan, entry)
            self._slot = (room, entry)  # exe 0x33B29A / 0x33B207: the room and the layout the MiniBoss may inherit
            # The placement seed is drawn even when no dead end was free: the exe reaches 0x33B30B whatever
            # GetNewEndRoom returned and only skips the AddRoom at 0x33B37E. With Voodoo Head the second turn of
            # the loop then picks its layout from a private RNG that has moved on.
            seed = private.next()
            if seed & 1:
                seed = private.next()
            if room < 0:
                continue
            self.plan.rooms[room].assign(entry, seed)

    def _miniboss(self) -> None:
        rules = self.rules
        krampus = False
        if rules.adjusted_stage >= 3:
            # From stage 3 on (alt floors count one further, exe 0x33B406): 1 in 10 is Krampus (while he has not
            # appeared), else 1 in N is a "super" sin.
            krampus = self.level.next() % 10 == 0 and _KRAMPUS_USED_BIT not in self.used_bits
        used_bit = None
        if krampus:
            self.level.next()
            subtype = _KRAMPUS
            # Krampus marks his bit like any sin. It was only ever read here, so a run whose save says Krampus had
            # appeared could not be reproduced: the set with the bit suppresses him, the set without it never ends
            # with the bit, and generation fell back on the first (BTAG RLWJ Hard Depths I, where the game has him).
            used_bit = _KRAMPUS_USED_BIT
        else:
            is_super = rules.adjusted_stage >= 3 and self.level.next() % rules.super_miniboss_odds == 0
            free_subtypes = [subtype for subtype, bit in _MINIBOSS_USED_BITS if bit not in self.used_bits]
            if not free_subtypes:
                # Every sin was used (failed layout attempts keep their bits too). The exe does not leave the block:
                # with the sin list empty the chosen sin stays negative and 0x33B83D jumps to 0x33B94B, past the
                # layout pick and past the dead-end take. The appear rolls are still drawn, and they decide the fate
                # of whatever the two slots still hold -- the Curse Room's dead end and the Curse Room's own layout:
                # 0x33BA97 adds a second room of that layout on top of it, 0x33BA56 hands the dead end back to the
                # list. Measured on 23 dumped floors where the sins ran out: give-back leaves a doubled cell
                # (HXHR MJ9Y Ashpit II / Gehenna I / Mausoleum II, 861Z T6AQ Mausoleum I, ZH88 CZY0 Gehenna I),
                # a place leaves two Curse Room descriptors in one cell (HXHR MJ9Y Mines I, 861Z T6AQ Mines I).
                roll = self.level.next()
                appears = roll & 3 == 0
                if not appears:
                    roll = self.level.next()
                    appears = rules.adjusted_stage == 1 and roll % 3 == 0
                stale_room, stale_entry = self._slot
                if stale_entry is not None:
                    self._place_or_return(stale_room, stale_entry, appears, roll)
                    self.miniboss_placed = stale_room >= 0 and appears
                return
            subtype = free_subtypes[self.level.next() % len(free_subtypes)]
            used_bit = dict(_MINIBOSS_USED_BITS)[subtype]
            if is_super:
                subtype = _SUPER_MINIBOSS[subtype]
        seed = self.level.next()
        # Stage 7 on asks for difficulty 10, which no MiniBoss layout has, so those floors always take the fallback.
        difficulty = 10 if rules.level_stage >= 7 else 1
        query = RoomQuery(0, MINIBOSS, subtype=subtype, min_difficulty=difficulty, max_difficulty=difficulty)
        entry = pick_room(self.catalog, self.weights, query, seed)
        if entry is None:
            seed = self.level.next()
            entry = self._pick(seed, MINIBOSS, subtype=subtype)
        room = take_end_room(self.plan, entry)
        self._slot = (room, entry)  # exe 0x33B945
        # Drawn even without a free dead end (exe 0x33B98C); only the placement needs the room.
        seed = self.level.next()
        appears = seed & 3 == 0
        if not appears:
            seed = self.level.next()  # always drawn, even where the first-floor rule can't apply
            appears = self.rules.adjusted_stage == 1 and seed % 3 == 0
        self._place_or_return(room, entry, appears, seed)  # the last appear roll seeds the room (room dumps)
        self.miniboss_placed = room >= 0 and appears
        if room >= 0 and appears and used_bit is not None:
            self.used_bits.add(used_bit)

    def _challenge(self) -> None:
        rules = self.rules
        seed = self.level.next()
        # The last floor of a chapter (stage 2, 4, 6 or 8 -- Level+8, set at exe 0x344CD4) gets the boss challenge
        # layouts (exe 0x33BBC2); Sheol / Cathedral do not, nor does an XL floor (RXH2 WEGJ Womb XL: subtype 0).
        boss_challenge = rules.level_stage in (2, 4, 6, 8)
        entry = self._pick(seed, CHALLENGE, subtype=1 if boss_challenge else 0)
        room = take_end_room(self.plan, entry)
        # Drawn even without a free dead end (exe 0x33BCF7); only the placement needs the room.
        seed = self.level.next()  # also the room's placement seed (room dumps)
        even = seed & 1 == 0
        appears = (even or rules.adjusted_stage >= 3) and rules.player.full_health and rules.adjusted_stage >= 2
        self._place_or_return(room, entry, appears, seed)

    def _chest_or_arcade(self) -> None:
        rules, player = self.rules, self.rules.player
        if self.level.next() % 10 == 0:
            room_type = CHEST
        else:
            room_type = CHEST if self.level.next() % 3 == 0 and player.keys > 1 else ARCADE
        # Cain with Birthright always gets the Arcade, its own layout (subtype 1), no coin cost and on any floor
        # up to stage 10 (exe 0x33BEA4, 0x33C035).
        if player.cain_birthright:
            room_type = ARCADE
        seed = self.level.next()
        subtype = -1 if room_type == CHEST else 1 if player.cain_birthright else 0
        entry = self._pick(seed, room_type, subtype=subtype)
        room = take_end_room(self.plan, entry)
        if room_type == ARCADE:
            affordable = player.coins >= 5 or player.cain_birthright
        else:
            affordable = player.keys > 1  # a Chest Room needs keys only
        on_floor = rules.adjusted_stage in (2, 4, 6, 8) or (player.cain_birthright and rules.adjusted_stage <= 10)
        appears = affordable and on_floor
        self._place_or_return(room, entry, appears, seed)

    def _isaacs(self) -> None:
        # An odd roll gives the Barren bedroom (exe 0x33C1C7; the extra check 0x34B5D0 is assumed to pass on chapter floors).
        room_type = BARREN if self.level.next() & 1 else ISAACS
        seed = self.level.next()
        entry = self._pick(seed, room_type)
        room = take_end_room(self.plan, entry)
        # Both rolls come before the end-room check (exe 0x33C336, 0x33C393): drawn even with no free dead end.
        roll = self.level.next()
        appears = roll % 50 == 0
        if not appears:
            # 1 in 5 while a player is low on health (exe 0x33C39D; S2AG JSKQ, The Lost).
            roll = self.level.next()
            appears = roll % 5 == 0 and self.rules.player.low_health
        # Placed with the last appear roll as its seed, like the Library and the Dice Room: at exe 0x33C3EA the
        # value is still in ebx when the room goes in (0x338ab0), while the branch that hands the dead end back
        # reloads ebx from the stack. All 21 dumped bedrooms disagreed with the layout pick seed.
        self._place_or_return(room, entry, appears, roll)

    def _alt_path_end_room(self) -> None:
        """Downpour/Dross II: the mirror room; Mines/Ashpit II with Knife Piece 1: the mineshaft entrance (exe 0x33C422).

        Both need a free dead end: without one the whole layout attempt is thrown away and the floor is generated again.
        """

        rules = self.rules
        if rules.stage_type not in (4, 5):
            # Depths II (or Depths XL): one ordinary room later becomes a subtype-1 layout, the one with the way into
            # Mausoleum/Gehenna; needs achievement 635 (exe 0x33C663). No dead end, no draws.
            if (rules.level_stage == 6 or (rules.level_stage == 5 and rules.is_xl)) and rules.strange_door:
                self.plan.alt_extra_rooms = 1
            return
        if rules.level_stage == 2 or (rules.level_stage == 1 and rules.is_xl):
            seed = self.level.next()
            query = RoomQuery(rules.room_stage, 1, subtype=MIRROR_ROOM_SUBTYPE, min_difficulty=0, max_difficulty=0)
            name = "Mirror room"
        elif (rules.level_stage == 4 or (rules.level_stage == 3 and rules.is_xl)) and KNIFE_PIECE_1 in rules.player.collectibles:
            # Its pick seed is one step of the level RNG under another shift; the level RNG itself does not move.
            seed = IsaacRng(self.level.state, _MINESHAFT_SHIFT).next()
            query = RoomQuery(rules.room_stage, 1, subtype=MINESHAFT_ROOM_SUBTYPE, min_difficulty=0, max_difficulty=0)
            name = "Mineshaft entrance"
        else:
            return
        entry = pick_room(self.catalog, self.weights, query, seed)
        room = take_end_room(self.plan, entry) if entry is not None else -1
        if room < 0:
            raise AttemptFailed(f"{name} geometry")
        # The dead end this takes may be the one the Curse Room is standing in, handed back by the MiniBoss block,
        # and ``Level::AddRoom`` leaves that descriptor in the list (see ``FloorPlan.ghosts``): the game's own dumps
        # of Downpour/Dross II and Mines II show the Curse Room and the mirror (or mineshaft) room in one cell.
        self.plan.assign(room, entry)
        self.plan.alt_extra_rooms = 1 if name == "Mirror room" else 2  # exe [ebp-0xd8], used after the ordinary rooms

    def _secret(self, specials: SpecialRooms) -> None:
        """Exe 0x33C6F8..0x33C80E. Luna gives a SECOND Secret Room as well as a second Super Secret one: the block
        loops while the player holds it, picks from the secret seed, places, and only then steps the seed by one
        xorshift of shift 1 (the triple at VA 0xB1F4D4) -- read out of the machine code; the earlier guess of 71, the
        Ultra Secret's own shift (0xB1F81C), got the second room's layout wrong on 5 of 8 dumped Luna floors.
        """

        rules = self.rules
        query = RoomQuery(rules.room_stage, SECRET)
        seed = specials.secret_seed
        two = LUNA in rules.player.collectibles or FRAGMENTED_CARD in rules.player.trinkets
        for placed in range(2 if two else 1):
            entry = pick_room_or_fallback(self.catalog, self.weights, query, seed, 0)
            if entry is None:
                raise LookupError("no Secret Room layout")
            room = place_secret_room(self.plan, secret_excluded_cells(self.plan, level_stage=rules.level_stage))
            if room >= 0:
                self.plan.rooms[room].assign(entry, seed)
            if not placed:
                specials.secret_room = room
            if room >= 0:
                # The slot the surprise-miniboss block reads is written inside this loop (exe 0x33C79A), so with
                # Luna it holds the second Secret Room: on nine dumped Luna floors the game's Greed room is that one.
                specials.last_secret_room = room
            seed = IsaacRng(seed, _SECOND_SECRET_SHIFT, strict=True).next()

    def _grave_room(self) -> None:
        """The Dark Room's grave room (exe 0x33C841): an ordinary room from the special rooms file in a dead end.

        With The Forgotten unlocked it is a weighted pick of "Grave Room" and its six bonus graves (variants 3..9),
        otherwise always the plain Grave Room (variant 3). No free dead end throws the layout attempt away."""

        rules = self.rules
        if rules.level_stage != 11 or rules.stage_type != 0:
            return
        seed = self.level.next()
        if rules.forgotten_graves:
            entry = pick_room(self.catalog, self.weights, RoomQuery(0, 1, min_variant=GRAVE_ROOM_VARIANT,
                                                                    max_variant=GRAVE_ROOM_VARIANT + 6), seed)
        else:
            entry = next((e for e in self.catalog.group(0, 0, 1) if e.variant == GRAVE_ROOM_VARIANT), None)
        room = take_end_room(self.plan, entry) if entry is not None else -1
        if room < 0:
            raise AttemptFailed("Grave room geometry")
        self.plan.rooms[room].assign(entry, seed)

    def _ultra_secret(self, specials: SpecialRooms) -> None:
        rules = self.rules
        seed = IsaacRng(specials.secret_seed, _ULTRA_PICK_SHIFT, strict=True).next()
        if rules.ultra_stage is None:
            entry = pick_room(self.catalog, self.weights, RoomQuery(0, ULTRA_SECRET), seed)
        else:
            entry = pick_room_or_fallback(self.catalog, self.weights, RoomQuery(rules.ultra_stage, ULTRA_SECRET), seed, 0)
        if entry is None:
            raise LookupError("no Ultra Secret Room layout")
        room = place_ultra_secret_room(self.plan, ultra_excluded_cells(self.plan))
        if room >= 0:
            self.plan.rooms[room].assign(entry, seed)
        specials.ultra_room = room
