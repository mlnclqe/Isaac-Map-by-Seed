"""Which card a card pickup is and which colour a pill is (``ItemPool::GetCard`` 0x334180, ``GetPill`` 0x334900).

Both are read off one draw of the pickup's own RNG -- the same ``RNG(InitSeed, 35)`` the chest and the heart roll
on (``EntityPickup::Init``: the card at exe 0x2DF4BE, the pill at 0x2DF312) -- and neither touches the item pools,
so a card and a pill are as predictable as a chest: nothing in them depends on what the run has already seen.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Callable, Mapping

from ..core.rng import IsaacRng
from ..game_data.item_data import ENGLISH, POCKET_ITEMS, CardInfo, parse_cards, parse_item_names
from ..game_data.resources import GameResources

CARD, RANDOM_RUNE, PILL = 300, 301, 70
POCKET_VARIANTS = frozenset({CARD, RANDOM_RUNE, PILL})
_CARD_SHIFT, _PILL_SHIFT, _HOLY_SHIFT = 21, 12, 47
# The chances EntityPickup::Init passes (exe 0x2DF4CF): a special card 1 in 25, a rune 1 in 10, a suit card 1 in 10,
# and reversed tarots allowed. The buckets below are the five ``CardType`` cases of the switch at 0x3342BE.
SPECIAL_CHANCE, RUNE_CHANCE, SUIT_CHANCE = 25, 10, 10
_TAROT, _SUIT, _RUNE, _SPECIAL = 0, 1, 2, 3
# ``CardType`` 0..4 are the switch's cases; an "object" card (Dice Shard, Emergency Contact, Cracked Key) is case 4
# and lands in the special bucket with them. A **reversed tarot is case 5 and in no bucket at all**: the only way to
# one is the roll below, which turns a tarot into its twin -- three dumped cards (28NX FA74, HWBP NKM2, Q9GA FZSH)
# settle it, because with the reverses in the bucket the index lands elsewhere.
_BUCKETS = {"tarot": _TAROT, "suit": _SUIT, "rune": _RUNE, "special": _SPECIAL, "object": _SPECIAL}
RUNE_SHARD, _RUNE_SLOTS, _SHARD_ODDS = 55, 6, 5
_TAROTS = range(1, 23)  # 1..22; a tarot can turn into its reversed twin, which is its id + 55
_REVERSE_OFFSET, _REVERSE_ODDS = 55, 7
_SUICIDE_KING, _JACOB = 46, 19  # the game keeps Suicide King out of a run with Jacob (exe 0x330AC4)
HOLY_CARD, _TAINTED_LOST, _HOLY_ODDS = 51, 31, 10  # Tainted Lost turns 1 card in 10 into a Holy Card (0x3346BA)
GOLDEN_PILL, _GOLDEN_ODDS, GOLDEN_PILL_ACHIEVEMENT = 14, 140, 603
HORSE_PILL, _HORSE_ODDS, HORSE_PILL_ACHIEVEMENT = 0x800, 70, 606
_PILL_COLOURS = 13


@lru_cache(maxsize=1)
def card_table() -> Mapping[int, CardInfo]:
    """``pocketitems.xml`` cards and runes by id; empty when the game files cannot be read."""

    try:
        text = GameResources().text("pocketitems.xml")
    except Exception:
        return {}
    return parse_cards(text) if text else {}


@lru_cache(maxsize=1)
def card_names() -> Mapping[int, str]:
    """Card id -> English name from the game; empty without the game files."""

    try:
        strings = GameResources().text("stringtable.sta")
    except Exception:
        return {}
    names = parse_item_names(strings, ENGLISH, category=POCKET_ITEMS) if strings else {}
    return {card_id: names.get(card.name_key, f"#{card_id}") for card_id, card in card_table().items()}


def _available(card: CardInfo | None, unlocked: Callable[[int], bool], greed: bool,
               characters: frozenset[int]) -> bool:
    """``ItemPool::0x330AA0``: a card is on offer while its achievement is unlocked and the run allows it."""

    if card is None:
        return False
    if greed and not card.greed:
        return False
    if card.card_id == _SUICIDE_KING and _JACOB in characters:
        return False
    return card.achievement is None or unlocked(card.achievement)


def card_kind(seed: int, unlocked: Callable[[int], bool], *, cards: Mapping[int, CardInfo] | None = None,
              greed: bool = False, characters: frozenset[int] = frozenset(),
              special: int = SPECIAL_CHANCE, rune: int = RUNE_CHANCE, suit: int = SUIT_CHANCE) -> int:
    """The card a card pickup spawns as, from one draw of the pickup's RNG.

    The buckets are built fresh on every call, in id order, out of every card the save has unlocked (Rune Shard
    stays out: it is what an empty rune slot gives). Then one roll per bucket whose chance is not zero, in the
    order of the executable -- special, rune, suit -- and a tarot when none of them hits.
    """

    cards = card_table() if cards is None else cards
    if not cards:
        return 0
    buckets: dict[int, list[int]] = {_TAROT: [], _SUIT: [], _RUNE: [], _SPECIAL: []}
    for card_id in sorted(cards):
        if card_id in (0, RUNE_SHARD):
            continue
        card = cards[card_id]
        bucket = _BUCKETS.get(card.kind)
        if bucket is None or not _available(card, unlocked, greed, characters):
            continue
        buckets[bucket].append(card_id)
    runes = buckets[_RUNE]
    if runes:  # the rune bucket always offers at least six slots; an empty one means Rune Shard
        runes = runes + [0] * max(0, _RUNE_SLOTS - len(runes))
    rng = IsaacRng(seed, _CARD_SHIFT)
    card_id = 0
    for odds, pool in ((special, buckets[_SPECIAL]), (rune, runes), (suit, buckets[_SUIT])):
        if odds <= 0:  # a chance of zero is skipped without drawing, and its cards are never even collected
            continue
        if rng.next() % odds == 0 and pool:
            card_id = pool[rng.random_int(len(pool))]
            if card_id:
                break
            # An empty rune slot is a Rune Shard 1 time in 5 -- always, when the caller asked for runes only
            # (a rune chance of 1, which is how a random rune 5.301 is drawn).
            if pool is runes and (odds == 1 or rng.random_int(_SHARD_ODDS) == 0):
                return _holy_card(rng, RUNE_SHARD, characters, special)
    if not card_id:
        tarots = buckets[_TAROT]
        if not tarots:
            return 0
        card_id = tarots[rng.next() % len(tarots)]
    if card_id in _TAROTS and rng.next() % _REVERSE_ODDS == 0:
        reverse = card_id + _REVERSE_OFFSET
        if _available(cards.get(reverse), unlocked, greed, characters):
            card_id = reverse
    return _holy_card(rng, card_id, characters, special)


def random_rune(seed: int, unlocked: Callable[[int], bool], *, cards: Mapping[int, CardInfo] | None = None,
                greed: bool = False) -> int:
    """A "random rune" (5.301) is spawned as a card with a rune subtype (exe 0x3EC1EE): the same draw asked for
    runes only, off the spawn point's own ``RNG(spawn roll, 7)`` rather than the pickup's."""

    return card_kind(seed, unlocked, cards=cards, greed=greed, special=0, rune=1, suit=0)


def _holy_card(rng: IsaacRng, card_id: int, characters: frozenset[int], special: int) -> int:
    """Tainted Lost turns the card into a Holy Card 1 time in 10 -- but only on the roll that offers special cards."""

    if special > 0 and _TAINTED_LOST in characters \
            and IsaacRng(rng.state, _HOLY_SHIFT).random_int(_HOLY_ODDS) == 0:
        return HOLY_CARD
    return card_id


STARTER_DECK, LITTLE_BAGGY = 251, 252
# A Little Baggy turns a card into a pill only when the card is card-like: tarot (0), suit (1), special (3) or a
# reversed tarot (5) -- a rune (2) and an "object" (4) stay what they are (exe 0x2DE756..0x2DE773).
_BAGGY_TAKES = frozenset({"", "tarot", "suit", "special", "tarot_reverse"})


def swapped_pocket(variant: int, subtype: int, collectibles, cards: Mapping[int, CardInfo] | None = None
                   ) -> tuple[int, int]:
    """(variant, subtype) after the Starter Deck and the Little Baggy (exe 0x2DE6BF, before the subtype switch).

    The Starter Deck makes every pill a card, the Little Baggy makes a card a pill, and with **both** in the run
    neither does anything. The new pickup arrives with subtype 0, so it rolls its own card or colour afterwards.
    """

    deck, baggy = STARTER_DECK in collectibles, LITTLE_BAGGY in collectibles
    if deck == baggy:
        return variant, subtype
    if variant == PILL and deck:
        return CARD, 0
    if variant == CARD and baggy:
        cards = card_table() if cards is None else cards
        card = cards.get(subtype)
        if (card.kind if card is not None else "") in _BAGGY_TAKES:
            return PILL, 0
    return variant, subtype


def pill_colour(seed: int, unlocked: Callable[[int], bool]) -> int:
    """The colour a pill pickup spawns with: 1..13, 14 golden (1 in 140), plus 2048 for a horse pill (1 in 70)."""

    rng = IsaacRng(seed, _PILL_SHIFT)
    colour = rng.next() % _PILL_COLOURS + 1
    if rng.next() % _GOLDEN_ODDS == 0 and unlocked(GOLDEN_PILL_ACHIEVEMENT):
        colour = GOLDEN_PILL
    if rng.next() % _HORSE_ODDS == 0 and unlocked(HORSE_PILL_ACHIEVEMENT):
        colour |= HORSE_PILL
    return colour
