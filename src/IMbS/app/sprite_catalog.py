"""The sprite catalogue: the floor the seed ``TEST MOBS`` shows instead of a generated one.

Every picture the app can draw, laid out room by room so they can be looked over at once instead of hunting for the
floor that happens to hold a given enemy. A room is one page: its own backdrop, and in its cells the sprites of one
kind, each with its id written under it (``room_image.draw_room(labels=...)``) so a wrong-looking one can be named.

Nothing is drawn over anything else: every sprite is measured first (``_size``) and given a block of cells of its
own with a cell of clearance, which is why a page holds a dozen enemies and not ninety -- Chub is five cells wide
and Delirium seventeen. Sprites too big for a 1x1 room go on 2x2 pages. The pages are grouped (floors, rooms,
enemies, pickups, items, ...) and each group starts its own band of the map, ``GROUP_GAP`` rows below the one before.

The pages are built from the asset folders themselves (``render/assets``), so art added later shows up without
touching this file. What a page cannot show: a pit frame that needs a particular ring of neighbours (the pages hold
a block and an L, which is what the tiling is read by) and the per-floor door art of rooms with a special door.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field, replace
from pathlib import Path

from .. import render
from ..contents.names import entity_label
from ..game_data.rooms import RoomLayout
from ..generation.grid import SECTION_H, SECTION_W, RoomShape
from ..generation.plan import FloorRoom
from ..generation.room_pool import RoomEntry, RoomKey
from ..render import backdrops as bd
from ..render import sprites
from .theme_en import ROOM_TYPE_TITLES as ROOM_TYPE_TITLES_EN

CATALOG_SEED_TEXT = "TEST MOBS"
_SHAPES = {RoomShape.ROOMSHAPE_1x1: (1, 1), RoomShape.ROOMSHAPE_2x2: (2, 2)}  # page shape -> map cells it takes
_SMALL, _BIG = int(RoomShape.ROOMSHAPE_1x1), int(RoomShape.ROOMSHAPE_2x2)
_ICON_FILE = re.compile(r"^(\d+)(?:\.(\d+))?\.png$")
_PICKUP, _COLLECTIBLE, _TRINKET, _CARD, _PILL, _SHOPKEEPER = 5, 100, 350, 300, 70, 17
# Rocks, pits and their kin are drawn tiled on their own cell, whatever sheet the floor uses.
_TILED_TYPES = sprites.ROCK_LIKE_TYPES | sprites.SPECIAL_ROCK_TYPES | sprites.PIT_TYPES | {sprites.ROCK}
GROUP_GAP = 2  # blank map rows between two groups of pages
# The catalogue lays its pages out on a map of its own, wider than the game's 13-cell grid: the pages have no doors,
# so nothing reads the floor's room map, and a squarer map is easier to look over.
MAP_WIDTH = 20


def _grid(shape: int) -> tuple[int, int]:
    """The room file's grid for a page of this shape (walls included)."""

    columns, lines = _SHAPES[RoomShape(shape)]
    return SECTION_W * columns + 2, SECTION_H * lines + 2


@dataclass(frozen=True)
class Mark:
    """One drawn sprite: the entity whose picture goes there, and the label written under it."""

    entity_type: int
    variant: int = 0
    subtype: int = 0
    label: str = ""
    item: int | None = None  # a collectible standing on this pedestal (5.100)
    chain: int = 1  # cells in a row this entity takes: a segmented boss is shown as its head and two bodies


@dataclass
class CatalogPage:
    title: str
    group: str = ""
    floor_name: str = "Basement I"
    stage_type: int = 0
    room_type: int = 1
    subtype: int = 0
    shape: int = _SMALL
    placed: dict[tuple[int, int], Mark] = field(default_factory=dict)  # grid cell -> what stands there
    doors: list[tuple[int, int, int, int]] = field(default_factory=list)  # as room_image.door_openings returns them
    dice_face: int | None = None
    english_title: str = ""

    @property
    def cells(self) -> tuple[int, int]:
        """Map cells the page takes: a 1x1 room is one, a 2x2 room four."""

        return _SHAPES[RoomShape(self.shape)]

    @property
    def items(self) -> dict[tuple[int, int], int]:
        """Pedestal cell -> the collectible on it, the way ``draw_room`` takes them."""

        return {cell: mark.item for cell, mark in self.placed.items() if mark.item is not None}

    def contents(self) -> list[dict]:
        """What ``draw_room`` takes as the room's contents: one certain option per cell."""

        return [{"grid_x": grid_x, "grid_y": grid_y, "guaranteed": True,
                 "options": [{"entity_type": mark.entity_type, "variant": mark.variant, "subtype": mark.subtype,
                              "id": f"{mark.entity_type}.{mark.variant}.{mark.subtype}", "weight": 1.0,
                              "label": mark.label or entity_label(mark.entity_type, mark.variant), "notable": True}]}
                for (grid_x, grid_y), mark in self.placed.items()]

    def labels(self) -> dict[tuple[int, int], str]:
        return {cell: mark.label for cell, mark in self.placed.items() if mark.label}


# --- measuring and packing ---------------------------------------------------------------

def _sprite_of(mark: Mark):
    """The picture ``draw_room`` will draw for this mark, and the art cell it is scaled by."""

    if mark.item is not None:
        return sprites.pedestal_sprite(mark.item), bd.ART_CELL
    if mark.entity_type == _SHOPKEEPER:
        return sprites.keeper_sprite(mark.variant, mark.subtype, 1, 1, None), bd.ART_CELL
    by_variant = {_TRINKET: sprites.trinket_sprite, _CARD: sprites.card_sprite, _PILL: sprites.pill_sprite}
    if mark.entity_type == _PICKUP and mark.subtype and mark.variant in by_variant:
        return by_variant[mark.variant](mark.subtype & 0x7FFF), bd.ART_CELL
    if mark.entity_type == sprites.MOM and mark.variant == 0:
        return sprites.mom_foot_sprite(), bd.ART_CELL  # a Mom in a room is her foot, not her door (room_image)
    if mark.entity_type in _TILED_TYPES:
        return None, bd.ART_CELL  # tiled on one cell
    if mark.entity_type in sprites.GRID_EXTRA_TYPES:
        return sprites.grid_extra_sprite(mark.entity_type, mark.variant, None), sprites.ROCK_ART_CELL
    return sprites.entity_icon(mark.entity_type, mark.variant, None, None), bd.ART_CELL


_SPILL = 0.25  # cells a sprite may hang over its block: a 32 px item on a 28 px cell is still one cell wide


def _size(mark: Mark) -> tuple[int, int]:
    """How many cells the sprite really covers, so its block can be kept clear of everything else."""

    sprite, art_cell = _sprite_of(mark)
    if sprite is None:
        return 1, 1
    return (max(1, math.ceil(sprite.width / art_cell - _SPILL)) + mark.chain - 1,
            max(1, math.ceil(sprite.height / art_cell - _SPILL)))


def _pack(marks: list[Mark], *, shape: int = _SMALL, reserve: int = 0) -> list[dict[tuple[int, int], Mark]]:
    """Shelf-pack the marks into as many pages as they need, a cell of clearance around each block.

    A sprite taller than its cell is drawn standing on it, so a mark sits at the bottom of its own block and the
    cells above it stay empty. ``reserve``: rows kept free at the bottom of the page (the floor pages' pit block).
    """

    grid_w, grid_h = _grid(shape)
    grid_h -= reserve
    pages: list[dict[tuple[int, int], Mark]] = []
    placed: dict[tuple[int, int], Mark] = {}
    x, y, shelf = 1, 1, 0
    for mark in marks:
        width, height = _size(mark)
        if x + width > grid_w - 1:  # no room left on this shelf
            x, y, shelf = 1, y + shelf + 1, 0
        if y + max(height, shelf) > grid_h - 1:  # no room left on this page
            if placed:
                pages.append(placed)
            placed, x, y, shelf = {}, 1, 1, 0
        row, first = y + height - 1, x + max(0, (width - mark.chain) // 2)
        for step in range(mark.chain):  # a chain is drawn head first, the cells behind it joined to it
            placed[(first + step, row)] = mark if step == 0 else replace(mark, label="")
        x += width + 1
        shelf = max(shelf, height)
    if placed:
        pages.append(placed)
    return pages


def _fits(mark: Mark, shape: int) -> bool:
    grid_w, grid_h = _grid(shape)
    width, height = _size(mark)
    return width <= grid_w - 2 and height <= grid_h - 2


def _pages_of(title: str, english_title: str, group: str, marks: list[Mark], **page) -> list[CatalogPage]:
    """Pack the marks into 2x2 pages, numbered where there is more than one.

    Why 2x2: with every sprite in a block of its own a 1x1 room holds about a dozen enemies, and the catalogue
    would run to hundreds of pages. A page too small for a sprite is not possible here -- the widest of them,
    Delirium, is 17 cells, and a 2x2 room is 26.
    """

    pages = [CatalogPage(title=title, english_title=english_title, group=group, shape=_BIG, placed=placed, **page)
             for placed in _pack(marks, shape=_BIG)]
    if len(pages) > 1:
        for number, one in enumerate(pages, start=1):
            one.title = f"{title} {number}/{len(pages)}"
            one.english_title = f"{english_title} {number}/{len(pages)}"
    return pages


def _asset_ids(folder: str) -> list[int]:
    """The ids of ``assets/<folder>/<id>.png``, in order."""

    from ..paths import ASSETS

    path = ASSETS / folder
    return sorted(int(file.stem) for file in path.glob("*.png") if file.stem.isdigit())


def _icon_marks() -> list[tuple[int, int]]:
    """(type, variant) of every ``entity_icons`` file the renderer can reach, in type order."""

    found = set()
    from ..paths import ASSETS

    for file in (ASSETS / "entity_icons").glob("*.png"):
        match = _ICON_FILE.match(file.name)
        if match:
            found.add((int(match.group(1)), int(match.group(2) or 0)))
    return sorted(found)


# --- the floors ------------------------------------------------------------------------

# Every backdrop with a rock and a pit sheet of its own: the floor name and stage type to draw the page with.
FLOOR_LOOKS = (
    ("Basement I", 0), ("Basement I", 1), ("Basement I", 2), ("Caves I", 0), ("Caves I", 1), ("Caves I", 2),
    ("Depths I", 0), ("Depths I", 1), ("Depths I", 2), ("Womb I", 0), ("Womb I", 1), ("Womb I", 2),
    ("Downpour I", 0), ("Dross I", 0), ("Mines I", 0), ("Ashpit I", 0), ("Mausoleum I", 0), ("Gehenna I", 0),
    ("Corpse I", 0), ("Blue Womb", 0), ("Sheol", 0), ("Cathedral", 0), ("Dark Room", 0), ("The Chest", 0),
    ("The Shop", 0), ("Home", 0),
)
_PIT, _RAIL_PIT, _RAIL = sprites.PIT, sprites.RAIL_PIT, sprites.RAIL
# A floor page carries what is drawn from that floor's own sheets and has no icon file of its own: its rocks and
# its pits. Three alt rocks and three Fool's Gold rocks in a row, because those pick their frame from the cell.
_ROCK_MARKS = (
    (1000, 0, 0), (1000, 0, 1), (1000, 0, 2), *((1000, 0, sprites.BIG_ROCK_BASE + piece) for piece in range(8)),
    (1001, 0, 0), (sprites.ALT_ROCK, 0, 0), (sprites.ALT_ROCK, 0, 0), (sprites.ALT_ROCK, 0, 0), (1003, 0, 0),
    (1004, 0, 0), (sprites.GOLD_ROCK, 0, 0), (sprites.GOLD_ROCK, 0, 0), (sprites.GOLD_ROCK, 0, 0),
    (sprites.PILLAR, 0, 0), (sprites.PILLAR, 1, 0), (sprites.SPIKED_ROCK, 0, 0), (sprites.SKULL_ROCK, 0, 0),
    (sprites.VARIANT_ROCK, 0, 0), (_RAIL_PIT, 0, 0),
)
# Everything else on the grid is the same picture on every floor, so it gets one page of its own instead of being
# repeated 26 times. The three exceptions are drawn on the floor whose art differs: the Ashpit's rails, the
# mineshaft's own rails and Gehenna's teleporters (sprites.grid_extra_sprite).
_GRID_MARKS = (
    (1400, 0, 0), (1410, 0, 0), (sprites.PRESSURE_PLATE, 0, 0), (sprites.PRESSURE_PLATE, 1, 0),
    (sprites.PRESSURE_PLATE, 3, 0), (sprites.PRESSURE_PLATE, 9, 0), (sprites.PRESSURE_PLATE, 10, 0),
    (sprites.TRAPDOOR, 0, 0), (sprites.CRAWLSPACE, 0, 0), (sprites.DEVIL_STATUE, 0, 0), (sprites.ANGEL_STATUE, 0, 0),
    *((_RAIL, variant, 0) for variant in range(11)),
    *((sprites.TELEPORTER, variant, 0) for variant in range(1, 8)),
)
_FLOOR_EXTRA = {  # chapter -> what only that floor's sheets draw differently
    "Mines": tuple((_RAIL, 64 + variant, 0) for variant in range(11)),
    "Ashpit": tuple((_RAIL, variant, 0) for variant in range(11)),
    "Gehenna": tuple((sprites.TELEPORTER, variant, 0) for variant in range(1, 8)),
}
# Pits fill the bottom of the page: a block and a ring, which is where the frames of a sheet show up.
_PIT_SHAPE = ("XXXXXXX..XXXXX", "XXXXXXX..X...X", "XXXXXXX..X...X", "XXXXXXX..XXXXX")


def _marks_of(spawns) -> list[Mark]:
    return [Mark(*spawn, label=f"{spawn[0]}.{spawn[1]}" + (f".{spawn[2]}" if spawn[2] else ""))
            for spawn in spawns]


def _floor_pages() -> list[CatalogPage]:
    """One page per floor look: its backdrop, its rock and pit sheets, its own rails, its doors."""

    grid_w, grid_h = _grid(_BIG)
    pages = []
    for floor_name, stage_type in FLOOR_LOOKS:
        marks = _marks_of(_ROCK_MARKS + _FLOOR_EXTRA.get(floor_name.split(" ", 1)[0], ()))
        placed = _pack(marks, shape=_BIG, reserve=len(_PIT_SHAPE) + 1)[0]  # one page: they fit a 2x2 room
        for line, row in enumerate(_PIT_SHAPE):
            for column, char in enumerate(row):
                if char == "X":
                    placed[(1 + column, grid_h - 1 - len(_PIT_SHAPE) + line)] = Mark(
                        _PIT, 0, 0, "3000" if (column, line) == (0, 0) else "")
        label = floor_name + (f" ({stage_type})" if stage_type else "")
        pages.append(CatalogPage(title=f"Этаж: {label}", english_title=f"Floor: {label}",
                                 group="floors", floor_name=floor_name, stage_type=stage_type, shape=_BIG,
                                 placed=placed, doors=_plain_doors(grid_w, grid_h)))
    return pages


def _plain_doors(grid_w: int, grid_h: int, kind: int = 1) -> list[tuple[int, int, int, int]]:
    """A door in each wall (room_image.door_openings' form: cell, direction, kind).

    They sit where a room file puts them -- the middle of the first 13x7 section -- so a 2x2 page's doors stand
    where the game's own do rather than on the seam between its halves.
    """

    middle_x, middle_y = 1 + SECTION_W // 2, 1 + SECTION_H // 2
    return [(middle_x, 0, 1, kind), (0, middle_y, 0, kind), (grid_w - 1, middle_y, 2, kind),
            (middle_x, grid_h - 1, 3, kind)]


# --- the rooms -------------------------------------------------------------------------

# Room types with a backdrop, a carpet or a door of their own, as the app draws them (backdrops._ROOM_TYPE_BACKDROP,
# sprites.carpet_sprite, backdrops._SPECIAL_DOORS). The Super Secret Room's backdrop comes from its subtype.
ROOM_PAGES = (
    (2, 0, "Магазин"), (4, 0, "Сокровищница"), (5, 0, "Комната босса"), (6, 0, "Минибосс"), (7, 0, "Секретная"),
    (8, 0, "Суперсекретная"), (9, 0, "Аркада"), (10, 0, "Проклятия"), (11, 0, "Challenge"), (12, 0, "Библиотека"),
    (13, 0, "Sacrifice"), (14, 0, "Дьявола"), (15, 0, "Ангела"), (16, 0, "Подвал"), (17, 0, "Boss Rush"),
    (18, 0, "Спальня Исаака"), (19, 0, "Пустая спальня"), (20, 0, "Vault"), (21, 0, "Кубика"), (22, 0, "Чёрный рынок"),
    (24, 0, "Планетарий"), (27, 1, "Тайный выход: Downpour"), (27, 2, "Тайный выход: Mines"),
    (27, 3, "Тайный выход: Mausoleum"), (29, 0, "Ультрасекретная"),
)
_ROOM_MARKS = {
    2: ((_SHOPKEEPER, 0, 1), (_PICKUP, _COLLECTIBLE, 0), (_PICKUP, 150, 0)),
    9: ((_SHOPKEEPER, 0, 1), (6, 1, 0), (6, 2, 0), (6, 3, 0), (6, 4, 0), (6, 5, 0), (6, 6, 0)),
    13: ((1930, 0, 0),),
    14: ((sprites.DEVIL_STATUE, 0, 0), (_PICKUP, _COLLECTIBLE, 0)),
    15: ((sprites.ANGEL_STATUE, 0, 0), (_PICKUP, _COLLECTIBLE, 0)),
    21: ((sprites.PRESSURE_PLATE, 1, 0),),
    27: ((sprites.TRAPDOOR, 0, 0),),
}


def _room_pages() -> list[CatalogPage]:
    grid_w, grid_h = _grid(_SMALL)
    pages = []
    for room_type, subtype, title in ROOM_PAGES:
        marks = [Mark(*spawn, label=f"{spawn[0]}.{spawn[1]}") for spawn in _ROOM_MARKS.get(room_type, ())]
        placed = _pack(marks)[0] if marks else {}
        english_title = ROOM_TYPE_TITLES_EN[room_type]
        if room_type == 27:
            english_title = f"{english_title}: {title.split(': ', 1)[1]}"
        pages.append(CatalogPage(
            title=f"Комната: {title}", english_title=english_title, group="rooms", room_type=room_type,
            subtype=subtype, placed=placed,
            # The door of a room of this type: ``door_kind`` is what the floor's own picture is picked by.
            doors=_plain_doors(grid_w, grid_h, bd.door_kind(room_type, 1)),
            dice_face=5 if room_type == 21 else None))
    return pages


def _grid_page() -> list[CatalogPage]:
    """The grid entities whose picture is the same on every floor: fires, plates, trapdoors, rails, statues."""

    placed = _pack(_marks_of(_GRID_MARKS), shape=_BIG)[0]
    return [CatalogPage(title="Сетка: общие для всех этажей", english_title="Grid: used on all floors",
                        group="rooms", shape=_BIG, placed=placed)]


def _exit_door_page() -> list[CatalogPage]:
    """The doors that lead out of a floor instead of to a neighbour: Mega Satan's, the mirror, the mineshaft."""

    grid_w, grid_h = _grid(_SMALL)
    kinds = (bd.MEGA_SATAN_DOOR, bd.MIRROR_DOOR, bd.MINESHAFT_DOOR, 7)
    doors = [(grid_x, grid_y, direction, kind)
             for (grid_x, grid_y, direction, _), kind in zip(_plain_doors(grid_w, grid_h), kinds)]
    return [CatalogPage(title="Двери: выходы с этажа", english_title="Doors: floor exits", group="rooms", doors=doors)]


# --- entities, pickups and the things with a picture per id -----------------------------

_CHAIN = 3  # cells a segmented boss is shown over: its head and two of its bodies (room_image._segment_bodies)


def _entity_pages() -> list[CatalogPage]:
    """Every entity icon except the pickups and the shopkeepers, which have pages of their own."""

    marks = [Mark(entity_type, variant, 0, f"{entity_type}.{variant}",
                  chain=_CHAIN if (entity_type, variant) in sprites.SEGMENTED_BOSSES else 1)
             for entity_type, variant in _icon_marks() if entity_type not in (_PICKUP, _SHOPKEEPER)]
    return _pages_of("Мобы", "Enemies", "mobs", marks)


# A pickup's subtype picks the picture for hearts, coins, keys, bombs and chests (room_contents._ROLLED_SUBTYPE).
_PICKUP_SUBTYPES = {10: range(1, 13), 20: range(1, 8), 30: range(1, 5), 40: range(1, 7), 50: range(1, 4)}


def _pickup_pages() -> list[CatalogPage]:
    marks = []
    for entity_type, variant in _icon_marks():
        if entity_type != _PICKUP:
            continue
        for subtype in _PICKUP_SUBTYPES.get(variant, (0,)):
            marks.append(Mark(entity_type, variant, subtype, f"5.{variant}" + (f".{subtype}" if subtype else "")))
    return _pages_of("Пикапы", "Pickups", "pickups", marks)


def _item_pages() -> list[CatalogPage]:
    """Every collectible, each on the altar the app draws a predicted item with."""

    return _pages_of("Предметы", "Items", "items",
                     [Mark(_PICKUP, _COLLECTIBLE, 0, str(item), item=item) for item in _asset_ids("items")])


def _subtype_pages(title: str, english_title: str, group: str, folder: str, variant: int) -> list[CatalogPage]:
    """Trinkets, cards and pills: the pickup draws the id its subtype names."""

    return _pages_of(title, english_title, group, [Mark(_PICKUP, variant, asset_id, str(asset_id))
                                                   for asset_id in _asset_ids(folder)])


def _keeper_pages() -> list[CatalogPage]:
    """The shopkeepers: every kind in every skin (sprites.keeper_sprite)."""

    marks = []
    for variant in range(5):  # shopkeeper, hanging, error, special shopkeeper, special hanging
        skins = (0,) if variant == 2 else range(1, 10)
        marks += [Mark(_SHOPKEEPER, variant, skin, f"17.{variant}.{skin}") for skin in skins]
    return _pages_of("Торговцы", "Shopkeepers", "keepers", marks)


def build_pages() -> list[CatalogPage]:
    return (_floor_pages() + _room_pages() + _grid_page() + _exit_door_page() + _entity_pages() + _pickup_pages() + _item_pages()
            + _subtype_pages("Брелоки", "Trinkets", "trinkets", "trinkets", _TRINKET)
            + _subtype_pages("Карты", "Cards", "cards", "cards", _CARD)
            + _subtype_pages("Таблетки", "Pills", "pills", "pills", _PILL) + _keeper_pages())


# --- the floor the app shows ------------------------------------------------------------

def _layout(page: CatalogPage) -> RoomLayout:
    grid_w, grid_h = _grid(page.shape)
    return RoomLayout(room_type=page.room_type, variant=0, subtype=page.subtype, difficulty=0, name=page.title,
                      weight=1.0, grid_width=grid_w, grid_height=grid_h, shape=page.shape, doors=(), spawns=())


def catalog_rooms(pages: list[CatalogPage], width: int = MAP_WIDTH) -> list[FloorRoom]:
    """The pages as rooms of a floor: each group its own band of rows, ``GROUP_GAP`` blank rows between groups."""

    rooms: list[FloorRoom] = []
    column, line, band, group = 0, 0, 1, pages[0].group if pages else ""
    for index, page in enumerate(pages):
        page_columns, page_lines = page.cells
        if page.group != group:  # a new group starts a new band, a gap below the one before
            column, line, band, group = 0, line + band + GROUP_GAP, 1, page.group
        elif column + page_columns > width:
            column, line, band = 0, line + band, 1
        room = FloorRoom(index=index, column=column, line=line, shape=RoomShape(page.shape), parent_direction=-1,
                         link=(column, line), distance=0)
        room.assign(RoomEntry(RoomKey(0, 0, index), _layout(page), 1.0, 0))
        rooms.append(room)
        column += page_columns
        band = max(band, page_lines)
    return rooms
