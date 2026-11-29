"""Sprites drawn inside a room: entity icons, rocks, pits and shopkeepers (from ``assets/``)."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from PIL import Image

from ..paths import ASSETS
ENTITY_ICONS = ASSETS / "entity_icons"
ROCKS = ASSETS / "grid_rocks"
PITS = ASSETS / "grid_pits"
KEEPERS = ASSETS / "keepers"

ROCK, ALT_ROCK, PIT, SHOPKEEPER = 1000, 1002, 3000, 17
BIG_ROCK_BASE = 100  # a resolved rock subtype >= 100 is merged piece (subtype - 100)
ROCK_ART_CELL = 26  # rock and pit sheets tile on a 26 px cell
# Merged pieces sit 3 art px toward their partner; single rock frames sit a little higher.
BIG_ROCK_SHIFT = {0: (-3, 0), 1: (3, 0), 2: (0, -3), 3: (0, 3), 4: (-3, -3), 5: (3, -3), 6: (-3, 3), 7: (3, 3)}
SINGLE_ROCK_LIFT = {0: -1, 1: -3, 2: -4}


@lru_cache(maxsize=None)
def _open(path: str) -> Image.Image | None:
    file = Path(path)
    return Image.open(file).convert("RGBA") if file.exists() else None


def _first_existing(folder: Path, names) -> Image.Image | None:
    for name in names:
        if name:
            image = _open(str(folder / name))
            if image is not None:
                return image
    return None


# --- rocks ---------------------------------------------------------------------

_SECRET_TYPES = {7, 8, 29}
_CHAPTER_ROCKS = {
    ("Basement", 0): "basement", ("Basement", 1): "cellar", ("Basement", 2): "burningbasement",
    ("Caves", 0): "caves", ("Caves", 1): "catacombs", ("Caves", 2): "drownedcaves",
    ("Depths", 0): "depths", ("Depths", 1): "necropolis", ("Depths", 2): "dankdepths",
    ("Womb", 0): "womb", ("Womb", 1): "utero", ("Womb", 2): "scarredwomb",
}
# Alt-path chapters by name (either floor, I or II).
_ALT_PATH_ROCKS = {"Downpour": "downpour", "Dross": "dross", "Mines": "mines", "Ashpit": "ashpit",
                   "Mausoleum": "mausoleum", "Gehenna": "gehenna", "Corpse": "corpse"}
# Floors past the Womb (backdrops.xml "rocks"): the Dark Room reuses Sheol's rocks, the Chest the Basement's.
_LATE_ROCKS = {"Blue Womb": "bluewomb", "Sheol": "sheol", "Cathedral": "cathedral", "Dark Room": "sheol", "The Chest": "basement"}


def _alt_chapter(floor_name: str | None) -> str:
    return (floor_name or "").split(" ", 1)[0]
_ROCK_SHEET_FALLBACK = {"necropolis": "depths", "dankdepths": "depths", "mines": "caves"}


def _chapter_key(floor_name: str, stage_type: int) -> tuple[str, int]:
    return floor_name.rsplit(" ", 1)[0], stage_type if stage_type in (0, 1, 2) else 0


def rock_sheet(floor_name: str | None, stage_type: int, room_type: int | None) -> str | None:
    if room_type in _SECRET_TYPES:
        return "secretroom"
    if not floor_name:
        return None
    return (_LATE_ROCKS.get(floor_name) or _ALT_PATH_ROCKS.get(_alt_chapter(floor_name))
            or _CHAPTER_ROCKS.get(_chapter_key(floor_name, stage_type)))


def rock_sprite(floor_name: str | None, stage_type: int, room_type: int | None, gx: int, gy: int, subtype: int | None,
                sheet: str | None = None) -> Image.Image | None:
    """``sheet``: the room's rock sheet (backdrops.rock_sheet); None falls back to the floor's."""

    if subtype is not None and subtype >= BIG_ROCK_BASE:
        name = f"big{subtype - BIG_ROCK_BASE}"
    elif subtype is not None and 0 <= subtype < 3:
        name = f"normal{subtype}"
    else:
        name = f"normal{(gx * 7 + gy * 13) % 3}"  # unresolved: a stable frame per cell
    sheet = sheet or rock_sheet(floor_name, stage_type, room_type)
    return _first_existing(ROCKS, (sheet and f"{sheet}_{name}.png", _ROCK_SHEET_FALLBACK.get(sheet or "") and f"{_ROCK_SHEET_FALLBACK[sheet]}_{name}.png"))


BOMB_ROCK, TINTED_ROCK, SUPER_TINTED_ROCK, GOLD_ROCK = 1001, 1003, 1004, 1005
SPECIAL_ROCK_TYPES = frozenset({BOMB_ROCK, ALT_ROCK, TINTED_ROCK, SUPER_TINTED_ROCK, GOLD_ROCK})
_SPECIAL_ROCK_FRAMES = {BOMB_ROCK: "bombrock0", TINTED_ROCK: "tinted0", SUPER_TINTED_ROCK: "superspecial0"}
# Alt and Fool's Gold rocks have three frames each; the sheet keeps them next to the plain ones.
_THREE_FRAME_ROCKS = {ALT_ROCK: "alt", GOLD_ROCK: "foolsgold"}


def special_rock_sprite(kind: int, sheet: str | None, gx: int, gy: int) -> Image.Image | None:
    """Bomb, alt (urn, mushroom, skull, ...), tinted, super tinted and Fool's Gold rocks: frames of the room's own
    rock sheet, so they take its colours (a blue bomb rock in the Blue Womb, Basement rocks in a Caves Arcade)."""

    if sheet is None:
        return None
    animation = _THREE_FRAME_ROCKS.get(kind)
    name = f"{animation}{(gx * 7 + gy * 13) % 3}" if animation else _SPECIAL_ROCK_FRAMES.get(kind)
    if name is None:
        return None
    fallback = f"{animation}0" if animation else name
    return _first_existing(ROCKS, (f"{sheet}_{name}.png", f"{sheet}_{fallback}.png", f"basement_{name}.png"))


# --- pits ------------------------------------------------------------------------

_CHAPTER_PITS = {
    ("Caves", 1): "grid_pit_catacombs",
    ("Depths", 0): "grid_pit_depths", ("Depths", 1): "grid_pit_necropolis", ("Depths", 2): "grid_pit_dankdepths",
    ("Womb", 0): "grid_pit_womb", ("Womb", 1): "grid_pit_utero", ("Womb", 2): "grid_pit_blood_scarredwomb",
}
_ALT_PATH_PITS = {"Downpour": "grid_pit_downpour", "Dross": "grid_pit_dross", "Mines": "grid_pit_mines",
                  "Ashpit": "grid_pit_ashpit", "Mausoleum": "grid_pit_mausoleum", "Gehenna": "grid_pit_gehenna"}
PIT_FRAME_COUNT = 33

# (frame, required neighbours, required absent neighbours), applied in order; later matches win.
_PIT_SPECIAL_FRAMES = (
    (17, "UL", "uRD"), (18, "UR", "rLD"), (19, "LD", "lUR"), (20, "RD", "dLU"),
    (21, "LURD", "u"), (22, "LURD", "r"), (25, "URD", "Lr"), (26, "LUD", "Ru"),
    (24, "LURD", "ld"), (23, "LURD", "ru"), (27, "LURu", "rD"), (28, "LURr", "uD"),
    (29, "LUR", "Dru"), (30, "LRDl", "Ud"), (31, "LRDd", "Ul"), (32, "LRD", "Uld"),
)
# Letters: L/U/R/D sides; u = up-left, r = up-right, l = down-left, d = down-right diagonals.


def pit_frame(neighbours: set[str]) -> int:
    """Frame of a pit from its neighbouring pits (StageAPI / Basement Renovator table)."""

    frame = ("L" in neighbours) | ("U" in neighbours) << 1 | ("R" in neighbours) << 2 | ("D" in neighbours) << 3
    for special, present, absent in _PIT_SPECIAL_FRAMES:
        if all(n in neighbours for n in present) and not any(n in neighbours for n in absent):
            frame = special
    return frame


def pit_sprite(floor_name: str | None, stage_type: int, frame: int, sheet_name: str | None = None) -> Image.Image | None:
    """``sheet_name`` comes from the room's backdrop (backdrops.xml); the floor tables are the fallback."""

    if sheet_name:
        image = _open(str(PITS / f"{sheet_name}_{frame}.png"))
        if image is not None:
            return image
    if not 0 <= frame < PIT_FRAME_COUNT:
        return None
    sheet = _ALT_PATH_PITS.get(_alt_chapter(floor_name))
    if sheet is None and floor_name:
        sheet = _CHAPTER_PITS.get(_chapter_key(floor_name, stage_type))
    return _first_existing(PITS, (sheet and f"{sheet}_{frame}.png", f"grid_pit_{frame}.png"))


# --- other grid objects ----------------------------------------------------------

GRID_EXTRA = ASSETS / "grid_extra"
RAIL, RAIL_PIT, EVENT_PIT = 6000, 6001, 3009
PRESSURE_PLATE, TRAPDOOR, CRAWLSPACE, ANGEL_STATUE, TELEPORTER = 4500, 9000, 9100, 5001, 6100
DEVIL_STATUE = 5000
PILLAR, SPIKED_ROCK, SKULL_ROCK, VARIANT_ROCK = 1901, 1010, 1008, 1009
_BOSS_ROOM, _MOTHER_FLOOR = 5, "Corpse II"  # where a trapdoor is the hole into Mother's fight, not the next floor
# A Secret Exit room's trapdoor leads down the alt path, and the game loads its art from the room's own subtype
# (exe RVA 0x31F6D6: room type 27, then subtype 1 -> trapdoor_downpour, 2 -> trapdoor_mines, 3 -> trapdoor_mausoleum).
# The room files name those layouts the same way ("Secret Exit (mines)").
_SECRET_EXIT_ROOM = 27
_ALT_PATH_TRAPDOORS = {1: "trapdoor_downpour.png", 2: "trapdoor_mines.png", 3: "trapdoor_mausoleum.png"}
PIT_TYPES = frozenset({PIT, EVENT_PIT, RAIL_PIT})  # all spawn a pit (GridEntityType 7), as the room dumps show
ROCK_LIKE_TYPES = frozenset({PILLAR, SPIKED_ROCK, SKULL_ROCK, VARIANT_ROCK})
GRID_EXTRA_TYPES = frozenset({RAIL, PRESSURE_PLATE, TRAPDOOR, CRAWLSPACE, ANGEL_STATUE, DEVIL_STATUE, TELEPORTER})
FLOOR_LEVEL_TYPES = PIT_TYPES | {RAIL, PRESSURE_PLATE, TRAPDOOR, CRAWLSPACE, TELEPORTER}
_ROCK_LIKE_FRAMES = {PILLAR: "pillar", SPIKED_ROCK: "spiked0", SKULL_ROCK: "alt20", VARIANT_ROCK: "normal0"}
# A pressure plate's picture is its variant (exe 0x585FCB, see tools/assets.py GRID_EXTRA): the plain room-clear
# plate is silver, the Reward Plate keeps the anm2's own sheet, and Repentance's buttons swap it -- 3 is the
# Mines/Ashpit one that opens the way into the mineshaft (yellow), 9 the kill switch (red), 10..13 the event
# buttons (black). Anything else, Greed mode's timer plate included, is drawn as the Reward Plate's sheet.
_PLATE_SPRITES = {0: "plate_0.png", 3: "plate_rail.png", 9: "plate_kill.png",
                  **{variant: "plate_output.png" for variant in range(10, 14)}}


def rock_like_sprite(floor_name: str | None, stage_type: int, room_type: int | None, kind: int, variant: int,
                     sheet: str | None = None) -> Image.Image | None:
    """Pillars (1901), spiked rocks (1010), skull rocks (1008): frames of the room's rock sheet."""

    frame = _ROCK_LIKE_FRAMES[kind]
    if kind == PILLAR:
        frame = f"pillar{variant % 2}"
    sheet = sheet or rock_sheet(floor_name, stage_type, room_type)
    return _first_existing(ROCKS, (sheet and f"{sheet}_{frame}.png", f"basement_{frame}.png"))


def grid_extra_sprite(kind: int, variant: int, floor_name: str | None,
                      room_type: int | None = None, room_subtype: int = 0) -> Image.Image | None:
    """Rails, pressure plates, trapdoors, teleporters and the statues (``tools/assets.py grid-extra``)."""

    chapter = _alt_chapter(floor_name)
    if kind == TRAPDOOR and room_type == _BOSS_ROOM and floor_name == _MOTHER_FLOOR:
        # Corpse II's boss room holds one 9000 trapdoor, and the game draws it as the wide hole down to Mother's
        # arena rather than the ordinary way to the next floor (``trapdoor_corpse_big``, twice the sprite size).
        return _first_existing(GRID_EXTRA, ("trapdoor_corpse_big.png", "trapdoor.png"))
    if kind == RAIL:
        if variant >= 64:  # the mineshaft's own rails
            names = (f"rail_mineshaft_{variant - 64}.png",)
        else:
            prefix = "rail_ashpit_" if chapter == "Ashpit" else "rail_"
            names = (f"{prefix}{variant}.png", f"{prefix}{variant & 15}.png", f"rail_{variant & 15}.png")
    elif kind == RAIL_PIT:
        names = (f"pitrail_{variant}.png", "pitrail_0.png")
    elif kind == PRESSURE_PLATE:
        names = (_PLATE_SPRITES.get(variant, "plate_1.png"),)
    elif kind in (TRAPDOOR, CRAWLSPACE):
        alt = _ALT_PATH_TRAPDOORS.get(room_subtype) if kind == TRAPDOOR and room_type == _SECRET_EXIT_ROOM else None
        names = ((alt,) if alt else ()) + ("trapdoor.png",)
    elif kind == TELEPORTER:
        names = ((f"teleporter_gehenna_{variant}.png",) if chapter == "Gehenna" else ()) + (f"teleporter_{variant}.png", "teleporter_1.png")
    elif kind == ANGEL_STATUE:
        names = ("statue_angel.png",)
    elif kind == DEVIL_STATUE:
        names = ("statue_devil.png",)  # effect 1000.6: Satan's sprite, "SmallIdle"
    else:
        return None
    return _first_existing(GRID_EXTRA, names)


BEDROOM, BARREN_ROOM = 18, 19


def carpet_sprite(room_type: int | None) -> Image.Image | None:
    """Isaac's carpet (effect 1000.74): the game lays it in the middle of both bedrooms, the Barren Room's worn."""

    if room_type not in (BEDROOM, BARREN_ROOM):
        return None
    return _open(str(GRID_EXTRA / ("carpet_barren.png" if room_type == BARREN_ROOM else "carpet.png")))


MOM = 45  # Mom's boss layouts place her five times: in the middle (her foot) and at the four doors
MOM_FOOT_BELOW = 25  # art px of the picture below the cell it stands on: the shadow around the shoe


def mom_foot_sprite() -> Image.Image | None:
    """Mom's foot on the floor (Stomp, knee down; ``tools/assets.py grid-extra``); the bottom centre is the shadow."""

    return _open(str(GRID_EXTRA / "mom_foot.png"))


# Bosses a room file places as a chain of cells, one cell per segment: the game grows a single head and drags the
# rest behind it, so every cell of a chain but the first draws the body picture (``tools/assets.py segments``).
SEGMENTED_BOSSES = frozenset({(19, 0), (19, 1), (19, 2), (19, 3), (28, 0), (28, 1), (28, 2)})


@lru_cache(maxsize=None)
def segment_icon(entity_type: int, variant: int) -> Image.Image | None:
    """The body of a segmented boss, ``<type>.<variant>_body.png``; None when only the head has art."""

    return _open(str(ENTITY_ICONS / f"{entity_type}.{variant}_body.png"))


# --- dice room -------------------------------------------------------------------

DICE_FLOOR = ASSETS / "dice_floor"


def dice_floor_sprite(pips: int) -> Image.Image | None:
    """The Dice Room slab (effect 1000.76) showing ``pips``; 160 art px, centred on the room."""

    return _open(str(DICE_FLOOR / f"{pips}.png"))


# --- predicted items -------------------------------------------------------------

ITEMS = ASSETS / "items"
_ITEM_RAISE = 16  # art px the item's 32 px cell starts above the altar's cell (its picture sits on the stone)


@lru_cache(maxsize=None)
def pedestal_sprite(item_id: int) -> Image.Image | None:
    """The stone altar with the item standing on it, 32 px wide (``tools/assets.py items``); None without the art."""

    altar, item = _open(str(ITEMS / "_altar.png")), _open(str(ITEMS / f"{item_id}.png"))
    if altar is None or item is None:
        return None
    canvas = Image.new("RGBA", (32, 32 + _ITEM_RAISE))
    canvas.alpha_composite(altar.convert("RGBA"), (0, _ITEM_RAISE))
    canvas.alpha_composite(item.convert("RGBA"), (0, 0))
    box = canvas.getbbox()
    return canvas.crop((0, box[1], 32, box[3])) if box else canvas


# The Crane Game's own art holds a 32x32 item slot (the anm2's "Item" layer, drawn at -12 from the origin with a
# 16x16 pivot): inside the icon tools/assets.py builds, that slot starts here. The layer itself is left out of the
# icon (assets.ICON_SKIP_LAYERS) because the game fills it with the prize, which is what this draws.
CRANE_GAME, CRANE_ITEM_SLOT = (6, 16), (6, 17)


@lru_cache(maxsize=None)
def crane_sprite(item_id: int) -> Image.Image | None:
    """The Crane Game with the item it holds behind the glass; None when either picture is missing."""

    crane = _open(str(ENTITY_ICONS / "6.16.png"))
    item = _open(str(ITEMS / f"{item_id}.png"))
    if crane is None or item is None:
        return None
    canvas = crane.convert("RGBA").copy()
    canvas.alpha_composite(item.convert("RGBA"), CRANE_ITEM_SLOT)
    return canvas


def item_sprite(item_id: int) -> Image.Image | None:
    """The item alone, as a shop shows it on the floor (no altar); None without the art."""

    item = _open(str(ITEMS / f"{item_id}.png"))
    return None if item is None else item.convert("RGBA")


def trinket_sprite(trinket_id: int) -> Image.Image | None:
    """A trinket's own picture (``tools/assets.py trinkets``); None without the art."""

    trinket = _open(str(ASSETS / "trinkets" / f"{trinket_id}.png"))
    return None if trinket is None else trinket.convert("RGBA")


def card_sprite(card_id: int) -> Image.Image | None:
    """A card's own face (``tools/assets.py cards``); None for the runes and soul stones, which have no face
    there and keep the generic picture."""

    card = _open(str(ASSETS / "cards" / f"{card_id}.png"))
    return None if card is None else card.convert("RGBA")


def pill_sprite(colour: int) -> Image.Image | None:
    """The pill of that colour (``tools/assets.py pills``), horse pills included; None without the art."""

    pill = _open(str(ASSETS / "pills" / f"{colour & 0x7FF}.png"))
    return None if pill is None else pill.convert("RGBA")


# --- shopkeepers -----------------------------------------------------------------

_KEEPER_KINDS = {0: "shopkeeper", 1: "hanging", 2: "error_keeper", 3: "special_shopkeeper", 4: "special_hanging"}


def keeper_sprite(variant: int, subtype: int, gx: int, gy: int, view_seed: int | None) -> Image.Image | None:
    kind = _KEEPER_KINDS.get(variant)
    if kind is None:
        return None
    if variant == 2:
        return _first_existing(KEEPERS, (f"{kind}.png",))
    skin = subtype if 1 <= subtype <= 9 else (gx * 7 + gy * 13 + (view_seed or 0)) % 9 + 1
    return _first_existing(KEEPERS, (f"{kind}_{skin}.png", f"{kind}_1.png"))


# --- other entities --------------------------------------------------------------

_URN_ROOM_TYPES = {2, 9, 15}  # Shop, Arcade, Angel: alt rocks are always urns
_ALT_ROCK_LOOK = {
    "Basement I": "urn", "Basement II": "urn", "Caves I": "mushroom", "Caves II": "mushroom",
    "Depths I": "skull", "Depths II": "skull", "Womb I": "polyp", "Womb II": "polyp",
    "Downpour": "bucket", "Dross": "bucket", "Mines": "mushroom", "Ashpit": "mushroom",
    "Mausoleum": "skull", "Gehenna": "skull",
}
# Grid fireplaces spawn as Fire Place entities: 1400 a normal one, 1410 a red one (room dumps: 33.0 / 33.1).
_ICON_ALIASES = {(1400, 0): (33, 0), (1410, 0): (33, 1)}
_SCALE_OVERRIDES = {"5.150.png": 0.5, "5.100.png": 0.5}  # hand-made icons drawn at 2x
_WIKI_SCALE, _WIKI_MAX_ART, _GRID_ICON_ART = 0.5, 96, 32
GIANT_POOP = 1499
# A grid picture is drawn one cell wide, except the Giant Poop, which stands over two cells each way in the game.
_BIG_GRID_ICONS = {f"{GIANT_POOP}.png": 2}
CENTRED_ON_CELL = frozenset({GIANT_POOP})  # drawn around its cell rather than standing on it, big as it is


@lru_cache(maxsize=1)
def _icon_sources() -> dict[str, str]:
    try:
        return json.loads((ENTITY_ICONS / "_wiki_sources.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _native_size(file_name: str, icon: Image.Image, entity_type: int) -> Image.Image:
    """Scale an icon to game pixels: wiki art is ~2x, hand-made grid icons are drawn large."""

    if file_name in _SCALE_OVERRIDES:
        scale = _SCALE_OVERRIDES[file_name]
    elif "wikia" in _icon_sources().get(file_name, ""):
        scale = min(_WIKI_SCALE, _WIKI_MAX_ART / max(icon.size))
    elif entity_type >= 1000:
        scale = _GRID_ICON_ART * _BIG_GRID_ICONS.get(file_name, 1) / max(icon.size)
    else:
        return icon
    return icon.resize((max(1, round(icon.width * scale)), max(1, round(icon.height * scale))), Image.Resampling.LANCZOS)


@lru_cache(maxsize=None)
def entity_icon(entity_type: int, variant: int, floor_name: str | None, room_type: int | None) -> Image.Image | None:
    if entity_type == ALT_ROCK:
        look = "urn" if room_type in _URN_ROOM_TYPES else ("rock" if floor_name is None else _ALT_ROCK_LOOK.get(floor_name) or _ALT_ROCK_LOOK.get(_alt_chapter(floor_name), "rock"))
        names = (f"{ALT_ROCK}_{look}.png", f"{ALT_ROCK}.png")
    else:
        entity_type, variant = _ICON_ALIASES.get((entity_type, variant), (entity_type, variant))
        names = (f"{entity_type}.{variant}.png", f"{entity_type}.png", f"{entity_type}.0.png")
    for name in names:
        image = _open(str(ENTITY_ICONS / name))
        if image is not None:
            return _native_size(name, image, entity_type)
    return None
