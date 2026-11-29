"""The 13x13 level grid: room shapes, the cells they cover and their door slots.

Door slots: 0 left, 1 up, 2 right, 3 down, 4 left-lower, 5 up-right, 6 right-lower,
7 down-right (the second door on each side of a big room).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

GRID_WIDTH = 13
GRID_HEIGHT = 13
NO_POSITION = (-1, -1)

# Directions (door slot & 3): left, up, right, down.
DIRECTION_OFFSETS = ((-1, 0), (0, -1), (1, 0), (0, 1))


class RoomShape(IntEnum):
    """Names match the game's Lua ``RoomShape`` enum."""

    NULL = 0
    ROOMSHAPE_1x1 = 1
    ROOMSHAPE_IH = 2  # 1x1 narrow horizontal corridor
    ROOMSHAPE_IV = 3  # 1x1 narrow vertical corridor
    ROOMSHAPE_1x2 = 4  # tall
    ROOMSHAPE_IIV = 5  # tall narrow corridor
    ROOMSHAPE_2x1 = 6  # wide
    ROOMSHAPE_IIH = 7  # wide narrow corridor
    ROOMSHAPE_2x2 = 8
    ROOMSHAPE_LTL = 9  # 2x2 missing the top-left cell
    ROOMSHAPE_LTR = 10
    ROOMSHAPE_LBL = 11
    ROOMSHAPE_LBR = 12


_SIZE = {1: (1, 1), 2: (1, 1), 3: (1, 1), 4: (1, 2), 5: (1, 2), 6: (2, 1), 7: (2, 1),
         8: (2, 2), 9: (2, 2), 10: (2, 2), 11: (2, 2), 12: (2, 2)}

_CELLS = {
    1: ((0, 0),), 2: ((0, 0),), 3: ((0, 0),),
    4: ((0, 0), (0, 1)), 5: ((0, 0), (0, 1)),
    6: ((0, 0), (1, 0)), 7: ((0, 0), (1, 0)),
    8: ((0, 0), (1, 0), (0, 1), (1, 1)),
    9: ((1, 0), (0, 1), (1, 1)),
    10: ((0, 0), (0, 1), (1, 1)),
    11: ((0, 0), (1, 0), (1, 1)),
    12: ((0, 0), (1, 0), (0, 1)),
}

# Cell of the room a door slot belongs to, relative to the anchor (LevelGenerator 0x5AF3F0).
_O, _R, _D, _RD = (0, 0), (1, 0), (0, 1), (1, 1)
_DOOR_CELL = {
    1: (_O,) * 8, 2: (_O,) * 8, 3: (_O,) * 8,
    4: (_O, _O, _O, _D, _D, _O, _D, _O), 5: (_O, _O, _O, _D, _D, _O, _D, _O),
    6: (_O, _O, _R, _O, _O, _R, _O, _R), 7: (_O, _O, _R, _O, _O, _R, _O, _R),
    8: (_O, _O, _R, _D, _D, _R, _RD, _RD),
    9: (_R, _D, _R, _D, _D, _R, _RD, _RD),
    10: (_O, _O, _O, _D, _D, _RD, _RD, _RD),
    11: (_O, _O, _R, _O, _RD, _R, _RD, _RD),
    12: (_O, _O, _R, _D, _D, _R, _D, _R),
}

# Cell a door leads to, relative to the anchor (0x5AF620). Rectangles use the
# room's size; the four L shapes have their own tables.
_L_DOOR_TARGET = {
    9: ((0, 0), (0, 0), (2, 0), (0, 2), (-1, 1), (1, -1), (2, 1), (1, 2)),
    10: ((-1, 0), (0, -1), (1, 0), (0, 2), (-1, 1), (1, 0), (2, 1), (1, 2)),
    11: ((-1, 0), (0, -1), (2, 0), (0, 1), (0, 1), (1, -1), (2, 1), (1, 2)),
    12: ((-1, 0), (0, -1), (2, 0), (0, 2), (-1, 1), (1, -1), (1, 1), (1, 1)),
}


def _shape(shape: int) -> int:
    value = int(shape)
    if not 1 <= value <= 12:
        raise ValueError("room shape must be in 1..12")
    return value


def _slot(slot: int) -> int:
    if isinstance(slot, bool) or not isinstance(slot, int):
        raise TypeError("door slot must be an integer")
    if not 0 <= slot <= 7:
        raise ValueError("door slot must be in 0..7")
    return slot


def in_grid(position: tuple[int, int]) -> bool:
    return 0 <= position[0] < GRID_WIDTH and 0 <= position[1] < GRID_HEIGHT


def grid_index(position: tuple[int, int]) -> int:
    """Row-major index, or -1 outside the grid."""

    x, y = position
    return y * GRID_WIDTH + x if 0 <= x < GRID_WIDTH and 0 <= y < GRID_HEIGHT else -1


def room_cells(column: int, line: int, shape: int) -> tuple[tuple[int, int], ...]:
    return tuple((column + dx, line + dy) for dx, dy in _CELLS[_shape(shape)])


def _has_door_slot(shape: int, slot: int, ignore_narrow: bool) -> bool:
    """``LevelGenerator::has_shape_slot``, tabulated below.

    One-cell-high rooms lack the lower side doors, one-cell-wide rooms lack the
    right-hand top/bottom doors, and corridors only open along their length.
    """

    width, height = _SIZE[shape]
    if (height == 1 and slot in (4, 6)) or (width == 1 and slot in (5, 7)):
        return False
    if not ignore_narrow:
        if shape in (RoomShape.ROOMSHAPE_IV, RoomShape.ROOMSHAPE_IIV) and slot % 2 == 0:
            return False
        if shape in (RoomShape.ROOMSHAPE_IH, RoomShape.ROOMSHAPE_IIH) and slot % 2 == 1:
            return False
    return True


def _target_offset(shape: int, slot: int, ignore_narrow: bool) -> tuple[int, int] | None:
    if not _has_door_slot(shape, slot, ignore_narrow):
        return None
    if shape in _L_DOOR_TARGET:
        return _L_DOOR_TARGET[shape][slot]
    width, height = _SIZE[shape]
    return ((-1, 0), (0, -1), (width, 0), (0, height), (-1, 1), (1, -1), (width, 1), (1, height))[slot]


# Both answers depend on nothing but the shape and the slot, and the generator asks for them hundreds of thousands
# of times per floor (door_target alone was the second most expensive function in it), so they are worked out once.
_HAS_SLOT = {(shape, slot, narrow): _has_door_slot(shape, slot, narrow)
             for shape in _SIZE for slot in range(8) for narrow in (False, True)}
_TARGET_OFFSET = {key: _target_offset(*key) for key in _HAS_SLOT}


def has_door_slot(shape: int, slot: int, *, ignore_narrow: bool = False) -> bool:
    """Whether the shape has this door (``LevelGenerator::has_shape_slot``)."""

    return _HAS_SLOT[_shape(shape), _slot(slot), ignore_narrow]


def door_cell(column: int, line: int, shape: int, slot: int) -> tuple[int, int]:
    """The room's own cell that holds the door, or ``NO_POSITION``."""

    shape, slot = _shape(shape), _slot(slot)
    if not _HAS_SLOT[shape, slot, False]:
        return NO_POSITION
    dx, dy = _DOOR_CELL[shape][slot]
    return column + dx, line + dy


def door_target(column: int, line: int, shape: int, slot: int, *, ignore_narrow: bool = False) -> tuple[int, int]:
    """The neighbouring cell the door opens into, or ``NO_POSITION``."""

    offset = _TARGET_OFFSET[_shape(shape), _slot(slot), ignore_narrow]
    if offset is None:
        return NO_POSITION
    return column + offset[0], line + offset[1]


SECTION_W, SECTION_H = 13, 7  # layout cells inside one map square; the walls around them make a 15x9 room file


def layout_floor_cells(grid_width: int, grid_height: int, shape: int | None) -> set[tuple[int, int]]:
    """Walkable cells of a room file's grid (the walls sit at 0 and width - 1)."""

    cells = {(x, y) for x in range(1, grid_width - 1) for y in range(1, grid_height - 1)}
    if shape is None:
        return cells
    shape = RoomShape(_shape(shape))
    if shape in (RoomShape.ROOMSHAPE_IV, RoomShape.ROOMSHAPE_IIV):
        cells = {(x, y) for x, y in cells if 5 <= x <= 9}
    elif shape in (RoomShape.ROOMSHAPE_IH, RoomShape.ROOMSHAPE_IIH):
        cells = {(x, y) for x, y in cells if 3 <= y <= 5}
    sections = set(room_cells(0, 0, shape))
    if len(sections) == 3:  # L shapes lose one 13x7 section
        cells = {(x, y) for x, y in cells if ((x - 1) // SECTION_W, (y - 1) // SECTION_H) in sections}
    return cells


def open_door_cells(column: int, line: int, shape: int, doors: int, layout) -> frozenset[tuple[int, int]]:
    """Which of the layout's doors this placed room really has, as cells of the room file's grid.

    A room file may hold doors the floor gives no neighbour to -- 703 of 1055 generated rooms do -- and the game
    only opens the ones in the room's own door mask.
    """

    floor = layout_floor_cells(layout.grid_width, layout.grid_height, shape)
    found = []
    for door in layout.doors:
        if not door.exists:
            continue
        for dx, dy in DIRECTION_OFFSETS:
            inside = (door.grid_x - dx, door.grid_y - dy)
            if inside in floor:
                break
        else:
            continue
        target = (column + (inside[0] - 1) // SECTION_W + dx, line + (inside[1] - 1) // SECTION_H + dy)
        if any(doors & (1 << slot) and door_target(column, line, shape, slot) == target for slot in range(8)):
            found.append((door.grid_x, door.grid_y))
    return frozenset(found)


@dataclass(frozen=True)
class BigRoomOption:
    """A non-1x1 room that could be placed through a door, kept if RandomInt(divisor) == 0."""

    anchor: tuple[int, int]
    shape: RoomShape
    divisor: int


_BIG_ROOM_DIVISORS = (48, 24, 24, 24, 24, 72, 72, 36, 36, 36, 36, 24, 24)
_L_ORDER_BY_DIRECTION = (
    (RoomShape.ROOMSHAPE_LBR, RoomShape.ROOMSHAPE_LTR, RoomShape.ROOMSHAPE_LBL, RoomShape.ROOMSHAPE_LTL),
    (RoomShape.ROOMSHAPE_LBR, RoomShape.ROOMSHAPE_LBL, RoomShape.ROOMSHAPE_LTR, RoomShape.ROOMSHAPE_LTL),
    (RoomShape.ROOMSHAPE_LBL, RoomShape.ROOMSHAPE_LTL, RoomShape.ROOMSHAPE_LTR, RoomShape.ROOMSHAPE_LBR),
    (RoomShape.ROOMSHAPE_LTR, RoomShape.ROOMSHAPE_LTL, RoomShape.ROOMSHAPE_LBL, RoomShape.ROOMSHAPE_LBR),
)


def big_room_options(target: tuple[int, int], direction: int) -> tuple[BigRoomOption, ...]:
    """The 13 big-room options tried, in order, for a door leading to ``target`` (0x5B0B00)."""

    if isinstance(direction, bool) or not isinstance(direction, int):
        raise TypeError("direction must be an integer")
    if not 0 <= direction <= 3:
        raise ValueError("direction must be in 0..3")
    tx, ty = target
    dx, dy = DIRECTION_OFFSETS[direction] if direction in (0, 1) else (0, 0)
    base = (tx + dx, ty + dy)
    if direction in (0, 2):  # horizontal door
        shifted, beside = (base[0], base[1] - 1), (tx, ty - 1)
        rects = (RoomShape.ROOMSHAPE_2x1, RoomShape.ROOMSHAPE_1x2)
        corridors = (RoomShape.ROOMSHAPE_IH, RoomShape.ROOMSHAPE_IIH)
    else:
        shifted, beside = (base[0] - 1, base[1]), (tx - 1, ty)
        rects = (RoomShape.ROOMSHAPE_1x2, RoomShape.ROOMSHAPE_2x1)
        corridors = (RoomShape.ROOMSHAPE_IV, RoomShape.ROOMSHAPE_IIV)
    l1, l2, l3, l4 = _L_ORDER_BY_DIRECTION[direction]
    options = (
        (base, rects[0]), (target, rects[1]), (beside, rects[1]),
        (base, RoomShape.ROOMSHAPE_2x2), (shifted, RoomShape.ROOMSHAPE_2x2),
        (base, l1), (shifted, l2), (base, l3), (shifted, l3), (base, l4), (shifted, l4),
        (target, corridors[0]), (base, corridors[1]),
    )
    return tuple(BigRoomOption(anchor, shape, divisor) for (anchor, shape), divisor in zip(options, _BIG_ROOM_DIVISORS))
