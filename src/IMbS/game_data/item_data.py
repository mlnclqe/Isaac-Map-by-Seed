"""Item tables from the game files: ``itempools.xml`` (pools), ``items.xml`` (unlocks) and item names.

The game loads the pools in file order and stores them by ``PoolType``; the file lists the Greed pools in another
order than the enum, so pools are looked up by name.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass

# PoolType order (ItemPool array, exe 0x333610 checks pool <= 30).
POOL_NAMES = (
    "treasure", "shop", "boss", "devil", "angel", "secret", "library", "shellGame", "goldenChest", "redChest",
    "beggar", "demonBeggar", "curse", "keyMaster", "batteryBum", "momsChest", "greedTreasure", "greedBoss",
    "greedShop", "greedDevil", "greedAngel", "greedCurse", "greedSecret", "craneGame", "ultraSecret", "bombBum",
    "planetarium", "oldChest", "babyShop", "woodenChest", "rottenBeggar",
)
POOL_INDEX = {name: index for index, name in enumerate(POOL_NAMES)}

_POOL = re.compile(r'<Pool\s+Name="([^"]+)"\s*>(.*?)</Pool>', re.S)
_ITEM = re.compile(r"<Item\s([^>]*?)/?>")
_ATTR = re.compile(r'(\w+)="([^"]*)"')
_ITEM_TAG = re.compile(r"<(passive|active|familiar)\s([^>]*?)/?>")


def f32(value: float) -> float:
    return struct.unpack("<f", struct.pack("<f", value))[0]


@dataclass(frozen=True)
class PoolItem:
    item_id: int
    weight: float  # binary32, like the game
    decrease_by: float
    remove_on: float


def parse_item_pools(text: str) -> tuple[tuple[PoolItem, ...], ...]:
    """PoolType index -> the pool's items in file order."""

    by_name = {}
    for name, body in _POOL.findall(text):
        items = []
        for raw in _ITEM.findall(body):
            attrs = dict(_ATTR.findall(raw))
            if "Id" not in attrs:
                continue
            items.append(PoolItem(int(attrs["Id"]), f32(float(attrs.get("Weight", "1"))),
                                  f32(float(attrs.get("DecreaseBy", "1"))), f32(float(attrs.get("RemoveOn", "0.1")))))
        by_name[name] = tuple(items)
    return tuple(by_name.get(name, ()) for name in POOL_NAMES)


@dataclass(frozen=True)
class ItemInfo:
    item_id: int
    name_key: str
    achievement: int | None
    kind: str  # passive / active / familiar / trinket
    description_key: str = ""  # the pickup text: "#KEY" of stringtable.sta, or the text itself
    shop_price: int = 0  # items.xml ``shopprice`` -> ItemConfig +0x7E; 0 means "the usual 15"
    devil_price: int = 0  # items.xml ``devilprice`` -> ItemConfig +0x7C, hearts in a Devil Room

    def description(self, strings: dict[str, str]) -> str:
        key = self.description_key
        return strings.get(key[1:], "") if key.startswith("#") else key


def _number(value: str | None) -> int:
    return int(value) if value and value.lstrip("-").isdigit() else 0


def parse_items(text: str) -> dict[int, ItemInfo]:
    items = {}
    for kind, raw in _ITEM_TAG.findall(text):
        attrs = dict(_ATTR.findall(raw))
        if "id" not in attrs:
            continue
        item_id = int(attrs["id"])
        achievement = attrs.get("achievement")
        items[item_id] = ItemInfo(item_id, attrs.get("name", "").lstrip("#"),
                                  int(achievement) if achievement and achievement.isdigit() else None, kind,
                                  attrs.get("description", ""),
                                  _number(attrs.get("shopprice")), _number(attrs.get("devilprice")))
    return items


_TRINKET_TAG = re.compile(r"<trinket\s([^>]*?)/?>")


def parse_trinkets(text: str) -> dict[int, ItemInfo]:
    """Trinkets of items.xml (their own id range) with the achievement that unlocks them."""

    trinkets = {}
    for raw in _TRINKET_TAG.findall(text):
        attrs = dict(_ATTR.findall(raw))
        if "id" not in attrs:
            continue
        achievement = attrs.get("achievement")
        trinkets[int(attrs["id"])] = ItemInfo(int(attrs["id"]), attrs.get("name", "").lstrip("#"),
                                              int(achievement) if achievement and achievement.isdigit() else None,
                                              "trinket", attrs.get("description", ""))
    return trinkets


_CARD_TAG = re.compile(r"<(card|rune)\s([^>]*?)/?>")


@dataclass(frozen=True)
class CardInfo:
    card_id: int
    name_key: str
    achievement: int | None
    kind: str  # pocketitems.xml "type": tarot, suit, rune, special, object, tarot_reverse
    greed: bool  # the game keeps a card with greedmode="false" out of a Greed run


def parse_cards(text: str) -> dict[int, CardInfo]:
    """Cards and runes of ``pocketitems.xml`` by id: both tags make one list in the game (ids 0..97)."""

    cards = {}
    for _, raw in _CARD_TAG.findall(text):
        attrs = dict(_ATTR.findall(raw))
        if "id" not in attrs:
            continue
        achievement = attrs.get("achievement")
        cards[int(attrs["id"])] = CardInfo(int(attrs["id"]), attrs.get("name", "").lstrip("#"),
                                           int(achievement) if achievement and achievement.isdigit() else None,
                                           attrs.get("type", ""), attrs.get("greedmode", "true") != "false")
    return cards


_PILL_TAG = re.compile(r"<pilleffect\s([^>]*?)/?>")


@dataclass(frozen=True)
class PillEffect:
    effect_id: int
    name_key: str
    achievement: int | None
    kind: int  # pocketitems.xml "class": 0 joke, 1 minor, 2 major, 3 stat change (the +/- suffix is dropped)


def parse_pill_effects(text: str) -> tuple[PillEffect, ...]:
    """``pocketitems.xml`` pill effects in file order, which is the order the run's pill table is built from."""

    effects = []
    for raw in _PILL_TAG.findall(text):
        attrs = dict(_ATTR.findall(raw))
        if "id" not in attrs:
            continue
        achievement = attrs.get("achievement")
        effects.append(PillEffect(int(attrs["id"]), attrs.get("name", "").lstrip("#"),
                                  int(achievement) if achievement and achievement.isdigit() else None,
                                  int(attrs.get("class", "0")[0])))
    return tuple(effects)


_CATEGORY = re.compile(r'<category\s+name="(\w+)"\s*>(.*?)</category>', re.S)
_KEY = re.compile(r'<key\s+name="([^"]+)"\s*>(.*?)</key>', re.S)
_STRING = re.compile(r"<string>(.*?)</string>", re.S)
ENGLISH, RUSSIAN = 0, 4  # string columns after the key: English, Japanese, Korean, Chinese, Russian, ...
ITEMS, POCKET_ITEMS = "Items", "PocketItems"  # stringtable.sta categories: collectibles/trinkets, cards/pills/runes


_METADATA_ITEM = re.compile(r'<item\s+([^>]*?)/>')
_METADATA_ID = re.compile('id="([0-9]+)"')
_METADATA_TAGS = re.compile('tags="([^"]*)"')
_METADATA_QUALITY = re.compile('quality="([0-9]+)"')
OFFENSIVE = "offensive"  # the tag the Tainted Lost is allowed to roll, see ``item_tags``


def parse_item_tags(text: str) -> dict[int, frozenset[str]]:
    """Item id -> its tags from ``items_metadata.xml`` (quality and tags; items.xml has neither).

    An item with no entry gets an empty set, which is also how the game reads it: no entry, no tag.
    """

    tags: dict[int, frozenset[str]] = {}
    for body in _METADATA_ITEM.findall(text):
        found = _METADATA_ID.search(body)
        if found is None:
            continue
        named = _METADATA_TAGS.search(body)
        tags[int(found.group(1))] = frozenset((named.group(1) if named else "").split())
    return tags


def parse_item_quality(text: str) -> dict[int, int]:
    """Item id -> its quality 0..4 from ``items_metadata.xml``; an item with no entry counts as 0, as the game reads it."""

    found: dict[int, int] = {}
    for body in _METADATA_ITEM.findall(text):
        item = _METADATA_ID.search(body)
        if item is None:
            continue
        named = _METADATA_QUALITY.search(body)
        found[int(item.group(1))] = int(named.group(1)) if named else 0
    return found


def parse_item_names(text: str, column: int = RUSSIAN, category: str = ITEMS) -> dict[str, str]:
    """Name key -> the item's name in that language (English where the translation is empty)."""

    names = {}
    for name, block in _CATEGORY.findall(text):
        if name != category:
            continue
        for key, body in _KEY.findall(block):
            strings = _STRING.findall(body)
            if not strings:
                continue
            value = strings[column] if column < len(strings) and strings[column].strip() else strings[ENGLISH]
            names[key] = value.replace("&amp;", "&").replace("&apos;", "'").replace("&quot;", '"').strip()
    return names
