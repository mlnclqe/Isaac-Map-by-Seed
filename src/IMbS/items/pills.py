"""Which effect each pill colour has in a run (``ItemPool::Init`` RVA 0x334FDF..0x3355D6).

The table is built once, at the start of the run, from the item pool's own RNG — the same ``RNG(pool_seed, 3)``
that shuffles the item pools, right after its 63 loader draws (``pools._LOADER_DRAWS``):

1. the 13 ordinary colours are shuffled (Fisher-Yates), and the golden pill (14) is put last;
2. every pill effect of ``pocketitems.xml`` the save has unlocked is listed in file order and shuffled the same way;
3. the 14 colours are then served in order, each taking the first remaining effect of the class ``_CLASS_SLOTS``
   asks for — four "stat change" effects, then a major, a minor and a joke one, and so on. A slot with no class
   (0xFF), or one whose class has run out, takes a random remaining effect instead (one RNG draw).

Checked against six runs the mod dumped: CQSR P8LS, KAFC FF9T, FBM6 1ZPA and D9RL 3XHF match all 14 colours.
TJZC EP4S and 43L2 HXEN differ only where the player's PHD had already rewritten a bad pill into its good
counterpart (Health Down -> Health Up, Bad Trip -> Full Health) in the mod's reading, which is not part of the
table itself: ``pill_effects`` returns what the run rolled, before any PHD / False PHD substitution.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Callable, Sequence

from ..core.rng import IsaacRng
from ..game_data.item_data import POCKET_ITEMS, RUSSIAN, PillEffect, parse_item_names, parse_pill_effects
from ..game_data.resources import GameResources
from .pools import LOADER_DRAWS, POOL_RNG_SHIFT, pool_seed

ORDINARY_COLOURS = 13  # 1..13; 14 is the golden pill, and a horse pill adds 2048
GOLDEN_PILL = 14
NO_CLASS = 0xFF
# Which class each of the 14 colours takes, in the order the colours were shuffled into (stack at ebp-0x24).
_CLASS_SLOTS = (3, 3, 3, 3, 2, 1, 0, NO_CLASS, NO_CLASS, 3, 2, 1, NO_CLASS, NO_CLASS)


@lru_cache(maxsize=4)
def pill_table(root: str) -> tuple[PillEffect, ...]:
    text = GameResources(root).text("pocketitems.xml")
    return parse_pill_effects(text) if text else ()


@lru_cache(maxsize=4)
def pill_effect_names(root: str, column: int = RUSSIAN) -> dict[int, str]:
    strings = GameResources(root).text("stringtable.sta")
    names = parse_item_names(strings, column, category=POCKET_ITEMS) if strings else {}
    return {effect.effect_id: names.get(effect.name_key, f"#{effect.effect_id}") for effect in pill_table(root)}


def _shuffle(values: list, rng: IsaacRng) -> None:
    for index in range(len(values) - 1, 0, -1):
        other = rng.next() % (index + 1)
        values[index], values[other] = values[other], values[index]


def pill_effects(run_seed: int, effects: Sequence[PillEffect], unlocked: Callable[[int], bool] | None = None) -> dict[int, int]:
    """Pill colour (1..14) -> pill effect id for this run."""

    rng = IsaacRng(pool_seed(run_seed), POOL_RNG_SHIFT)
    for _ in range(LOADER_DRAWS):
        rng.next()
    colours = list(range(1, ORDINARY_COLOURS + 1))
    _shuffle(colours, rng)
    colours.append(GOLDEN_PILL)
    available = [effect for effect in effects
                 if not effect.achievement or unlocked is None or unlocked(effect.achievement)]
    _shuffle(available, rng)
    table: dict[int, int] = {}
    for colour, wanted in zip(colours, _CLASS_SLOTS):
        if not available:
            table[colour] = -1
            continue
        index = None
        if wanted != NO_CLASS:
            index = next((i for i, effect in enumerate(available) if effect.kind == wanted), None)
        if index is None:
            index = rng.next() % len(available)
        table[colour] = available.pop(index).effect_id
    return table
