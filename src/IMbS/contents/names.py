"""Display names for entity type/variant pairs.

Entities (type < 1000) are named after ``entities2.xml``; grid entities
(rocks, pits, poops, ...) use their own numbering. Unknown pairs get a neutral
"Unknown entity" label and count as background.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

PICKUP, SLOT, PRESSURE_PLATE = 5, 6, 4500
EFFECT = 999  # room files store effects as type 999; entities2.xml lists them as id 1000


@lru_cache(maxsize=1)
def _raw() -> dict[str, dict[str, str]]:
    return json.loads((Path(__file__).with_name("entity_names.json")).read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _tables() -> dict[str, dict[int, str]]:
    return {table: {int(key): name for key, name in entries.items()}
            for table, entries in _raw().items() if table != "entity_variants"}


@lru_cache(maxsize=1)
def _variants() -> dict[tuple[int, int], str]:
    """(type, variant) -> the game's own name for that variant (``tools/assets.py entity-names``)."""

    out = {}
    for key, name in _raw().get("entity_variants", {}).items():
        entity_type, _, variant = key.partition(".")
        out[(int(entity_type), int(variant))] = name
    return out


def entity_label(entity_type: int, variant: int) -> str:
    tables = _tables()
    if entity_type == PICKUP:
        return tables["pickups"].get(variant, f"Pickup (variant {variant})")
    if entity_type == SLOT:
        return tables["slots"].get(variant, f"Slot/Machine (variant {variant})")
    if entity_type == PRESSURE_PLATE:
        return tables["pressure_plates"].get(variant, f"Pressure Plate (variant {variant})")
    if entity_type == EFFECT:
        return tables["effects"].get(variant, f"Effect (variant {variant})")
    # A variant has its own name where the game gives it one (a Flaming Hopper is not a Hopper, a Drowned Charger is
    # not a Charger); the per-type name is the plain variant's and only catches the ones the game does not name.
    name = (_variants().get((entity_type, variant))
            or tables["entities"].get(entity_type) or tables["grid"].get(entity_type))
    return name if name is not None else f"Unknown entity {entity_type}.{variant}"


def is_notable(entity_type: int, variant: int) -> bool:
    """Pickups, machines and every named entity; unknown ids stay hidden.

    A type the game only names per variant (familiars, lasers) counts too — it was named before the table grew a
    variant of its own."""

    if entity_type in (PICKUP, SLOT):
        return True
    tables = _tables()
    return entity_type in tables["entities"] or entity_type in tables["grid"] or entity_type in _named_types()


@lru_cache(maxsize=1)
def _named_types() -> frozenset[int]:
    return frozenset(entity_type for entity_type, _variant in _variants())
