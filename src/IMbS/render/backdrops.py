"""Room walls, floor and doors from the game's backdrop sheets (``assets/backdrops``, ``assets/doors``).

A backdrop sheet holds up to six 234x156 room quadrants (52 px of wall plus half
a 13x7 floor). At art scale a grid cell is 28 px and a wall 52 px.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from xml.etree import ElementTree

from PIL import Image

from ..core.rng import IsaacRng
from ..generation.grid import DIRECTION_OFFSETS
from .sprites import ASSETS

BACKDROPS = ASSETS / "backdrops"
DOORS = ASSETS / "doors"
ART_CELL = 28
ART_WALL = 52
QUADRANT = (234, 156)
SECTION_W, SECTION_H = 13, 7  # floor tiles per map cell
FLOOR_EDGE = 13  # dark line along the walls at the start of each quadrant floor

_CHAPTER_BACKDROP = {
    ("Basement", 0): 1, ("Basement", 1): 2, ("Basement", 2): 3, ("Caves", 0): 4, ("Caves", 1): 5, ("Caves", 2): 6,
    ("Depths", 0): 7, ("Depths", 1): 8, ("Depths", 2): 9, ("Womb", 0): 10, ("Womb", 1): 11, ("Womb", 2): 12,
}
# Alt-path chapters by name (either floor, I or II).
_ALT_PATH_BACKDROP = {"Downpour": 31, "Dross": 45, "Mines": 32, "Ashpit": 46, "Mausoleum": 33, "Gehenna": 47, "Corpse": 34}
# Floors past the Womb, by their full name.
_LATE_BACKDROP = {"Blue Womb": 13, "Sheol": 14, "Cathedral": 15, "Dark Room": 16, "The Chest": 17,
                  "The Shop": 28, "Ultra Greed": 28,  # Greed's shop floors: 0b_ultragreedshop
                  "Home": 49}
# Room type -> backdrop id (switch at 0x003F145F). Super Secret rooms use their subtype.
_ROOM_TYPE_BACKDROP = {2: 20, 7: 23, 9: 25, 10: 14, 11: 14, 12: 19, 13: 30, 14: 14, 15: 15, 17: 14, 18: 21, 19: 22, 20: 17, 21: 24, 22: 14, 29: 50}
SUPER_SECRET, ULTRA_SECRET, SHOP = 8, 29, 2
# Shop walls get richer with the shop level (quadrant indexes of the shop sheet).
_SHOP_WALLS = {0: (0, 2), 1: (2, 4)}
_SHOP_WALLS_RICH = (1, 3, 4, 5)


@dataclass(frozen=True)
class Backdrop:
    sheet: str
    wall_variants: int
    floor_variants: int
    l_floor: str | None  # floor pieces for L-shaped rooms
    narrow_floor: str | None  # floor pieces for corridors
    door: str | None
    hole_in_wall: str | None
    pit: str | None  # pit sheet of this backdrop, e.g. "grid_pit_catacombs"
    # Rock sheet of this backdrop ("secretroom" for rocks_secretroom.png). None: the game keeps grid_rock.anm2's own
    # rocks_basement.png, so Shops, Arcades, Libraries, bedrooms, ... have Basement rocks on every floor.
    rocks: str | None = None
    water_pit: str | None = None  # pit sheet of a room with water (lava in the Mines, blood in the Womb)
    water_pits_mode: int = 0  # 0: never, 1: half the rooms, 2: always (Room::Init 0x3F35D5, see has_water)


@lru_cache(maxsize=1)
def backdrop_table() -> dict[int, Backdrop]:
    table = {}
    path = BACKDROPS / "backdrops.xml"
    if not path.exists():
        return table
    for node in ElementTree.parse(path).getroot().iter("backdrop"):
        a = node.attrib
        if not a.get("gfx", "").lower().endswith(".png"):
            continue
        table[int(a["id"])] = Backdrop(
            sheet=a["gfx"].lower(),
            wall_variants=max(1, int(a.get("wallvariants") or 1)),
            floor_variants=max(1, int(a.get("floorvariants") or 1)),
            l_floor=a.get("lfloorgfx", "").lower() or None,
            narrow_floor=a.get("nfloorgfx", "").lower() or None,
            door=Path(a["door"]).stem.lower() if a.get("door") else None,
            hole_in_wall=Path(a["holeinwall"]).stem.lower() if a.get("holeinwall") else None,
            pit=Path(a["pit"]).stem.lower() if a.get("pit") else None,
            rocks=Path(a["rocks"]).stem.lower().removeprefix("rocks_") if a.get("rocks") else None,
            water_pit=Path(a["waterpit"]).stem.lower() if a.get("waterpit") else None,
            water_pits_mode=int(a.get("waterpitsmode") or 0),
        )
    return table


_WATER_SHIFT = 35
FLOODED_CAVES_STAGE = 6  # its rooms always have water (Room::Init 0x3F35D5, unless a Manager flag is set)


def has_water(backdrop: Backdrop | None, decoration_seed: int | None, room_stage: int = 0) -> bool:
    """Whether the room stands in water (lava in the Mines, blood in the Womb): ``Room::Init`` 0x3F35A9.

    Decided once, on the first visit, from the room's decoration seed: the backdrop's ``waterpitsmode`` is 2 for
    "always", 1 for "one room in two" (the first draw of RNG(decoration seed, 35) must be even) and 0 for "never".
    The pits are then drawn from the backdrop's ``waterpit`` sheet instead of its ``pit`` one.
    """

    if room_stage == FLOODED_CAVES_STAGE:
        return True
    if backdrop is None or backdrop.water_pits_mode == 0:
        return False
    if backdrop.water_pits_mode >= 2:
        return True
    if not decoration_seed:
        return False
    return IsaacRng(decoration_seed, _WATER_SHIFT).next() % 2 == 0


def pit_sheet(backdrop: Backdrop | None, water: bool) -> str | None:
    if backdrop is None:
        return None
    return (backdrop.water_pit or backdrop.pit) if water else backdrop.pit


def floor_backdrop(floor_name: str | None, stage_type: int) -> Backdrop | None:
    if not floor_name:
        return None
    backdrop_id = _LATE_BACKDROP.get(floor_name) or _ALT_PATH_BACKDROP.get(floor_name.split(" ", 1)[0])
    if backdrop_id is None:
        backdrop_id = _CHAPTER_BACKDROP.get((floor_name.rsplit(" ", 1)[0], stage_type if stage_type in (0, 1, 2) else 0))
    return backdrop_table().get(backdrop_id)


# Home's rooms by layout subtype: Isaac's bedroom, hallways and the living room, Mom's bedroom, the closets (their own
# backdrop 52 is an animation; the special closet sheet stands in).
_HOME_BACKDROP = {0: 49, 1: 50, 3: 50, 2: 51, 10: 60, 11: 60}


DEFAULT_ROCKS = "basement"


def rock_sheet(backdrop: Backdrop | None) -> str | None:
    """The rock sheet a room is drawn with: its backdrop's, else the Basement's (None: no backdrop art at all)."""

    return None if backdrop is None else backdrop.rocks or DEFAULT_ROCKS


def room_backdrop(floor_name: str | None, stage_type: int, room_type: int | None, room_subtype: int) -> Backdrop | None:
    table = backdrop_table()
    options = []
    if floor_name == "Home":
        options.append(table.get(_HOME_BACKDROP.get(room_subtype, 49)))
    if room_type == SUPER_SECRET:
        options.append(table.get(room_subtype))
    options += [table.get(_ROOM_TYPE_BACKDROP.get(room_type)), floor_backdrop(floor_name, stage_type)]
    return next((b for b in options if b is not None and (BACKDROPS / b.sheet).exists()), None)


@lru_cache(maxsize=None)
def _sheet(name: str | None) -> Image.Image | None:
    if name is None:
        return None
    path = BACKDROPS / name
    if not path.exists():
        return None
    image = Image.open(path).convert("RGBA")
    # Fully transparent pixels are white in some sheets (the Dark Room has no walls at all): make them black, so a
    # room flattened onto RGB shows the dark void around the floor instead of a white frame.
    black = Image.new("RGBA", image.size, (0, 0, 0, 0))
    return Image.composite(image, black, image.getchannel("A").point(lambda a: 255 if a else 0))


def _tile(canvas: Image.Image, piece: Image.Image, box: tuple[int, int, int, int]) -> None:
    left, top, right, bottom = box
    for y in range(top, bottom, piece.height):
        for x in range(left, right, piece.width):
            canvas.paste(piece.crop((0, 0, min(piece.width, right - x), min(piece.height, bottom - y))), (x, y))


_MAX_QUADRANT_GAP, _MIN_QUADRANT_GAP = 24, 8


def _quadrant_gap(quadrant: Image.Image) -> tuple[int, int]:
    """Empty pixels a sheet leaves at the right and bottom of a quadrant (the Cathedral stops 12 px early).

    Only a clear strip counts: not a pixel or two, and not a quadrant that is mostly empty art (Downpour,
    Mausoleum B), whose art really does end there.
    """

    width, height = quadrant.size
    alpha = quadrant.getchannel("A")
    floor_rows = range(ART_WALL + FLOOR_EDGE, height)  # the walls' inner bevel reaches a few px past ART_WALL
    gap_x = 0
    while gap_x < _MAX_QUADRANT_GAP and all(alpha.getpixel((width - 1 - gap_x, y)) == 0 for y in floor_rows):
        gap_x += 1
    floor_columns = range(ART_WALL + FLOOR_EDGE, width - gap_x)
    gap_y = 0
    while gap_y < _MAX_QUADRANT_GAP and all(alpha.getpixel((x, height - 1 - gap_y)) == 0 for x in floor_columns):
        gap_y += 1
    return (gap_x if _MIN_QUADRANT_GAP <= gap_x < _MAX_QUADRANT_GAP else 0,
            gap_y if _MIN_QUADRANT_GAP <= gap_y < _MAX_QUADRANT_GAP else 0)


def _fill_quadrant_gap(quadrant: Image.Image) -> Image.Image:
    """Fill that strip with its reflection across the end of the art, so the walls have no notches."""

    width, height = quadrant.size
    gap_x, gap_y = _quadrant_gap(quadrant)
    if not gap_x and not gap_y:
        return quadrant
    pixels = quadrant.copy()
    data = pixels.load()
    end_x, end_y = width - gap_x, height - gap_y
    for y in range(height):
        for x in range(end_x, width):
            if data[x, y][3] == 0:
                data[x, y] = data[2 * end_x - 1 - x, y]
    for y in range(end_y, height):
        for x in range(width):
            if data[x, y][3] == 0:
                data[x, y] = data[x, 2 * end_y - 1 - y]
    return pixels


def _mirror_to(image: Image.Image, dx: int, dy: int) -> Image.Image:
    """Mirror a top-left piece into the corner (dx, dy)."""

    if dx > 0:
        image = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    if dy > 0:
        image = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    return image


def _with_mirror(piece: Image.Image, flip: Image.Transpose) -> Image.Image:
    horizontal = flip == Image.Transpose.FLIP_LEFT_RIGHT
    pair = Image.new("RGBA", (piece.width * 2, piece.height) if horizontal else (piece.width, piece.height * 2))
    pair.paste(piece, (0, 0))
    pair.paste(piece.transpose(flip), (piece.width, 0) if horizontal else (0, piece.height))
    return pair


_NARROW_VERTICAL = (0, 0, 130, 182)
_NARROW_HORIZONTAL = (0, 182, 338, 260)
_L_PIECE = (338, 182)
# The L floor is laid out for LBL (shape 11); other L shapes flip that layout.
_L_FLIPS = {9: Image.Transpose.FLIP_TOP_BOTTOM, 10: Image.Transpose.ROTATE_180, 11: None, 12: Image.Transpose.FLIP_LEFT_RIGHT}


def _shaped_floor(backdrop: Backdrop, shape: int, width: int, height: int) -> Image.Image | None:
    """Floor for L rooms (lfloor) and corridors (nfloor), or None for the ordinary quadrant floor."""

    cell, wall = ART_CELL, ART_WALL
    layer = Image.new("RGBA", (width, height))
    nearest = Image.Resampling.NEAREST
    if shape in _L_FLIPS and backdrop.l_floor:
        sheet = _sheet(backdrop.l_floor)
        if sheet is None:
            return None
        piece_w, piece_h = SECTION_W * cell, SECTION_H * cell
        pieces = [sheet.crop((i * _L_PIECE[0], 0, (i + 1) * _L_PIECE[0], _L_PIECE[1])).resize((piece_w, piece_h), nearest) for i in range(3)]
        l_floor = Image.new("RGBA", (2 * piece_w, 2 * piece_h))
        for piece, position in zip(pieces, ((0, 0), (piece_w, 0), (piece_w, piece_h))):
            l_floor.paste(piece, position)
        flip = _L_FLIPS[shape]
        layer.paste(l_floor if flip is None else l_floor.transpose(flip), (wall, wall))
        return layer
    if shape in (2, 3, 5, 7) and backdrop.narrow_floor:
        sheet = _sheet(backdrop.narrow_floor)
        if sheet is None:
            return None
        flip_x, flip_y = Image.Transpose.FLIP_LEFT_RIGHT, Image.Transpose.FLIP_TOP_BOTTOM
        if shape in (3, 5):  # vertical corridor, 5 tiles wide from stored x 4
            panel = sheet.crop(_NARROW_VERTICAL)
            unit = panel.height // SECTION_H
            x = wall + 4 * cell
            if shape == 3:
                layer.paste(panel.crop((0, 0, panel.width, 6 * unit)).resize((5 * cell, 6 * cell), nearest), (x, wall))
                closing = panel.crop((0, 0, panel.width, unit)).transpose(flip_y)
                layer.paste(closing.resize((5 * cell, cell), nearest), (x, wall + 6 * cell))
            else:
                full = panel.resize((5 * cell, SECTION_H * cell), nearest)
                layer.paste(full, (x, wall))
                layer.paste(full.transpose(flip_y), (x, wall + SECTION_H * cell))
        else:  # horizontal corridor, 3 tiles tall from stored y 2
            strip = sheet.crop(_NARROW_HORIZONTAL)
            unit = strip.width // SECTION_W
            y = wall + 2 * cell
            if shape == 2:
                layer.paste(strip.crop((0, 0, 12 * unit, strip.height)).resize((12 * cell, 3 * cell), nearest), (wall, y))
                closing = strip.crop((0, 0, unit, strip.height)).transpose(flip_x)
                layer.paste(closing.resize((cell, 3 * cell), nearest), (wall + 12 * cell, y))
            else:
                full = strip.resize((SECTION_W * cell, 3 * cell), nearest)
                layer.paste(full, (wall, y))
                layer.paste(full.transpose(flip_x), (wall + SECTION_W * cell, y))
        return layer
    return None


@lru_cache(maxsize=None)
def _quadrant(sheet_name: str, index: int) -> Image.Image:
    sheet = _sheet(sheet_name)
    x, y = (index % 2) * QUADRANT[0], (index // 2) * QUADRANT[1]
    return _fill_quadrant_gap(sheet.crop((x, y, x + QUADRANT[0], y + QUADRANT[1])))


@lru_cache(maxsize=None)
def _floor_art(sheet_name: str, index: int) -> Image.Image:
    """A quadrant's own floor art (6.5 x 3.5 cells of the sheet), without the strip a sheet may leave empty.

    The piece is stretched over half the room, so that strip must be dropped rather than filled by reflection:
    reflecting it doubled the middle of the Cathedral's floor pattern.
    """

    sheet = _sheet(sheet_name)
    x, y = (index % 2) * QUADRANT[0], (index // 2) * QUADRANT[1]
    raw = sheet.crop((x, y, x + QUADRANT[0], y + QUADRANT[1]))
    gap_x, gap_y = _quadrant_gap(raw)
    return raw.crop((ART_WALL + FLOOR_EDGE, ART_WALL + FLOOR_EDGE, QUADRANT[0] - gap_x, QUADRANT[1] - gap_y))


def compose_backdrop(backdrop: Backdrop, grid_width: int, grid_height: int, floor: set[tuple[int, int]], shape: int | None,
                     variant_seed: int, room_type: int | None, room_subtype: int) -> Image.Image | None:
    """Walls and floor at art scale, following the edges of ``floor`` (bordered grid cells)."""

    sheet = _sheet(backdrop.sheet)
    if sheet is None:
        return None
    wall, cell = ART_WALL, ART_CELL
    quadrants = max(1, (sheet.width // QUADRANT[0]) * (sheet.height // QUADRANT[1]))

    def quadrant(index: int) -> Image.Image:
        return _quadrant(backdrop.sheet, index)

    width = (grid_width - 2) * cell + 2 * wall
    height = (grid_height - 2) * cell + 2 * wall
    rng = random.Random(variant_seed)
    wall_count = min(backdrop.wall_variants, quadrants)
    if room_type == SHOP:
        options = _SHOP_WALLS.get(max(room_subtype, 0), _SHOP_WALLS_RICH)
        wall_index = rng.choice([i for i in options if i < quadrants] or [0])
    elif wall_count > 1 and rng.random() < 0.35:
        wall_index = rng.randrange(1, wall_count)
    else:
        wall_index = 0
    walls = quadrant(wall_index)
    corner = walls.crop((0, 0, wall, wall))
    top_strip = walls.crop((wall, 0, QUADRANT[0], wall))
    left_strip = walls.crop((0, wall, wall, QUADRANT[1])).resize((wall, SECTION_H * cell // 2), Image.Resampling.NEAREST)
    horizontal = Image.new("RGBA", (width, wall))
    _tile(horizontal, _with_mirror(top_strip, Image.Transpose.FLIP_LEFT_RIGHT), (wall, 0, width, wall))
    vertical = Image.new("RGBA", (wall, height))
    _tile(vertical, _with_mirror(left_strip, Image.Transpose.FLIP_TOP_BOTTOM), (0, wall, wall, height))
    sides = {"top": horizontal, "bottom": horizontal.transpose(Image.Transpose.FLIP_TOP_BOTTOM),
             "left": vertical, "right": vertical.transpose(Image.Transpose.FLIP_LEFT_RIGHT)}

    out = Image.new("RGBA", (width, height), (0, 0, 0, 255))
    floor_layer = _shaped_floor(backdrop, int(shape) if shape is not None else 1, width, height)
    if floor_layer is None:
        floor_layer = Image.new("RGBA", (width, height))
        floor_count = min(backdrop.floor_variants, quadrants)
        edge = FLOOR_EDGE
        # A quadrant's floor art is half a room: 6.5 x 3.5 cells of the sheet's 26 px each. The room is drawn at
        # ART_CELL, so each piece is stretched to that and the four around the room's middle are mirrored into each
        # other, which is what makes a Cathedral floor one centred pattern instead of two half ones meeting.
        piece_w, piece_h = SECTION_W * cell // 2, SECTION_H * cell // 2
        for row, y in enumerate(range(wall, height - wall, piece_h)):
            for column, x in enumerate(range(wall, width - wall, piece_w)):
                piece = _floor_art(backdrop.sheet, rng.randrange(floor_count))
                piece = piece.resize((piece_w, piece_h), Image.Resampling.NEAREST)
                floor_layer.paste(_mirror_to(piece, column % 2, row % 2), (x, y))
        first = quadrant(0)
        inner_w, inner_h = width - 2 * wall, height - 2 * wall
        top_band = Image.new("RGBA", (inner_w, edge))
        _tile(top_band, _with_mirror(first.crop((wall + edge, wall, QUADRANT[0], wall + edge)), Image.Transpose.FLIP_LEFT_RIGHT), (0, 0, inner_w, edge))
        left_band = Image.new("RGBA", (edge, inner_h))
        _tile(left_band, _with_mirror(first.crop((wall, wall + edge, wall + edge, QUADRANT[1])), Image.Transpose.FLIP_TOP_BOTTOM), (0, 0, edge, inner_h))
        floor_layer.paste(top_band, (wall, wall))
        floor_layer.paste(top_band.transpose(Image.Transpose.FLIP_TOP_BOTTOM), (wall, height - wall - edge))
        floor_layer.paste(left_band, (wall, wall))
        floor_layer.paste(left_band.transpose(Image.Transpose.FLIP_LEFT_RIGHT), (width - wall - edge, wall))
        edge_corner = first.crop((wall, wall, wall + edge, wall + edge))
        for dx, dy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
            floor_layer.paste(_mirror_to(edge_corner, dx, dy), (wall if dx < 0 else width - wall - edge, wall if dy < 0 else height - wall - edge))

    def origin(gx: int, gy: int) -> tuple[int, int]:
        return wall + (gx - 1) * cell, wall + (gy - 1) * cell

    for gx, gy in floor:
        x, y = origin(gx, gy)
        out.paste(floor_layer.crop((x, y, x + cell, y + cell)), (x, y))
    for gx, gy in floor:
        x, y = origin(gx, gy)
        if (gx, gy - 1) not in floor:
            out.alpha_composite(sides["top"].crop((x, 0, x + cell, wall)), (x, y - wall))
        if (gx, gy + 1) not in floor:
            out.alpha_composite(sides["bottom"].crop((x, 0, x + cell, wall)), (x, y + cell))
        if (gx - 1, gy) not in floor:
            out.alpha_composite(sides["left"].crop((0, y, wall, y + cell)), (x - wall, y))
        if (gx + 1, gy) not in floor:
            out.alpha_composite(sides["right"].crop((0, y, wall, y + cell)), (x + cell, y))

    # Outer corners use the quadrant corner; the inner corner of an L uses the sheet's top-right piece.
    inner_corner = sheet.crop((sheet.width - wall, 0, sheet.width, wall)) if sheet.width >= 520 else None
    for gx, gy in floor:
        x, y = origin(gx, gy)
        for dx, dy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
            along_x, along_y = (gx + dx, gy) in floor, (gx, gy + dy) in floor
            position = (x - wall if dx < 0 else x + cell, y - wall if dy < 0 else y + cell)
            if not along_x and not along_y:
                out.alpha_composite(_mirror_to(corner, dx, dy), position)
            elif along_x and along_y and (gx + dx, gy + dy) not in floor and inner_corner is not None:
                out.alpha_composite(_mirror_to(inner_corner, dx, dy), position)
    return out


# --- doors -----------------------------------------------------------------------

_FRAME_INSET = 0  # door frames end exactly at the floor
_HOLE_INSET = 20  # a hole in the wall is centred ~20 art px into the wall
SECRET_DOOR_TYPES = {7, 8}
_SPECIAL_DOORS = {
    5: "door_10_bossroomdoor", 4: "door_02_treasureroomdoor", 2: "door_00_shopdoor", 10: "door_04_selfsacrificeroomdoor",
    13: "door_00_sacrificeroomdoor", 12: "door_13_librarydoor", 21: "door_00_diceroomdoor", 24: "door_00x_planetariumdoor",
    20: "door_02b_chestroomdoor", 29: "door_00_reddoor", 9: "door_05_arcaderoomdoor", 11: "door_03_ambushroomdoor",
    17: "door_09_bossambushroomdoor",
}
# Not room types: doors that lead out of the floor instead of to a neighbour. Mega Satan's big golden door is in the
# Dark Room / Chest start room (map_image.floor_markers); the mirror and the mineshaft entrance stand on a door slot
# the room file marks with 970.2 and leaves shut (see room_image.door_openings).
MEGA_SATAN_DOOR, MIRROR_DOOR, MINESHAFT_DOOR = 1000, 1001, 1002
_SPECIAL_DOORS[MEGA_SATAN_DOOR] = "door_24_megasatandoor"
_SPECIAL_DOORS[MIRROR_DOOR] = "door_downpour_mirror"
_SPECIAL_DOORS[MINESHAFT_DOOR] = "door_mines_mineshaft_dark"
# Doors shown in another animation than "Opened": Mega Satan's stays shut, with the key drawn on it, until the key
# pieces open it.
_DOOR_ANIMATION = {"door_24_megasatandoor": "Closed"}


def door_kind(own_type: int, neighbour_type: int) -> int:
    """Which room type decides the door sprite: a secret side first, then any special side."""

    for candidate in (neighbour_type, own_type):
        if candidate in SECRET_DOOR_TYPES:
            return candidate
    for candidate in (neighbour_type, own_type):
        if candidate in _SPECIAL_DOORS:
            return candidate
    return 1


def _door_available(name: str | None) -> bool:
    return bool(name) and ((DOORS / f"{name}.png").exists() or (DOORS / f"{name}.composite.png").exists())


def door_sprite_name(kind: int, backdrops: tuple[Backdrop | None, ...]) -> str:
    if kind in SECRET_DOOR_TYPES:
        return next((b.hole_in_wall for b in backdrops if b is not None and _door_available(b.hole_in_wall)), "door_08_holeinwall")
    if _door_available(_SPECIAL_DOORS.get(kind)):
        return _SPECIAL_DOORS[kind]
    return next((b.door for b in backdrops if b is not None and _door_available(b.door)), "door_01_normaldoor")


@lru_cache(maxsize=None)
def door_sprite(name: str, glow: bool = True) -> tuple[Image.Image, tuple[int, int]] | None:
    """The open door for a top wall and its pivot (the point placed at the door position).

    ``glow=False`` leaves out the "Key" layer, which on the boss door is the red light cast outside the boss room."""

    composite = DOORS / f"{name}.composite.png"
    if composite.exists():  # ready-made images: pivot 6 px above the bottom, like a normal door frame
        image = Image.open(composite).convert("RGBA")
        return image, (image.width // 2, image.height - 6)
    png = DOORS / f"{name}.png"
    if not png.exists():
        png = DOORS / "door_01_normaldoor.png"
    anm2 = DOORS / f"{png.stem}.anm2"
    if not anm2.exists():
        anm2 = DOORS / ("door_08_holeinwall.anm2" if png.stem.startswith("door_08_holeinwall") else "door_01_normaldoor.anm2")
    if not (png.exists() and anm2.exists()):
        return None
    sheet = Image.open(png).convert("RGBA")
    root = ElementTree.parse(anm2).getroot()
    animations = root.find("./Animations")
    chosen = None
    if animations is not None:
        by_name = {a.attrib.get("Name"): a for a in animations.findall("Animation")}
        # The first of "Opened" / the default animation that has content, else the first animation.
        preferred = (by_name.get(_DOOR_ANIMATION.get(png.stem, "Opened")), by_name.get("Opened"),
                     by_name.get(animations.attrib.get("DefaultAnimation")))
        chosen = next((node for node in preferred if node is not None and len(node)), animations.find("Animation"))
    layer_names = {layer.attrib.get("Id"): layer.attrib.get("Name") for layer in root.findall("./Content/Layers/Layer")}
    pieces = []
    for track in chosen.findall("./LayerAnimations/LayerAnimation") if chosen is not None else ():
        frame = track.find("Frame")
        if track.attrib.get("Visible", "true") != "true" or frame is None or frame.attrib.get("Visible", "true") != "true":
            continue
        if not glow and layer_names.get(track.attrib.get("LayerId")) == "Key":
            continue
        v = {k: int(float(x)) for k, x in frame.attrib.items() if k in ("XCrop", "YCrop", "Width", "Height", "XPosition", "YPosition", "XPivot", "YPivot")}
        if v.get("Width", 0) <= 0 or v.get("Height", 0) <= 0:
            continue
        crop = sheet.crop((v["XCrop"], v["YCrop"], v["XCrop"] + v["Width"], v["YCrop"] + v["Height"]))
        # Layers may be stretched around their pivot (the boss door's red opening is 130% wide).
        scale_x = float(frame.attrib.get("XScale", 100)) / 100
        scale_y = float(frame.attrib.get("YScale", 100)) / 100
        if (scale_x, scale_y) != (1.0, 1.0):
            crop = crop.resize((max(1, round(crop.width * scale_x)), max(1, round(crop.height * scale_y))), Image.NEAREST)
        pieces.append((crop, v.get("XPosition", 0) - round(v.get("XPivot", 0) * scale_x),
                       v.get("YPosition", 0) - round(v.get("YPivot", 0) * scale_y)))
    if not pieces:
        return None
    min_x = min(left for _, left, _ in pieces)
    min_y = min(top for _, _, top in pieces)
    image = Image.new("RGBA", (max(l + c.width for c, l, _ in pieces) - min_x, max(t + c.height for c, _, t in pieces) - min_y))
    for crop, left, top in pieces:
        image.alpha_composite(crop, (left - min_x, top - min_y))
    return image, (-min_x, -min_y)


def draw_doors(canvas: Image.Image, doors, backdrops: tuple[Backdrop | None, ...], room_type: int | None = None) -> None:
    """Paste open doors onto an art-scale backdrop; ``doors`` are (grid_x, grid_y, direction, kind)."""

    cell, wall = ART_CELL, ART_WALL
    for gx, gy, direction, kind in doors:
        name = door_sprite_name(kind, backdrops)
        # The boss door lights up the room in front of it, not the boss room itself.
        loaded = door_sprite(name, glow=not (kind == 5 and room_type == 5))
        if loaded is None:
            continue
        inset = _HOLE_INSET if name.startswith("door_08_holeinwall") else _FRAME_INSET
        sprite, (px, py) = loaded
        w, h = sprite.size
        dx, dy = DIRECTION_OFFSETS[direction]
        x0, y0 = wall + (gx - dx - 1) * cell, wall + (gy - dy - 1) * cell
        cx, cy = x0 + cell // 2, y0 + cell // 2
        if direction == 1:
            placed, pivot, anchor = sprite, (px, py), (cx, y0 - inset)
        elif direction == 3:
            placed, pivot, anchor = sprite.transpose(Image.Transpose.ROTATE_180), (w - px, h - py), (cx, y0 + cell + inset)
        elif direction == 0:
            placed, pivot, anchor = sprite.transpose(Image.Transpose.ROTATE_90), (py, w - px), (x0 - inset, cy)
        else:
            placed, pivot, anchor = sprite.transpose(Image.Transpose.ROTATE_270), (h - py, px), (x0 + cell + inset, cy)
        left, top = anchor[0] - pivot[0], anchor[1] - pivot[1]
        crop_x, crop_y = max(0, -left), max(0, -top)
        if crop_x or crop_y:
            placed = placed.crop((crop_x, crop_y, placed.width, placed.height))
        canvas.alpha_composite(placed, (left + crop_x, top + crop_y))
