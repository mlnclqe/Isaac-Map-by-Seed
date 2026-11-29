"""Per room: every spawn point with its possible entities, plus what actually spawns when the seed is known.

The JSON-like dict shape is what the renderer, the tooltip and the exports use:

    {"grid_x", "grid_y", "guaranteed", "options": [{"entity_type", "variant", "subtype",
      "id", "weight", "label", "notable"}, ...], "resolved": {...}}   # "resolved" only when known
"""

from __future__ import annotations

from dataclasses import dataclass

from ..core.rng import IsaacRng
from ..game_data.rooms import RoomLayout
from ..generation.grid import open_door_cells
from .names import entity_label, is_notable
from .pocket import (CARD, PILL, POCKET_VARIANTS, RANDOM_RUNE, card_kind, pill_colour, random_rune,
                     swapped_pocket)
from .spawns import (FOOLS_GOLD, GOLD_ROCK, LAYOUT_GOLD_ROCK, MINECART, POOP_KINDS, ROCK, converted_rock,
                     gold_rock_cells, poop_kind, rail_carries_minecart, rock_frames, roll_spawns, room_seeds,
                     tinted_rock_cell)

# The start room lists a Revive Machine that only appears in online co-op (the game removes it at once otherwise).
_COOP_ONLY = {(6, 19)}
# Gemini and its two cousins are placed as one entity and spawn their joined baby themselves (see _gemini_partners).
GEMINI, GEMINI_HALVES, GEMINI_BABY_OFFSET = 79, frozenset({0, 1, 2}), 10
# What spawns instead of an entity the save has not unlocked (exe 0x3EC100; achievement = Manager byte offset - 0x4C).
# (type, variant) -> achievement, (type, variant, subtype or None to keep it)
_LOCKED_ENTITIES = {
    (6, 15): (608, (6, 5, None)),  # Hell Game -> Devil Beggar
    (6, 16): (607, (6, 1, None)),  # Crane Game -> Slot Machine
    (6, 17): (616, (5, 10, 3)),  # Confessional -> Soul Heart (7 of 7 room dumps)
    (6, 18): (614, (6, 7, None)),  # Rotten Beggar -> Key Master
    (5, 56): (609, (5, 50, None)),  # Wooden Chest -> Chest
    (5, 57): (601, (5, 60, None)),  # Mega Chest -> Locked Chest
    (5, 58): (611, (5, 50, None)),  # Haunted Chest -> Chest
}
# In Greed mode the game never puts a Blood Donation Machine down: every one of them is a Devil Beggar instead.
# The Greed shop's layouts 8 and 18 ask for 6.2 at their right-hand machine spot and the game spawned 6.5 there in
# 4 of 4 dumps (GREED and GREEDIER, Isaac and the Tainted Lost); no dumped Greed room holds a 6.2 at all, against
# 25 in the ordinary ones. This one is taken from the wiki rather than read in the exe -- see tasks.md for where
# in the exe it is NOT, so the search is not started again.
_GREED_MORPHS = {(6, 2): (6, 5)}  # Blood Donation Machine -> Devil Beggar


def greed_morph(entity_type: int, variant: int) -> tuple[int, int]:
    """What stands in a Greed-mode room instead of ``entity_type.variant`` (see ``_GREED_MORPHS``)."""

    return _GREED_MORPHS.get((entity_type, variant), (entity_type, variant))


# (type, variant, subtype) -> achievement, the subtype that spawns instead (0: the game rolls one of the kind).
_LOCKED_SUBTYPES = {
    (5, 10, 7): (224, 0), (5, 10, 8): (33, 3), (5, 10, 9): (328, 1), (5, 10, 11): (391, 2), (5, 10, 12): (411, 2),
    (5, 20, 5): (242, 0), (5, 20, 6): (240, 0), (5, 20, 7): (613, 0), (5, 30, 4): (333, 0), (5, 40, 4): (226, 0),
    (5, 69, 2): (604, 0), (5, 90, 4): (615, 0),
}


# Dirty Mind (576) turns a rock into poop (exe 0x3ED5AA, before the rock rolls): RNG(spawn roll, 2), second draw as a
# float below min(0.0625 + 0.005 * luck, 0.1); not in crawlspaces, not the room's tinted-rock cell.
DIRTY_MIND, POOP = 576, 1500
_DIRTY_MIND_SHIFT = 2
_DIRTY_MIND_ROCKS = (ROCK, 1001, 1002)
_CRAWLSPACE = 16
_UNIT = 2.3283061589829401e-10  # 2^-32 as the game's float


def dirty_mind_poop(roll: int, luck: float = 0.0) -> bool:
    rng = IsaacRng(roll, _DIRTY_MIND_SHIFT)
    rng.next()
    return min(0.0625 + 0.005 * luck, 0.1) >= rng.next() * _UNIT


# Markers the room editor writes and the game spawns nothing for: in 1200 dumped rooms not one entity of these types
# ever appeared, while the room files place 969.0 at 225 points and 970.1/970.2 at 525. They keep their place in the
# spawn rolls -- the sequence belongs to the room, not to us -- and only the outcome is dropped.
# Type 0 is one of them (2026-10-22): 245 points in 102 layouts offer 0.10, 0.20 or 0.30 -- a heart, a coin and a
# key in the editor's old numbering -- usually against a real pickup or a spiderweb at even weights. In 6000 room
# dumps the game spawned not one entity of type 0, and every cell where our roll picked one was empty on its side
# (52 of 52), so the option takes its turn in the roll and leaves the cell as it is.
_EDITOR_MARKERS = frozenset({0, 969, 970})

# A TNT barrel is a pushable one 1 time in 10 (exe 0x3ED6BB): RNG(spawn roll, 35).next() % 10 == 0 (90/90 dumps).
TNT, MOVABLE_TNT, _MOVABLE_TNT_SHIFT = 1300, 292, 35

# A fireplace burns red 1 time in 40 (exe 0x3EC142): RNG(spawn roll, 7).next() % 40 == 0.
FIREPLACE, RED_FIREPLACE = 1400, 1410
_RED_FIRE_SHIFT, _RED_FIRE_ODDS = 7, 40
# A BLUE fireplace the layout asks for (entity 33.2, not the grid id above) comes out PURPLE (33.3) 1 time in 100,
# and then every fireplace -- any colour -- rolls its SIZE as the subtype, 0..2. Read out of the exe 2026-10-24:
# the function at RVA 0x2D0EC0 (one caller, 0x2D2B21; it opens by reading the fire's own variant), with the RNG
# built inline rather than through ``SetSeed``:
#
#   RNG rng{entity.InitSeed, 35}                  0x2D19F3, triple from VA 0xB1F66C = (5, 9, 7), unique to shift 35
#   if (<the room was built this very frame>) {    0x2D1A17, the gate below
#       if (variant == 2 && rng.RandomInt(100) == 0)   0x2D1A30 / 0x2D1A35
#           Morph(type, 3, subtype, -1)                0x2D1A46
#       subtype = rng.RandomInt(3)                     0x2D1A57
#   }
#
# So the purple draw happens only for a blue fire, and the size draw follows it on the same RNG -- which is why a
# blue fire's size is the SECOND draw while every other colour's is the first. The corpus agrees exactly: 1627/1627
# plain, 190/190 red, 200/200 blue, and the 3 purple fires are precisely the points whose first draw hits 1 in 100.
# A prediction made before the run (1RHN ZAGL, Cathedral room 36 cell 16) came out purple as promised.
#
# The gate is the one part not pinned down: it reads the room through Game+0x18300 and compares Game+0x264F8 with
# room+0x11F0 (in the REPENTOGON build the same test is a call, 0x409590), which reads as "this entity is being
# created in the same frame as the room". For the entities a layout places that always holds, and on 2045 dumped
# fireplaces it never once held the morph or the size back, so the rule is applied to every fireplace of a layout.
FIRE_PLACE, BLUE_FIRE, PURPLE_FIRE = 33, 2, 3
_FIRE_SHIFT, _PURPLE_FIRE_ODDS, _FIRE_SIZES = 35, 100, 3

# The game can swap an enemy for the floor's own kind as it spawns, on one RNG(spawn roll, 7) -- the RNG the red
# fireplace rolls on too. Read out of the exe 2026-10-01: the function at RVA 0x3EC100 is three layers deep and every
# roll it reaches comes off that one RNG, so a rule that misses still costs its draw.
#
#   1. a dispatch on the entity type (0x3ECBE2: ``type - 10`` indexes VA 0x7ED0A4, which indexes VA 0x7ED05C). Each
#      case is a floor test, a RandomInt and a write -- and a case that misses can **fall into another rule** rather
#      than stop, which is how a Pale Fatty that is not made a Stoney can still be made a Flaming Fatty.
#   2. for a handful of types, 1 in 100 for variant 2 (0x3ECFB0 through VA 0x7ED1F0 / 0x7ED1E8).
#   3. while the variant is still 0, a chain of rolls for variant 1, which types take by a table of their own
#      (0x3ECF79 through VA 0x7ED19C / 0x7ED184, then the chain at 0x3ECFDE).
#
# The Hopper line of layer 1 had been fitted first, to two rooms the user photographed paused (16 of 16 points), and
# the code says exactly that -- which is what made the rest worth trusting.
#
# ``stages``: the floor's own .stb numbers (3 Burning Basement, 6 Flooded Caves, 9 Dank Depths, 12 Scarred Womb,
# 4/5/6 the whole Caves chapter, 27/28 Downpour and Dross); None means any floor. ``modulus`` None: no roll at all.
_MORPH_SHIFT = 7
_MUSHROOM_ACHIEVEMENT = 348  # gates Host -> Mushroom and Pale Fatty -> Stoney
_FIRST_CHAPTER_STAGES = frozenset({1, 2, 3, 27, 28})  # level stage 1 or 2, which one layer-3 rule asks about
_UTERO_STAGE = 11


@dataclass(frozen=True)
class _Morph:
    stages: frozenset[int] | None
    modulus: int | None
    below: int
    becomes: int | None  # the new entity type; None keeps the type and only changes the variant
    variant: int
    only_variant: int | None = None
    achievement: int | None = None


# Layer 1, in the order the exe chains the rules of one type.
_MORPHS: dict[int, tuple[_Morph, ...]] = {
    10: (_Morph(frozenset({3}), 5, 3, None, 2),),                   # Gaper -> Flaming Gaper
    12: (_Morph(None, 60, 1, 812, 0),),                             # Horf -> Sub Horf
    22: (_Morph(frozenset({6}), 2, 1, None, 1),),                   # Hive -> Drowned Hive
    23: (_Morph(frozenset({6}), 2, 1, None, 1),),                   # Charger -> Drowned Charger
    24: (_Morph(frozenset({9}), 2, 1, None, 2),),                   # Globin -> Dank Globin
    25: (_Morph(frozenset({6}), 2, 1, None, 2),),                   # Boom Fly -> Drowned Boom Fly
    27: (_Morph(frozenset({4, 5, 6}), 5, 1, 300, 0, achievement=_MUSHROOM_ACHIEVEMENT),)
    ,                                                               # Host -> Mushroom
    29: (_Morph(frozenset({3}), 5, 3, 54, 0, only_variant=0),),     # Hopper -> Flaming Hopper
    35: (_Morph(None, 15, 1, None, 2),),                            # Mr Maw -> Mr Red Maw
    39: (_Morph(frozenset({12}), 2, 1, None, 3, only_variant=2),),  # Chubber -> Scarred Double Vis
    40: (_Morph(frozenset({12}), 2, 1, None, 1),),                  # Guts -> Scarred Guts
    41: (_Morph(None, 60, 1, None, 2, only_variant=0),),            # Knight -> its second variant
    58: (_Morph(frozenset({12}), 2, 1, None, 1),),                  # Parabite -> Scarred Parabite
    85: (_Morph(frozenset({27, 28}), None, 0, 814, 0),),            # Spider -> Strider, every one of them
    208: (_Morph(None, 10, 1, 302, 0, only_variant=1, achievement=_MUSHROOM_ACHIEVEMENT),  # Pale Fatty -> Stoney
          _Morph(frozenset({3}), 5, 3, None, 2)),                   # ... or, missing that, a Flaming Fatty
    212: (_Morph(frozenset({9}), 2, 1, None, 1),),                  # Death's Head -> Dank Death's Head
    220: (_Morph(frozenset({9}), 2, 1, None, 1),),                  # Squirt -> Dank Squirt
    226: (_Morph(frozenset({3}), 5, 2, None, 2),),                  # Skinny -> Crispy
}
# Layer 2: these types are 1 in 100 for their variant 2 wherever they spawn.
_HUNDREDTH_VARIANT_2 = frozenset({15, 16, 26, 30, 39, 55, 88})
# Layer 3: a type takes one of these chains of rolls, and the first roll that comes up 0 makes it variant 1.
_CHAINS = {**{kind: (21, 25, 100) for kind in (14, 16, 24, 26, 27)},
           **{kind: (21, 100) for kind in (29, 30, 38, 42, 57, 61, 88)},
           **{kind: (25, 100) for kind in (41, 55, 60)}}
# A Nerve Ending is the one case that asks where it stands (0x7ECE0D): RandomInt(5) == 0 on the same RNG, the
# Mushroom achievement, and no open door within Manhattan distance 3 -- then it is the long variant. PGE9 THC8
# Womb I room 109 pins it: of its three, only cell 23 rolled 0, and the one door near it (the top one) is walled up
# in that floor, so it alone grew.
NERVE_ENDING = 231
_NERVE_ROLL, _NERVE_DOOR_RANGE = 5, 3
# Left out on purpose: Stoney -> Cross Stoney (302.10, exe 0x7ECF19), which needs Game+0x2663c == 7 or the
# challenge at Game+0x26584 to be 32 before its 1-in-5 roll -- run states we do not support. All 7 Stoneys in the
# dump corpus are plain ones.


def nerve_ending_variant(roll: int, grid_x: int, grid_y: int, doors, unlocked) -> int:
    """1 for the long Nerve Ending, 0 for the plain one (exe 0x7ECE0D)."""

    if not unlocked(_MUSHROOM_ACHIEVEMENT) or IsaacRng(roll, _MORPH_SHIFT).next() % _NERVE_ROLL != 0:
        return 0
    return 0 if any(abs(x - grid_x) + abs(y - grid_y) <= _NERVE_DOOR_RANGE for x, y in doors) else 1


def _morphs_here(morph: "_Morph", room_stage: int, variant: int, unlocked) -> bool:
    """Whether this floor and this entity can take the swap at all (the flag tests before the roll)."""

    if morph.stages is not None and room_stage not in morph.stages:
        return False
    if morph.only_variant is not None and variant != morph.only_variant:
        return False
    return morph.achievement is None or unlocked(morph.achievement)


def _chain_for(entity_type: int, room_stage: int) -> tuple[int, ...]:
    """The layer-3 rolls this type takes on this floor: a Boom Fly only from the Caves down, a Chubber only in the
    Utero (exe 0x3ECF87..0x3ECFAC)."""

    if entity_type == 25:
        return (21, 25, 100) if room_stage not in _FIRST_CHAPTER_STAGES else ()
    if entity_type == 39:
        return (21, 100) if room_stage == _UTERO_STAGE else ()
    return _CHAINS.get(entity_type, ())


def morphed(entity_type: int, variant: int, room_stage: int, roll: int, unlocked) -> tuple[int, int]:
    """What the game spawns in this one's place (exe 0x3EC100). All three layers share one RNG, so a rule that
    misses still spends its draw and the next layer carries on from there."""

    rng = IsaacRng(roll, _MORPH_SHIFT)
    for morph in _MORPHS.get(entity_type, ()):
        if not _morphs_here(morph, room_stage, variant, unlocked):
            continue
        if morph.modulus is None or rng.next() % morph.modulus < morph.below:
            return (morph.becomes if morph.becomes is not None else entity_type), morph.variant
    chain = _chain_for(entity_type, room_stage) if variant == 0 else ()
    if entity_type in _HUNDREDTH_VARIANT_2 and rng.next() % 100 == 0:
        variant = 2
    for modulus in chain:
        if rng.next() % modulus == 0:
            return entity_type, 1
    return entity_type, variant


def _EVERYTHING(_achievement: int) -> bool:
    return True


# A Beggar is a Rotten Beggar 1 time in 15 once those are unlocked (exe 0x3ECA94): RNG(spawn roll, 68).next() % 15.
_BEGGAR, _ROTTEN_BEGGAR, _ROTTEN_BEGGAR_ACHIEVEMENT = (6, 4), (6, 18), 614
_ROTTEN_SHIFT, _ROTTEN_ODDS = 68, 15
# A Shell Game is a Hell Game 1 time in 4 once those are unlocked and a devil deal was taken this run (Game+0x26568,
# exe 0x3ECA3D), from the same RNG as the beggar.
_SHELL_GAME, _HELL_GAME, _HELL_GAME_ACHIEVEMENT, _HELL_ODDS = (6, 6), (6, 15), 608, 4


# A plain chest (5.50.0) turns into another kind at spawn (exe 0x2DF091), drawing RandomInt from the pickup's RNG in
# this order. Achievements: 604 lets the Grab Bag (5.69) be a Black Sack (subtype 2), 609 Wooden Chest, 611 Haunted
# Chest (not in shops, Error, secret or boss rooms), 601 the Mega Chest a Locked Chest can become.
PICKUP, _CHEST, _CHEST_SHIFT = 5, 50, 35
_MIMIC, _RED_CHEST, _BOMB_CHEST, _SPIKED_CHEST, _GRAB_BAG = 54, 360, 51, 52, 69
_WOODEN_CHEST, _HAUNTED_CHEST, _ETERNAL_CHEST = 56, 58, 53
_LOCKED_CHEST, _MEGA_CHEST, _OLD_CHEST = 60, 57, 55
_MEGA_CHEST_ACHIEVEMENT, _MEGA_ODDS = 601, 120  # a Locked Chest is 1 in 120 a Mega Chest (exe 0x2DF530)
_THE_LEFT_HAND, _GILDED_KEY, _FLAT_FILE = 61, 159, 151  # trinkets that rewrite a chest (0x2DF278, 0x2DF2A4, 0x2DF2F6)
_NO_HAUNTED_ROOMS = (2, 3, 5, 7)
# Every chest a room file can ask for goes through the same code, but each variant ENTERS it at its own place --
# the jump tables at VA 0x6DFE90 (``variant - 10``, exe 0x2DE7AF) and 0x6DFFC4 (``variant - 340``, 0x2DF524):
#   5.50  -> 0x2DF091  the whole roll chain, then the eternal roll, then the trinkets
#   5.60  -> 0x2DF253  the eternal roll, then the trinkets: a Locked Chest from the room file can become eternal
#   5.51 / 52 / 53 / 54 / 56 / 58 -> 0x2DF273  the trinkets only, no roll at all
#   5.360 -> 0x2DF295  the Gilded Key only; it is red already, so The Left Hand has nothing to do
#   5.57  -> 0x2DF295 as well, and the Gilded Key leaves a Mega Chest alone, so nothing rewrites one
#   5.55  -> 0x2DF5C7  an Old Chest is never touched
# Measured 2026-10-16 on three pilot runs with the trinkets in hand: 11 chests with The Left Hand all red, 8 with the
# Gilded Key all locked, 25 with both red -- whatever the room file asked for -- while the Grab Bags of those runs
# stayed Grab Bags, because that branch jumps past the trinkets to the end (0x2DF124).
_CHEST_VARIANTS = frozenset({_CHEST, _BOMB_CHEST, _SPIKED_CHEST, _ETERNAL_CHEST, _MIMIC, _OLD_CHEST, _WOODEN_CHEST,
                             _MEGA_CHEST, _HAUNTED_CHEST, _LOCKED_CHEST, _RED_CHEST})
_ETERNAL_ROLLED = frozenset({_CHEST, _LOCKED_CHEST})
_LEFT_HAND_TAKES = _CHEST_VARIANTS - {_OLD_CHEST, _MEGA_CHEST, _RED_CHEST}
_GILDED_KEY_TAKES = _CHEST_VARIANTS - {_OLD_CHEST, _MEGA_CHEST}


RANDOM_PICKUP = 0
# A random pickup (5.0.x) turns into one of these (exe 0x2DDCD0, called from EntityPickup::Init with its InitSeed):
# (variant, weight), in the game's order; the subtype of 5.0.x leaves some out (see random_pickup_variant).
_RANDOM_PICKUPS = ((20, 20), (10, 15), (30, 15), (40, 15), (50, 5), (60, 5), (70, 4), (300, 4), (90, 2), (350, 1), (100, 1))
COLLECTIBLE = 100


def random_pickup_variant(roll: int, subtype: int = 0) -> int:
    """The pickup a 5.0.``subtype`` spawn becomes: the third draw of RNG(spawn roll, 35) (InitSeed, then the draw a
    pedestal item rolls with) picks from the weighted table. Subtype 3 has no coins, 1/3/4 no chests, 4 no trinket,
    only 0 can give an item. 150 of 155 dumped random pickups (the rest: one room with another spawn seed)."""

    rows = [(variant, weight) for variant, weight in _RANDOM_PICKUPS
            if not (subtype == 3 and variant == 20) and not (subtype in (1, 3, 4) and variant in (50, 60))
            and not (subtype == 4 and variant == 350) and not (subtype != 0 and variant == COLLECTIBLE)]
    rng = IsaacRng(roll, _CHEST_SHIFT)
    rng.next()
    rng.next()
    pick = rng.next() % sum(weight for _, weight in rows)
    for variant, weight in rows:
        if pick < weight:
            return variant
        pick -= weight
    return rows[-1][0]


def chest_kind(roll: int, room_type: int, unlocked, *, from_random_pickup: bool = False,
               trinkets=None, variant: int = _CHEST, subtype: int = 0) -> tuple[int, int]:
    """(variant, subtype) a chest spawns as (``from_random_pickup``: a 5.0.0 that became a chest).

    ``variant`` / ``subtype``: what the room file asked for. Only a plain 5.50.0 rolls its kind; every other chest
    enters the same code further down (the table above) and keeps its variant unless a trinket rewrites it. A chest
    the room file gives a subtype keeps everything -- that is the chain's first test, exe 0x2DF094 -- and the Flat
    File is the one trinket that still reaches it.

    **The Flat File reaches an ordinary chest too (2026-10-23, run ``HTLQ 2TYV``).** The 2026-10-17 reading had its
    block gated on a non-zero subtype, which would have made the trinket unreachable (all 124 Spiked Chests in the
    room files carry subtype 0). The block at 0x2DF2EB is really the branch taken when **nobody holds The Left
    Hand**, so a plain Spiked Chest becomes a Mimic as well: three for three in that run (Flooded Caves I 56, a
    Curse Room on Necropolis III and Utero II 140, each `5.52.0` in its room file, each a Mimic in the game).

    ``trinkets``: trinket id -> multiplier, as ``pickup_subtype`` takes it.
    """

    # The pickup's RNG is RNG(InitSeed, 35), and its InitSeed is the first draw of RNG(spawn roll, 35): the same
    # sequence one draw on (50 of 50 dumped 5.50.0 chests: 43 plain, 7 red). A chest made from a random pickup
    # starts one draw later (3 of 3 dumped).
    trinkets = trinkets or {}
    if subtype:
        if variant == _SPIKED_CHEST and _FLAT_FILE in trinkets:  # exe 0x2DF2EB; no dumped run has met one yet
            return _MIMIC, subtype
        return variant, subtype
    rng = IsaacRng(roll, _CHEST_SHIFT)
    rng.next()
    if from_random_pickup:
        rng.next()
    chance = lambda n: rng.next() % n == 0  # noqa: E731  RandomInt(n) == 0
    if variant == _CHEST:
        if chance(40):
            variant = _MIMIC
        elif chance(20):
            variant = _RED_CHEST
        elif chance(50):
            variant = _BOMB_CHEST
        elif chance(80):
            variant = _SPIKED_CHEST
        elif chance(100):
            # A Grab Bag is no longer a chest: its branch jumps past the trinkets to the end of the function.
            return _GRAB_BAG, 2 if chance(100) and unlocked(604) else 1
        elif chance(80) and unlocked(609):
            variant = _WOODEN_CHEST
        elif chance(40) and room_type not in _NO_HAUNTED_ROOMS and unlocked(611):
            variant = _HAUNTED_CHEST
        else:
            variant = _CHEST
    if variant in _ETERNAL_ROLLED and chance(1600):
        variant = _ETERNAL_CHEST
    # The Left Hand makes a chest a Red Chest (exe 0x2DF278), the Gilded Key a Locked one (0x2DF2A4) -- but the game
    # asks for The Left Hand again inside the key's block (0x2DF2CF) and gives way to it. Neither draws anything, so
    # a run with them keeps the same rolls and only the answer changes. The Left Hand's VETO is wider than its own
    # rewrite: a Red Chest from the room file enters the code inside the key's block, past the hand's own one, so
    # the hand cannot make it any redder -- but it still keeps the key off it (HWBP NKM2 Basement II, a Curse Room's
    # Red Chest, stayed red with both trinkets in hand).
    # The Flat File (0x2DF2EB) sits on the branch the hand's check jumps to when nobody holds the hand (0x2DF28D
    # `je`), not behind the subtype test: a Spiked Chest becomes a Mimic whatever its subtype, and then control
    # walks on into the Gilded Key's block, so a key can still lock the Mimic.
    if _THE_LEFT_HAND in trinkets:
        if variant in _LEFT_HAND_TAKES:
            variant = _RED_CHEST
    else:
        if variant == _SPIKED_CHEST and _FLAT_FILE in trinkets:
            variant = _MIMIC
        if _GILDED_KEY in trinkets and variant in _GILDED_KEY_TAKES:
            variant = _LOCKED_CHEST
    if variant == _LOCKED_CHEST and chance(_MEGA_ODDS) and unlocked(_MEGA_CHEST_ACHIEVEMENT):
        variant = _MEGA_CHEST
    # Every chest ends up with a subtype of its own (exe 0x2DF587): a Mega Chest two draws of RandomInt(4) plus one
    # (the one dumped 5.57, X0JQ PRA4 Corpse II, is subtype 6, and its own InitSeed gives 3 + 2 + 1), an Eternal
    # Chest 2, every other chest 1 -- which is what all 548 chests of the 6000 dumped rooms carry.
    if variant == _MEGA_CHEST:
        return variant, rng.next() % 4 + rng.next() % 4 + 1
    return variant, 2 if variant == _ETERNAL_CHEST else 1


# A heart, coin, key or bomb the room file leaves at subtype 0 rolls one as it spawns, from the same RNG(InitSeed, 35)
# the chest uses: a switch on the variant (exe 0x2DE79A, `sub eax, 0xa`) sends it to its own chain -- heart 0x2DE7B6,
# coin 0x2DECAC, key 0x2DEDE9, bomb 0x2DEFE9, chest 0x2DF091. Each chain is a run of `1 in N` RandomInt rolls where a
# later hit overrides an earlier one, so the order below is the order in the executable; a roll that is jumped over
# does not draw. The ids the rolls can reach are gated by the same achievements as _LOCKED_SUBTYPES.
HEART, COIN, KEY, BOMB = 10, 20, 30, 40
ROLLED_SUBTYPES = frozenset({HEART, COIN, KEY, BOMB})
# Hearts: 1 full, 2 half, 3 soul, 4 eternal, 5 double, 6 black, 7 golden, 8 half soul, 9 scared, 10 blended, 11 bone,
# 12 rotten. Coins: 1 penny, 2 nickel, 3 dime, 4 double pack, 5 lucky penny, 6 sticky nickel, 7 golden. Keys: 1 normal,
# 2 golden, 3 double pack, 4 charged. Bombs: 1 normal, 2 double pack, 3 troll, 4 golden, 5 super troll, 6 golden troll.
_BIBLE_TRACT, _BLACK_LIPSTICK, _DAEMONS_TAIL, _MOMS_PEARL, _MOMS_LOCKET = 18, 17, 22, 38, 87
_MITRE, _KEY_PIECE_1, _KEY_PIECE_2, _HUMBLING_BUNDLE, _BOGO_BOMBS = 173, 238, 239, 203, 250
_EVE, _BONE_CHARACTERS = 5, frozenset({16, 17})  # The Forgotten and The Soul carry bone hearts
_SUPER_SECRET_ROOM = 8
# In a Super Secret Room the heart is forced by the room's own variant (exe 0x2DEB7D: a switch whose jump tables sit at
# VA 0x6DFF94 for a normal run and 0x6DFF60 for Greed), whatever the roll or the room file said. The table repeats what
# those layouts place anyway -- except variant 0, whose eight hearts the file leaves at subtype 0 and the game makes
# full: 104 of 104 dumped hearts in 13 runs. A variant the table does not name keeps the rolled heart (variant 15, with
# its 18 open hearts, and 10 are the ones that really roll).
_SUPER_SECRET_HEART = {0: 1, 1: 4, 6: 6, 12: 3, 13: 6, 16: 4, 23: 12}
_SUPER_SECRET_HEART_GREED = {0: 1, 4: 3, 5: 6, 24: 4, 25: 2}
_ROTTEN_HEART, _ROTTEN_HEART_ACHIEVEMENT = 12, 411
# Humbling Bundle (203) turns a single pickup into its double pack, Bogo Bombs (250) does it for bombs alone
# (exe 0x2DF670): (variant, subtype) -> the doubled subtype.
_DOUBLED = {(HEART, 1): 5, (HEART, 9): 5, (COIN, 1): 4, (KEY, 1): 3, (BOMB, 1): 2}
# The Humbling Bundle doubles a pickup only half the time, and the coin toss is a BIT OF THE SPAWN SEED, not a
# draw: exe 0x2DF68D tests bit 15 of the seed the morph was called with (``roll``) and jumps past the doubling
# when it is set. Bogo Bombs is not gated by it (0x2DF699 reaches the doubling on its own). Found 2026-10-29
# because we doubled all 35 pickups of JZGK XKKS from Basement II on while the game doubled 17 -- and split
# pickups of the same room, which no per-run state could do.
_HALF_THE_TIME = 0x8000


def _heart_subtype(chance, hard: bool, unlocked, collectibles, trinkets, characters) -> int:
    subtype = 2 if chance(2) else 1
    if chance(50 if hard else 20):  # a double heart is half as likely on Hard (exe 0x2DE7D9)
        subtype = 5
    if chance(50) and unlocked(411):
        subtype = 12
    if chance(100) and unlocked(328):
        subtype = 9
    if chance(100):
        subtype = 10
    if (chance(50)
            or (trinkets.get(_BIBLE_TRACT) and chance(30 // trinkets[_BIBLE_TRACT]))
            or (_KEY_PIECE_1 in collectibles and chance(40))
            or (_KEY_PIECE_2 in collectibles and chance(40))):
        subtype = 4
    # A soul-ish heart is decided once and then refined: without this hit no black, bone or half soul heart can appear.
    if (chance(10)
            or (_MITRE in collectibles and chance(3))
            or (trinkets.get(_MOMS_PEARL) and chance(10 // trinkets[_MOMS_PEARL]))
            or (_EVE in characters and chance(16))):
        subtype = 3
        if chance(4) and unlocked(33):
            subtype = 8
        if chance(20) and unlocked(391):
            subtype = 11
        if chance(20) or (trinkets.get(_BLACK_LIPSTICK) and chance(10 // trinkets[_BLACK_LIPSTICK])):
            subtype = 6
        if chance(5) and characters & _BONE_CHARACTERS:
            subtype = 11
    if chance(160) and unlocked(224):
        subtype = 7
    return subtype


def _coin_subtype(chance, unlocked) -> int:
    if chance(20):
        subtype = 2
    elif chance(100) and unlocked(240):
        subtype = 6
    else:
        subtype = 1
    if chance(100):
        subtype = 3
    elif subtype == 1 and chance(100) and unlocked(242):
        subtype = 5
    if chance(200) and unlocked(613):
        subtype = 7
    return subtype


def _bomb_subtype(chance, unlocked) -> int:
    subtype = 2 if chance(7) else 1
    if chance(100) and unlocked(226):
        subtype = 4
    if chance(50):
        subtype = 6 if subtype == 4 else 5
    if chance(10):
        subtype = 6 if subtype == 4 else 3
    return subtype


def _key_subtype(rng: IsaacRng, unlocked) -> int:
    """The one chain that is a weighted pick, not a run of rolls (exe 0x2DEDE9): normal 49, golden 1, and either a
    charged key 1 or one more normal. ``WeightedOutcomePicker::PickOutcome`` (0x9CBF0) reseeds its own RNG with the
    pickup's next draw and the shift triple (5, 9, 7) -- which is index 35, the pickup's own."""

    rows = [[1, 49], [2, 1]]
    extra = 4 if unlocked(333) else 1
    for row in rows:
        if row[0] == extra:
            row[1] += 1
            break
    else:
        rows.append([extra, 1])
    pick = IsaacRng(rng.next(), _CHEST_SHIFT).next() % sum(weight for _, weight in rows)
    for value, weight in rows:
        if pick < weight:
            return value
        pick -= weight
    return rows[-1][0]


def pickup_subtype(variant: int, subtype: int, roll: int, *, hard: bool, room_type: int, room_variant: int = -1,
                   greed: bool = False, unlocked=None, collectibles=frozenset(), trinkets=None,
                   characters=frozenset(), from_random_pickup: bool = False) -> int:
    """The subtype a 5.``variant``.``subtype`` pickup really spawns with.

    ``trinkets``: trinket id -> multiplier (1 plain, 2 golden or Mom's Box, 3 both), ``characters``: the player types
    in the run. Not modelled: the two challenges that rewrite pickups (Have a Heart, Pica Run) and the nickel a placed
    one turns into when Game+0x2663C is 7 (exe 0x2DEDC3)."""

    trinkets = trinkets or {}
    unlocked = unlocked or _EVERYTHING
    rng = IsaacRng(roll, _CHEST_SHIFT)
    init_seed = rng.next()  # the pickup's InitSeed, whatever the point rolls afterwards
    if from_random_pickup:
        rng.next()
    chance = lambda n: rng.next() % n == 0  # noqa: E731  RandomInt(n) == 0
    if subtype == 0:
        if variant in POCKET_VARIANTS:
            # A card and a pill take one draw of the pickup's RNG and ask the item pool with it (pocket.py).
            if variant == PILL:
                return pill_colour(rng.next(), unlocked)
            return card_kind(rng.next(), unlocked, greed=greed, characters=characters)
        if variant == HEART:
            subtype = _heart_subtype(chance, hard, unlocked, collectibles, trinkets, characters)
        elif variant == COIN:
            subtype = _coin_subtype(chance, unlocked)
        elif variant == KEY:
            subtype = _key_subtype(rng, unlocked)
        elif variant == BOMB:
            subtype = _bomb_subtype(chance, unlocked)
    forced = ((_SUPER_SECRET_HEART_GREED if greed else _SUPER_SECRET_HEART).get(room_variant)
              if variant == HEART and room_type == _SUPER_SECRET_ROOM else None)
    if forced == _ROTTEN_HEART and not unlocked(_ROTTEN_HEART_ACHIEVEMENT):
        forced = None
    if forced is not None:
        subtype = forced  # the forced heart skips the two trinkets below and goes straight to the doubling
    elif variant == HEART:
        if trinkets.get(_DAEMONS_TAIL) and room_type != _SUPER_SECRET_ROOM:
            subtype = 6  # every heart drop is a black heart, except in a Super Secret Room (exe 0x2DEB55)
        if subtype == 2 and trinkets.get(_MOMS_LOCKET):
            subtype = 1  # half hearts become full ones (exe 0x2DEC40)
    if ((_HUMBLING_BUNDLE in collectibles and not init_seed & _HALF_THE_TIME)
            or (variant == BOMB and _BOGO_BOMBS in collectibles)):
        subtype = _DOUBLED.get((variant, subtype), subtype)
    return subtype


def unlocked_entity(entity_type: int, variant: int, subtype: int, unlocked, roll: int | None = None,
                    devil_deals: int = 0) -> tuple[int, int, int]:
    """The entity that really spawns; ``unlocked(achievement)`` answers from the player's save, ``roll`` is the spawn
    point's draw (the Rotten Beggar and Hell Game chances), ``devil_deals`` the run's deals so far (run save)."""

    if (entity_type, variant) == _BEGGAR and roll and unlocked(_ROTTEN_BEGGAR_ACHIEVEMENT) \
            and IsaacRng(roll, _ROTTEN_SHIFT).next() % _ROTTEN_ODDS == 0:
        return (*_ROTTEN_BEGGAR, subtype)
    if (entity_type, variant) == _SHELL_GAME and roll and devil_deals > 0 and unlocked(_HELL_GAME_ACHIEVEMENT) \
            and IsaacRng(roll, _ROTTEN_SHIFT).next() % _HELL_ODDS == 0:
        return (*_HELL_GAME, subtype)
    locked = _LOCKED_ENTITIES.get((entity_type, variant))
    if locked is not None and not unlocked(locked[0]):
        new_type, new_variant, new_subtype = locked[1]
        return new_type, new_variant, subtype if new_subtype is None else new_subtype
    locked = _LOCKED_SUBTYPES.get((entity_type, variant, subtype))
    if locked is not None and not unlocked(locked[0]):
        return entity_type, variant, locked[1]
    return entity_type, variant, subtype
# A resolved rock's subtype carries its sprite: 0..2 single rock frame, 100 + n merged piece n.
BIG_ROCK_BASE = 100


def possible_contents(layout: RoomLayout | None, greed: bool = False) -> list[dict]:
    if layout is None:
        return []
    points = []
    for point in layout.spawns:
        options = [
            {
                "entity_type": entity_type,
                "variant": variant,
                "subtype": option.subtype,
                "id": f"{entity_type}.{variant}.{option.subtype}",
                "weight": option.weight,
                "label": entity_label(entity_type, variant),
                "notable": is_notable(entity_type, variant),
            }
            for option in point.options
            if (option.entity_type, option.variant) not in _COOP_ONLY
            for entity_type, variant in (greed_morph(option.entity_type, option.variant) if greed
                                         else (option.entity_type, option.variant),)
        ]
        if options:
            points.append({"grid_x": point.grid_x, "grid_y": point.grid_y, "guaranteed": len(options) == 1, "options": options})
    return points


def room_contents(layout: RoomLayout | None, placement_seed: int | None, difficulty: str = "HARD",
                  unlocked=None, collectibles: frozenset[int] = frozenset(), luck: float = 0.0,
                  devil_deals: int = 0, room_stage: int = 0, room=None,
                  trinkets: dict[int, int] | None = None, characters: frozenset[int] = frozenset()) -> list[dict]:
    """Possible contents, each spawn point tagged with ``resolved`` when the placement seed is known.

    ``unlocked(achievement)``: the player's save; entities it has not unlocked resolve to what the game puts instead.
    None: everything unlocked. ``collectibles``/``luck``: the player's items (Dirty Mind turns rocks into poop).
    ``devil_deals``: deals taken this run (a Shell Game can become a Hell Game). ``room_stage``: the floor's .stb
    number, which only decides how big a Fool's Gold vein is (bigger in the Mines and the Ashpit). ``room``: the
    placed room, whose doors a Nerve Ending measures itself against; without it the room file's own doors are used,
    which can hold doors this floor walled up.

    A "random rune" (5.301) stays 5.301 here: the game spawns it as a card (5.300) with a rune subtype
    (exe 0x3EC1DE), but it is shown with its own rune picture."""

    greed = difficulty.startswith("GREED")
    # Greed plays by Normal rates and Greedier by Hard ones: the game's Difficulty enum is 0 Normal, 1 Hard,
    # 2 Greed, 3 Greedier, and "is this hard" is the low bit of it. Taking every non-Normal run for hard made the
    # tinted rock of a GREED room come out plain (01N2 JFLP Basement I room 84 cell 20, the last grid difference).
    hard = difficulty in ("HARD", "GREEDIER")
    points = possible_contents(layout, greed=greed)
    if layout is None or placement_seed is None:
        return points
    seeds = room_seeds(placement_seed)
    tinted_cell = tinted_rock_cell(seeds.spawn, layout.shape, layout.grid_width, hard=hard)
    gold_unlocked = (unlocked or _EVERYTHING)(FOOLS_GOLD)
    gold_cells = (gold_rock_cells(seeds.decoration, layout.grid_width, layout.grid_height, room_stage=room_stage)
                  if gold_unlocked else frozenset())
    doors = (open_door_cells(room.column, room.line, room.shape, room.doors, layout) if room is not None
             else frozenset((door.grid_x, door.grid_y) for door in layout.doors if door.exists))
    resolved: dict[tuple[int, int], dict[str, int]] = {}
    rock_rolls: dict[int, int] = {}
    for outcome in roll_spawns(seeds.spawn, layout.spawns):
        point = layout.spawns[outcome.point_index]
        cell = point.grid_y * layout.grid_width + point.grid_x
        entity_type, variant, subtype = outcome.entity_type, outcome.variant, outcome.subtype
        if entity_type in _EDITOR_MARKERS:
            continue
        if (DIRTY_MIND in collectibles and entity_type in _DIRTY_MIND_ROCKS and layout.room_type != _CRAWLSPACE
                and not (entity_type == ROCK and cell == tinted_cell) and outcome.roll
                and dirty_mind_poop(outcome.roll, luck)):
            entity_type, variant, subtype = POOP, 0, 0
        if entity_type == ROCK and subtype == 0:
            entity_type = converted_rock(outcome.roll, cell, tinted_cell, in_gold_vein=cell in gold_cells)
        if entity_type in POOP_KINDS and outcome.roll:  # plain rolls Corn / Charming, Corn rolls golden / rainbow
            entity_type = poop_kind(entity_type, outcome.roll, unlocked or _EVERYTHING, trinkets)
        elif entity_type == LAYOUT_GOLD_ROCK:  # a Mines/Ashpit layout asking for a Fool's Gold rock itself
            entity_type = GOLD_ROCK if gold_unlocked else ROCK
        if entity_type == TNT and outcome.roll and IsaacRng(outcome.roll, _MOVABLE_TNT_SHIFT).next() % 10 == 0:
            entity_type, variant, subtype = MOVABLE_TNT, 0, 0
        if outcome.roll and (entity_type in _MORPHS or entity_type in _HUNDREDTH_VARIANT_2 or entity_type in _CHAINS
                             or entity_type in (25, 39)):
            entity_type, variant = morphed(entity_type, variant, room_stage, outcome.roll, unlocked or _EVERYTHING)
        elif entity_type == NERVE_ENDING and outcome.roll:
            variant = nerve_ending_variant(outcome.roll, point.grid_x, point.grid_y, doors, unlocked or _EVERYTHING)
        entity_type, variant, subtype = unlocked_entity(entity_type, variant, subtype, unlocked or _EVERYTHING, outcome.roll,
                                                        devil_deals)
        if greed:
            entity_type, variant = greed_morph(entity_type, variant)
        from_random = False
        if entity_type == PICKUP and variant == RANDOM_PICKUP and outcome.roll:
            variant, subtype, from_random = random_pickup_variant(outcome.roll, subtype), 0, True
        if entity_type == PICKUP and variant in (CARD, PILL):  # the Starter Deck and the Little Baggy swap the two
            variant, subtype = swapped_pocket(variant, subtype, collectibles)
        if entity_type == PICKUP and variant == RANDOM_RUNE and subtype == 0 and outcome.roll:
            # A random rune keeps its own picture here, but the game spawns it as a card with a rune subtype, and
            # it draws for that from the spawn point's RNG rather than the pickup's (exe 0x3EC1EE).
            subtype = random_rune(IsaacRng(outcome.roll, _MORPH_SHIFT).next(), unlocked or _EVERYTHING)
        if entity_type == PICKUP and variant in _CHEST_VARIANTS and outcome.roll:
            variant, subtype = chest_kind(outcome.roll, layout.room_type, unlocked or _EVERYTHING,
                                          from_random_pickup=from_random, trinkets=trinkets,
                                          variant=variant, subtype=subtype)
        elif entity_type == PICKUP and (variant in ROLLED_SUBTYPES or variant == PILL
                                        or (variant == CARD and subtype == 0)) and outcome.roll:
            subtype = pickup_subtype(variant, subtype, outcome.roll, hard=hard,
                                     room_type=layout.room_type, room_variant=layout.variant,
                                     greed=greed, unlocked=unlocked or _EVERYTHING,
                                     collectibles=collectibles, trinkets=trinkets, characters=characters,
                                     from_random_pickup=from_random)
        if entity_type == FIREPLACE and outcome.roll and IsaacRng(outcome.roll, _RED_FIRE_SHIFT).next() % _RED_FIRE_ODDS == 0:
            entity_type = RED_FIREPLACE
        if entity_type in (FIREPLACE, RED_FIREPLACE, FIRE_PLACE) and outcome.init_seed:
            fire = IsaacRng(outcome.init_seed, _FIRE_SHIFT)
            if variant == BLUE_FIRE and fire.next() % _PURPLE_FIRE_ODDS == 0:
                variant = PURPLE_FIRE
            subtype = fire.next() % _FIRE_SIZES
        resolved[(point.grid_x, point.grid_y)] = {
            "entity_type": entity_type,
            "stb_variant": point.options[outcome.option_index].variant,
            "variant": variant,
            "subtype": subtype,
        }
        if entity_type == ROCK:  # only plain rocks merge into big ones
            rock_rolls[cell] = outcome.roll
    for cell, (kind, value) in rock_frames(layout.grid_width, rock_rolls, seeds.decoration).items():
        position = (cell % layout.grid_width, cell // layout.grid_width)
        resolved[position]["subtype"] = BIG_ROCK_BASE + value if kind == "big" else value
    for point in points:
        found = resolved.get((point["grid_x"], point["grid_y"]))
        if found is not None:
            point["resolved"] = found
    points += _minecarts(points)
    points += _gemini_partners(points)
    return points


def _gemini_partners(points: list[dict]) -> list[dict]:
    """The baby every Gemini is joined to: the room file places only the big half.

    Gemini (79.0), Steven (79.1) and The Blighted Ovum (79.2) each spawn their own baby on init -- variant + 10, as the
    room dumps show (79.0 -> 79.10, 79.2 -> 79.12), along with the Umbilical Cord segments that link them. The baby is
    a real enemy in the room, so it gets a point of its own on the same cell; the cord is only the tether and is left
    out. ``spawned_by`` says who made it, the way the dump's ``spawner_type`` does, so a comparison that drops the
    game's spawned entities drops ours too.
    """

    babies = []
    for point in points:
        resolved = point.get("resolved")
        if resolved is None or resolved["entity_type"] != GEMINI or resolved["variant"] not in GEMINI_HALVES:
            continue
        variant = resolved["variant"] + GEMINI_BABY_OFFSET
        option = {"entity_type": GEMINI, "variant": variant, "subtype": 0, "id": f"{GEMINI}.{variant}.0",
                  "weight": 1.0, "label": entity_label(GEMINI, variant), "notable": True}
        babies.append({"grid_x": point["grid_x"], "grid_y": point["grid_y"], "guaranteed": True, "options": [option],
                       "spawned_by": GEMINI,
                       "resolved": {"entity_type": GEMINI, "stb_variant": variant, "variant": variant, "subtype": 0}})
    return babies


def _minecarts(points: list[dict]) -> list[dict]:
    """A point of its own for the Minecart the game puts on every rail that asks for one (spawns.MINECART).

    The rails stay where they are, so the cart is an extra point on the same cell rather than a replacement.
    """

    carts = []
    for point in points:
        resolved = point.get("resolved")
        if resolved is None or not rail_carries_minecart(resolved["entity_type"], resolved["variant"]):
            continue
        option = {"entity_type": MINECART, "variant": 0, "subtype": 0, "id": f"{MINECART}.0.0", "weight": 1.0,
                  "label": entity_label(MINECART, 0), "notable": True}
        carts.append({"grid_x": point["grid_x"], "grid_y": point["grid_y"], "guaranteed": True, "options": [option],
                      "resolved": {"entity_type": MINECART, "stb_variant": 0, "variant": 0, "subtype": 0}})
    return carts
