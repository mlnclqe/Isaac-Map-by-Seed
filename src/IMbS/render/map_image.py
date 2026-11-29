"""The floor map: rooms as coloured shapes, door links between them and a room-type icon."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from math import floor
from pathlib import Path
from typing import Collection, Mapping, Protocol, Sequence

from PIL import Image, ImageDraw, ImageFont

from ..contents.spawns import DICE_ROOM, dice_floor_face
from ..generation.grid import GRID_HEIGHT, GRID_WIDTH, door_cell, door_target
from . import backdrops as bd
from .minimap_icons import ICON_BY_ROOM_TYPE

BACKGROUND = "#000000"
GRID_DOT = "#2a2723"
ROOM_OUTLINE = "#0a0908"
LINK_OUTLINE = "#0a0908"
LINK_FILL = "#8b8174"
DEFAULT_ROOM_COLOR = "#82796d"
ROOM_COLORS = {
    1: DEFAULT_ROOM_COLOR, 2: "#9b7a36", 3: "#6c6863", 4: "#a59240", 5: "#8e3f3d", 6: "#9a514c", 7: "#77716b",
    8: "#59677a", 9: "#8b6a92", 10: "#8f4545", 11: "#9a5441", 12: "#6b7d58", 13: "#865d55", 14: "#714243",
    15: "#b1a77f", 17: "#9a514c", 18: "#75628f", 19: "#796b55", 20: "#7e6648", 21: "#66827d", 24: "#4f668d",
    25: "#627f89", 26: "#627f89", 29: "#a06278",
}
START_ROOM_KEY = "start"
_OUTLINE_GROW = 2  # px the room outline sticks out on each side
# Room-type keys that have no icon: all non-default types get at least a short text mark.
_ROOM_TYPE_KEYS = {3: "error", 16: "dungeon", 22: "black_market", 23: "greed_exit", 27: "secret_exit", 28: "blue", 30: "deathmatch"}
TEXT_MARKS = {
    "start": "СТАРТ", "shop": "$", "error": "ERR", "treasure": "T", "boss": "Boss", "miniboss": "MBoss", "secret": "?",
    "super_secret": "SS", "arcade": "Arc", "curse": "Curse", "challenge": "!", "library": "L", "sacrifice": "SA",
    "devil": "Devil", "angel": "Angel", "dungeon": "DNG", "boss_rush": "BRush", "isaacs": "I", "barren": "BA",
    "chest": "CH", "dice": "D6", "black_market": "BM", "greed_exit": "GE", "planetarium": "P", "teleporter": "TP",
    "teleporter_exit": "TX", "secret_exit": "SE", "blue": "BL", "ultra_secret": "US", "deathmatch": "DM",
}


class MapRoom(Protocol):
    index: int
    column: int
    line: int
    shape: int
    room_type: int
    doors: int

    @property
    def cells(self) -> tuple[tuple[int, int], ...]: ...


@dataclass(frozen=True)
class Box:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def center(self) -> tuple[float, float]:
        return (self.left + self.right) / 2, (self.top + self.bottom) / 2

    def contains(self, x: float, y: float) -> bool:
        return self.left <= x <= self.right and self.top <= y <= self.bottom


# A cell holds a whole room drawn as it is, and a room is wider than it is tall: 1070x686 px for a 1x1 one, so 1.56.
# A square cell would have squashed every room drawn into it.
ROOM_ASPECT = 1070 / 686
# A 1x1 room's floor in grid tiles; its room file is 15x9, the ring around it being the wall (bd.ART_WALL thick).
# Not generation.grid.GRID_WIDTH -- that is the floor's 13x13 map of cells, a different grid entirely.
ROOM_TILES_X, ROOM_TILES_Y = 13, 7
# The type icon sits in the middle of the top and right walls, not on the floor. The page places its own copy the
# same way, so the exported picture and the screen agree.
CORNER_ICON_INSET = bd.ART_WALL / (2 * (ROOM_TILES_Y * bd.ART_CELL + 2 * bd.ART_WALL))


@dataclass(frozen=True)
class MapGeometry:
    """Where each grid cell lands on the canvas; also used for mouse hit tests."""

    width: int
    height: int
    first_column: int
    last_column: int
    first_row: int
    last_row: int
    cell_width: int
    cell_height: int
    gap: int
    left: int
    top: int

    @property
    def cell(self) -> int:
        """The short side: what a badge or an icon on a room is sized against."""

        return min(self.cell_width, self.cell_height)

    def cell_box(self, column: int, row: int) -> Box:
        x = self.left + (column - self.first_column) * (self.cell_width + self.gap)
        y = self.top + (row - self.first_row) * (self.cell_height + self.gap)
        return Box(x, y, x + self.cell_width, y + self.cell_height)


MAP_MARGIN = 34
from ..paths import ASSETS

MARKS_DIR = ASSETS / "map_marks"


@dataclass(frozen=True)
class MapMarker:
    """Something on the map that is not a generated room: drawn as a picture in its cell, linked to ``link_from``."""

    cell: tuple[int, int]
    image: str  # file in assets/map_marks
    link_from: tuple[int, int] | None = None


def floor_markers(level_stage: int, rooms: Sequence[MapRoom]) -> tuple[MapMarker, ...]:
    """The Dark Room and the Chest keep the cell above the start room free: Mega Satan's door leads there."""

    if level_stage != 11 or not rooms:
        return ()
    start = rooms[0]
    if start.line < 1:
        return ()
    return (MapMarker((start.column, start.line - 1), "mega_satan.png", (start.column, start.line)),)


def room_badges(rooms: Sequence[MapRoom]) -> dict[int, str]:
    """A short mark in a room's corner: the pips of a Dice Room's floor slab."""

    badges = {}
    for room in rooms:
        if room.room_type == DICE_ROOM:
            face = dice_floor_face(getattr(room, "placement_seed", None))
            if face is not None:
                badges[room.index] = str(face)
    return badges


def _draw_badge(draw: ImageDraw.ImageDraw, room: MapRoom, geometry: MapGeometry, text: str) -> None:
    box = geometry.cell_box(*max(room.cells, key=lambda cell: (cell[0], -cell[1])))  # top-right cell
    radius = max(6, geometry.cell // 5)
    cx, cy = box.right - radius - 1, box.top + radius + 1
    draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill="#f4eadb", outline="#17130f", width=2)
    font = ImageFont.load_default(size=max(9, round(radius * 1.5)))
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
    draw.text((cx - (left + right) / 2, cy - (top + bottom) / 2), text, font=font, fill="#8e3f3d")


@lru_cache(maxsize=None)
def _mark_image(name: str) -> Image.Image | None:
    path = MARKS_DIR / name
    return Image.open(path).convert("RGBA") if path.is_file() else None


def map_bounds(rooms: Sequence[MapRoom], markers: Sequence[MapMarker] = ()) -> tuple[int, int, int, int]:
    """(first column, last column, first row, last row) of the cells the rooms (and markers) use."""

    cells = [cell for room in rooms for cell in room.cells] + [marker.cell for marker in markers]
    if not cells:
        raise ValueError("a map needs at least one room")
    return min(c for c, _ in cells), max(c for c, _ in cells), min(r for _, r in cells), max(r for _, r in cells)


def fit_map(rooms: Sequence[MapRoom], width: int, height: int, *, margin: int = MAP_MARGIN, max_cell: int = 58,
            markers: Sequence[MapMarker] = ()) -> MapGeometry:
    """Scale and centre the bounding box of the used cells; ``max_cell`` caps a cell's height."""

    first_column, last_column, first_row, last_row = map_bounds(rooms, markers)
    columns, rows = last_column - first_column + 1, last_row - first_row + 1
    # One unknown, the cell height: its width follows from ROOM_ASPECT and the gap is a share of it.
    share = 0.16
    by_height = max(1, height - 2 * margin) / (rows + (rows - 1) * share)
    by_width = max(1, width - 2 * margin) / (columns * ROOM_ASPECT + (columns - 1) * share)
    cell_height = max(4, min(max_cell, floor(min(by_height, by_width))))
    cell_width = max(4, round(cell_height * ROOM_ASPECT))
    gap = max(4, min(10, floor(cell_height * share)))
    used_width = columns * cell_width + (columns - 1) * gap
    used_height = rows * cell_height + (rows - 1) * gap
    return MapGeometry(width, height, first_column, last_column, first_row, last_row, cell_width, cell_height, gap,
                       (width - used_width) // 2, (height - used_height) // 2)


def icon_key(room: MapRoom, start_room: bool = True) -> str | None:
    """``start_room``: False where the first room is not the floor's start (the sprite catalogue's pages)."""

    if start_room and room.index == 0:
        return START_ROOM_KEY
    if room.room_type in ICON_BY_ROOM_TYPE:
        return ICON_BY_ROOM_TYPE[room.room_type][0]
    return _ROOM_TYPE_KEYS.get(room.room_type)


def door_links(rooms: Sequence[MapRoom], room_map: Sequence[int]) -> list[tuple[tuple[int, int], tuple[int, int]]]:
    """One (own cell, neighbour cell) segment per real door between two rooms."""

    links, seen = [], set()
    for room in rooms:
        for slot in range(8):
            if not room.doors & (1 << slot):
                continue
            own = door_cell(room.column, room.line, room.shape, slot)
            other = door_target(room.column, room.line, room.shape, slot)
            if not (0 <= other[0] < GRID_WIDTH and 0 <= other[1] < GRID_HEIGHT):
                continue
            other_room = room_map[other[1] * GRID_WIDTH + other[0]]
            if other_room < 0 or other_room == room.index:
                continue
            key = (min(room.index, other_room), max(room.index, other_room), tuple(sorted((own, other))))
            if key not in seen:
                seen.add(key)
                links.append((own, other))
    return links


def room_rects(room: MapRoom, geometry: MapGeometry, corner_cells: int = 3) -> list[tuple[int, int, int, int]]:
    """The room as filled pixel rectangles (inclusive): its cells, the gaps between them and inner corners.

    ``corner_cells``: how many of the four cells round a gap crossing the room must own to fill it; 4 keeps the
    inside corner of an L-shaped room square instead of a small bump."""

    cells = set(room.cells)
    rects = []
    for column, row in cells:
        box = geometry.cell_box(column, row)
        rects.append((box.left, box.top, box.right, box.bottom))
        if (column + 1, row) in cells:
            rects.append((box.right, box.top, geometry.cell_box(column + 1, row).left, box.bottom))
        if (column, row + 1) in cells:
            rects.append((box.left, box.bottom, box.right, geometry.cell_box(column, row + 1).top))
    columns = [c for c, _ in cells]
    rows = [r for _, r in cells]
    for column in range(min(columns), max(columns)):
        for row in range(min(rows), max(rows)):
            if len({(column, row), (column + 1, row), (column, row + 1), (column + 1, row + 1)} & cells) >= corner_cells:
                top_left, bottom_right = geometry.cell_box(column, row), geometry.cell_box(column + 1, row + 1)
                rects.append((top_left.right, top_left.bottom, bottom_right.left, bottom_right.top))
    return rects


def room_art_aspect(room: MapRoom, cell_width: int, cell_height: int, gap: int) -> float:
    """Width/height of the box a room's map tile fills, internal gaps included."""

    columns = len({column for column, _ in room.cells})
    rows = len({row for _, row in room.cells})
    return (columns * cell_width + (columns - 1) * gap) / (rows * cell_height + (rows - 1) * gap)


def _art_frame(room: MapRoom, geometry: MapGeometry):
    """(left, top, scale x, scale y, columns, rows, width, height) for a room's own drawing.

    The drawing fills the cells the room owns, gaps between them included. ``room_art_aspect`` lets the tile
    renderer widen the geometry without distorting the entities standing on it."""

    columns = sorted({column for column, _ in room.cells})
    rows = sorted({row for _, row in room.cells})
    boxes = [geometry.cell_box(*cell) for cell in room.cells]
    left, top = min(b.left for b in boxes), min(b.top for b in boxes)
    right, bottom = max(b.right for b in boxes), max(b.bottom for b in boxes)
    floor_w, floor_h = ROOM_TILES_X * bd.ART_CELL, ROOM_TILES_Y * bd.ART_CELL
    width, height = right - left, bottom - top
    scale_x = width / (floor_w * len(columns) + 2 * bd.ART_WALL)
    scale_y = height / (floor_h * len(rows) + 2 * bd.ART_WALL)
    return left, top, scale_x, scale_y, columns, rows, width, height


def room_art_box(room: MapRoom, geometry: MapGeometry) -> tuple[int, int, int, int]:
    """The rectangle a room's picture is drawn into (see ``_art_frame``)."""

    left, top, _, _, _, _, width, height = _art_frame(room, geometry)
    return round(left), round(top), round(left + width), round(top + height)


def room_art_rects(room: MapRoom, geometry: MapGeometry,
                   occupied: Collection[tuple[int, int]] = ()) -> list[tuple[int, int, int, int]]:
    """The rectangles the picture is shown through: one per cell, each with the wall on the sides that have no
    neighbouring cell. An L-shaped room is the case that shows why -- the walls standing in its notch belong to
    the room, and cutting the picture to the cells alone shaved them off. ``occupied`` is every room's cells: where
    the notch's missing cell is another room, its wall may enter the gap but never that room's cell."""

    left, top, scale_x, scale_y, columns, rows, _, _ = _art_frame(room, geometry)
    floor_w, floor_h = ROOM_TILES_X * bd.ART_CELL, ROOM_TILES_Y * bd.ART_CELL
    wall_x, wall_y = bd.ART_WALL * scale_x, bd.ART_WALL * scale_y
    owned = set(room.cells)
    taken = set(occupied)
    rects = []
    for column, row in sorted(owned):
        x0 = left + (bd.ART_WALL + floor_w * columns.index(column)) * scale_x
        y0 = top + (bd.ART_WALL + floor_h * rows.index(row)) * scale_y
        x1 = left + (bd.ART_WALL + floor_w * (columns.index(column) + 1)) * scale_x
        y1 = top + (bd.ART_WALL + floor_h * (rows.index(row) + 1)) * scale_y
        if (column - 1, row) not in owned:
            x0 -= wall_x
            if (column - 1, row) in taken:
                x0 = max(x0, geometry.cell_box(column - 1, row).right)
        if (column + 1, row) not in owned:
            x1 += wall_x
            if (column + 1, row) in taken:
                x1 = min(x1, geometry.cell_box(column + 1, row).left)
        if (column, row - 1) not in owned:
            y0 -= wall_y
            if (column, row - 1) in taken:
                y0 = max(y0, geometry.cell_box(column, row - 1).bottom)
        if (column, row + 1) not in owned:
            y1 += wall_y
            if (column, row + 1) in taken:
                y1 = min(y1, geometry.cell_box(column, row + 1).top)
        rects.append((round(x0), round(y0), round(x1), round(y1)))
    return rects


def room_center(room: MapRoom, geometry: MapGeometry) -> tuple[float, float]:
    """Centre of mass of the room shape, computed from its rectangles instead of its pixels."""

    rects = room_rects(room, geometry)
    edges = sorted({y for rect in rects for y in (rect[1], rect[3] + 1)})
    total = x_sum = y_sum = 0
    for start, end in zip(edges, edges[1:]):  # rows where the same rectangles are active
        spans: list[list[int]] = []
        for left, top, right, bottom in sorted(rects):
            if top <= start and bottom >= end - 1:
                if spans and left <= spans[-1][1] + 1:
                    spans[-1][1] = max(spans[-1][1], right)
                else:
                    spans.append([left, right])
        height = end - start
        for left, right in spans:
            count = (right - left + 1) * height
            total += count
            x_sum += (left + right) * (right - left + 1) // 2 * height
            y_sum += (start + end - 1) * height // 2 * (right - left + 1)
    if total == 0:
        raise ValueError("empty room")
    return x_sum / total, y_sum / total


def weighted_center(mask: Image.Image) -> tuple[float, float]:
    """Centre of mass of a greyscale/alpha mask."""

    bounds = mask.getbbox()
    if bounds is None:
        raise ValueError("empty mask")
    part = mask.crop(bounds).convert("L")
    width = part.width
    values = part.tobytes()
    total = sum(values)
    if total == 0:
        raise ValueError("transparent mask")
    x_sum = sum((i % width) * v for i, v in enumerate(values))
    y_sum = sum((i // width) * v for i, v in enumerate(values))
    return bounds[0] + x_sum / total, bounds[1] + y_sum / total


# The start room is marked «СТАРТ», so the font has to carry Cyrillic: Pillow's own default (Aileron) draws it as
# empty boxes. Windows always has the first of these; the last line is a Latin-only fallback that at least draws.
_MARK_FONTS = ("segoeui.ttf", "arial.ttf", "DejaVuSans.ttf")


@lru_cache(maxsize=8)
def _mark_font(size: int):
    for name in _MARK_FONTS:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def mark_size(cell: int) -> int:
    """The frame of a room-type icon on the plain map."""

    cap = max(28, round(28 * cell / 58))
    return max(16, min(cap, cell * 3 // 5))


def corner_mark_size(cell: int) -> int:
    """A smaller icon for a room's own picture: its visible half must fit inside the wall."""

    return max(16, mark_size(cell) * 3 // 5)


def corner_mark_center(room: MapRoom, geometry: MapGeometry,
                       occupied: Collection[tuple[int, int]] = ()) -> tuple[float, float]:
    """Where the type icon sits over a room drawn as itself: in the middle of its top-right walls."""

    cell = max(room.cells, key=lambda point: (point[0], -point[1]))
    box = geometry.cell_box(*cell)
    overlap = max(0, -geometry.gap)
    right = box.right - (overlap if (cell[0] + 1, cell[1]) in occupied else 0)
    top = box.top + (overlap if (cell[0], cell[1] - 1) in occupied else 0)
    return right - geometry.cell * CORNER_ICON_INSET, top + geometry.cell * CORNER_ICON_INSET


def _draw_room_mark(image: Image.Image, draw: ImageDraw.ImageDraw, room: MapRoom, geometry: MapGeometry,
                    icons: Mapping[str, Image.Image], sprites: dict[tuple[str, int], tuple[Image.Image, tuple[float, float]]],
                    *, corner: bool = False, occupied: Collection[tuple[int, int]] = (),
                    start_mark: str = TEXT_MARKS["start"]) -> None:
    """``corner``: the room is drawn as it is, so the icon goes in its top-right corner, not over the middle."""

    key = icon_key(room)
    if key is None:
        return
    if corner:
        center = corner_mark_center(room, geometry, occupied)
    else:
        center = room_center(room, geometry)
    size = corner_mark_size(geometry.cell) if corner else mark_size(geometry.cell)
    icon = icons.get(key)
    if icon is not None:
        sprite_key = (key, size)
        if sprite_key not in sprites:  # the same icon serves every room of its type, so scale it once per map
            sprite = icon.convert("RGBA").resize((size,) * 2, Image.Resampling.NEAREST)
            bounds = sprite.getbbox() if corner else None
            if bounds is not None:
                visible = ((bounds[0] + bounds[2] - 1) / 2, (bounds[1] + bounds[3] - 1) / 2)
            else:
                try:
                    visible = weighted_center(sprite.getchannel("A"))
                except ValueError:
                    visible = ((sprite.width - 1) / 2, (sprite.height - 1) / 2)
            sprites[sprite_key] = (sprite, visible)
        sprite, visible = sprites[sprite_key]
        image.alpha_composite(sprite, (round(center[0] - visible[0]), round(center[1] - visible[1])))
        return
    text = start_mark if key == "start" else TEXT_MARKS[key]
    # Over a room's own picture the text stands in for an icon, so it is sized like one; on the plain map it keeps
    # its own small size.
    font = _mark_font(max(10, round(size * 0.45)) if corner else max(10, min(18, geometry.cell // 3)))
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font, stroke_width=1)
    draw.text((center[0] - (left + right) / 2, center[1] - (top + bottom) / 2), text, font=font,
              fill="#f4eadb", stroke_width=1, stroke_fill="#17130f")


def _draw_marker(image: Image.Image, marker: MapMarker, geometry: MapGeometry) -> None:
    picture = _mark_image(marker.image)
    if picture is None:
        return
    box = geometry.cell_box(*marker.cell)
    # Wider than a room cell, like the boss it stands for, but kept inside the cell's row.
    width = max(16, round(geometry.cell * 1.25))
    height = max(8, round(picture.height * width / picture.width))
    sprite = picture.resize((width, height), Image.Resampling.LANCZOS)
    center = box.center
    image.alpha_composite(sprite, (round(center[0] - width / 2), round(center[1] - height / 2)))


def _paste_room(image: Image.Image, box: tuple[int, int, int, int],
                rects: Sequence[tuple[int, int, int, int]], picture: Image.Image) -> None:
    """The room's own drawing, stretched over ``box`` and cut to ``rects`` (room_art_rects)."""

    left, top, right, bottom = box
    size = (max(1, right - left + 1), max(1, bottom - top + 1))
    mask = Image.new("L", size, 0)
    cut = ImageDraw.Draw(mask)
    for x0, y0, x1, y1 in rects:
        cut.rectangle((x0 - left, y0 - top, x1 - left, y1 - top), fill=255)
    image.paste(picture.convert("RGB").resize(size, Image.Resampling.NEAREST), (left, top), mask)


def draw_map(rooms: Sequence[MapRoom], room_map: Sequence[int], width: int, height: int,
             icons: Mapping[str, Image.Image] | None = None, *, max_cell: int = 58,
             markers: Sequence[MapMarker] = (),
             room_pictures: Mapping[int, Image.Image] | None = None,
             start_mark: str = TEXT_MARKS["start"]) -> tuple[Image.Image, MapGeometry]:
    """``max_cell``: the largest room size in px; raise it to zoom in, the image size follows.

    ``room_pictures``: room index -> the room drawn as it is. With them the map is the floor itself, the type colour
    only an outline round each room and its icon a mark in the corner -- what the app's own map shows."""

    width, height = max(320, width), max(240, height)
    geometry = fit_map(rooms, width, height, max_cell=max_cell, markers=markers)
    image = Image.new("RGBA", (width, height), BACKGROUND)
    draw = ImageDraw.Draw(image)
    for column in range(geometry.first_column, geometry.last_column + 1):
        for row in range(geometry.first_row, geometry.last_row + 1):
            draw.point(geometry.cell_box(column, row).center, fill=GRID_DOT)

    thick = max(5, geometry.cell // 7)
    for own, other in door_links(rooms, room_map):
        segment = (geometry.cell_box(*own).center, geometry.cell_box(*other).center)
        draw.line(segment, fill=LINK_OUTLINE, width=thick)
        draw.line(segment, fill=LINK_FILL, width=max(2, thick - 4))
    for marker in markers:
        if marker.link_from is not None:
            segment = (geometry.cell_box(*marker.link_from).center, geometry.cell_box(*marker.cell).center)
            draw.line(segment, fill=LINK_OUTLINE, width=thick)
            draw.line(segment, fill=LINK_FILL, width=max(2, thick - 4))

    occupied = {cell for room in rooms for cell in room.cells}
    for room in rooms:
        color = ROOM_COLORS.get(room.room_type, DEFAULT_ROOM_COLOR)
        picture = (room_pictures or {}).get(room.index)
        # A picture is shown through the shape of the drawing itself (walls and all); without one the room is its
        # cells. The outline is that shape grown by 2 px on every side -- what a 5x5 max filter used to give.
        rects = (room_art_rects(room, geometry, occupied) if picture is not None
                 else room_rects(room, geometry))
        for x0, y0, x1, y1 in rects:
            draw.rectangle((x0 - _OUTLINE_GROW, y0 - _OUTLINE_GROW, x1 + _OUTLINE_GROW, y1 + _OUTLINE_GROW),
                           fill=color if picture is not None else ROOM_OUTLINE)
        if picture is None:
            for rect in rects:
                draw.rectangle(rect, fill=color)
        else:
            _paste_room(image, room_art_box(room, geometry), rects, picture)

    draw = ImageDraw.Draw(image)
    sprites: dict[tuple[str, int], tuple[Image.Image, tuple[float, float]]] = {}
    occupied = {cell for room in rooms for cell in room.cells}
    for room in rooms:
        _draw_room_mark(image, draw, room, geometry, icons or {}, sprites,
                        corner=room.index in (room_pictures or {}), occupied=occupied, start_mark=start_mark)
    badges = room_badges(rooms)
    for room in rooms:
        if room.index in badges:
            _draw_badge(draw, room, geometry, badges[room.index])
    for marker in markers:
        _draw_marker(image, marker, geometry)
    return image, geometry


def room_at(rooms: Sequence[MapRoom], geometry: MapGeometry, x: float, y: float) -> MapRoom | None:
    for room in reversed(rooms):
        if any(geometry.cell_box(*cell).contains(x, y) for cell in room.cells):
            return room
    return None
