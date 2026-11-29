"""``LevelGenerator``: grows the room layout of a floor from the start room.

Every RNG draw happens in the same order as in the executable; changing the
order of any loop or condition changes every map.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field, replace

from ..core.rng import IsaacRng
from .grid import (
    DIRECTION_OFFSETS,
    GRID_HEIGHT,
    GRID_WIDTH,
    NO_POSITION,
    RoomShape,
    big_room_options,
    door_cell,
    door_target,
    grid_index,
    in_grid,
    room_cells,
)

GENERATOR_RNG_SHIFT = 35
FORCED_DEAD_END_TRIES = 5


@dataclass
class LayoutRoom:
    column: int
    line: int
    shape: RoomShape
    index: int = -1  # generation order; 0 is the start room
    doors: int = 0  # bit per door slot that has a neighbour
    parent_direction: int = -1  # direction of the door this room was reached through
    parent_slot: int = -1
    link: tuple[int, int] = NO_POSITION  # the cell the parent's door opened into
    neighbors: set[int] = field(default_factory=set)
    dead_end: bool = False
    distance: int = 0  # doors from the start room along the growth tree

    @property
    def cells(self) -> tuple[tuple[int, int], ...]:
        return room_cells(self.column, self.line, self.shape)

    @property
    def grid_index(self) -> int:
        return self.line * GRID_WIDTH + self.column


class LevelGenerator:
    def __init__(self, seed: int) -> None:
        self.rng = IsaacRng(seed, GENERATOR_RNG_SHIFT, strict=True)
        self.allowed_shapes = 0
        self.room_map = [-1] * (GRID_WIDTH * GRID_HEIGHT)  # grid index -> room index
        self.blocked = [False] * (GRID_WIDTH * GRID_HEIGHT)
        self.rooms: list[LayoutRoom] = []
        self.dead_ends: list[int] = []
        self.non_dead_ends: list[int] = []
        self.is_xl = False
        self.keeps_above_start_free = False  # Dark Room / Chest (generator flag +0x391, exe 0x5B01F8)
        self.is_void = False
        self.forced_dead_end_attempts = 0

    # --- queries -------------------------------------------------------------

    def shape_allowed(self, shape: int) -> bool:
        return bool(self.allowed_shapes & (1 << int(shape)))

    def is_free(self, anchor: tuple[int, int], shape: int) -> bool:
        """All cells inside the grid, empty and not blocked (the Dark Room / Chest also keep the cell above the start free)."""

        above_start = grid_index((self.rooms[0].column, self.rooms[0].line - 1)) if self.rooms else -1
        for cell in room_cells(anchor[0], anchor[1], shape):
            index = grid_index(cell)
            if index < 0 or (self.keeps_above_start_free and index == above_start):
                return False
            if self.room_map[index] >= 0 or self.blocked[index]:
                return False
        return True

    def neighbor_count(self, position: tuple[int, int]) -> int:
        """Rooms orthogonally next to ``position``, not counting the room that covers it."""

        center = grid_index(position)
        own_room = self.room_map[center] if center >= 0 else -1
        count = 0
        for dx, dy in DIRECTION_OFFSETS:
            index = grid_index((position[0] + dx, position[1] + dy))
            if index >= 0 and self.room_map[index] >= 0 and self.room_map[index] != own_room:
                count += 1
        return count

    def doors_line_up(self, room: LayoutRoom) -> bool:
        """Every existing neighbour this room touches must have a door back into it."""

        for slot in range(8):
            index = grid_index(door_target(room.column, room.line, room.shape, slot, ignore_narrow=True))
            if index < 0 or self.room_map[index] < 0:
                continue
            own_cell = door_cell(room.column, room.line, room.shape, slot)
            if own_cell == NO_POSITION:
                return False
            other = self.rooms[self.room_map[index]]
            if all(door_target(other.column, other.line, other.shape, back) != own_cell for back in range(8)):
                return False
        return True

    # --- mutation ------------------------------------------------------------

    def place(self, room: LayoutRoom) -> LayoutRoom:
        placed = replace(room, index=len(self.rooms), neighbors=set(room.neighbors))
        self.rooms.append(placed)
        for cell in placed.cells:
            self.room_map[grid_index(cell)] = placed.index
        return placed

    def candidates_around(self, room_index: int, *, force_big_rooms: bool = False) -> list[LayoutRoom]:
        """Rooms that could attach through each door of a room, one RNG draw per big-room option."""

        source = self.rooms[room_index]
        small_allowed = self.shape_allowed(RoomShape.ROOMSHAPE_1x1)
        found: list[LayoutRoom] = []

        def candidate(anchor: tuple[int, int], shape: RoomShape, slot: int, target: tuple[int, int]) -> LayoutRoom:
            return LayoutRoom(
                anchor[0], anchor[1], RoomShape(shape),
                parent_direction=slot & 3, parent_slot=slot, link=target, distance=source.distance + 1,
            )

        for slot in range(8):
            target = door_target(source.column, source.line, source.shape, slot)
            if not in_grid(target) or not self.is_free(target, RoomShape.ROOMSHAPE_1x1):
                continue
            if small_allowed:
                found.append(candidate(target, RoomShape.ROOMSHAPE_1x1, slot, target))
            for option in big_room_options(target, slot & 3):
                roll = self.rng.next()  # drawn for every option, even rejected ones
                if not (roll % option.divisor == 0 or not small_allowed or force_big_rooms):
                    continue
                if self.shape_allowed(option.shape) and self.is_free(option.anchor, option.shape):
                    found.append(candidate(option.anchor, option.shape, slot, target))
        return found

    def shuffle(self, rooms: list[LayoutRoom]) -> None:
        for size in range(len(rooms), 1, -1):
            other = self.rng.next() % size
            rooms[size - 1], rooms[other] = rooms[other], rooms[size - 1]

    def grow(self, target_count: int, start: LayoutRoom) -> None:
        start = self.place(start)
        queue = deque([start.index])
        placed_total = 0
        while queue and placed_total < target_count:
            source = queue.popleft()
            options = self.candidates_around(source)
            self.shuffle(options)
            if source == start.index:
                wanted = 2 + (self.rng.next() & 1) if target_count < 16 else len(options)
            else:
                wanted = min(len(options), sum(self.rng.next() & 1 for _ in range(4)))

            placed_here = 0
            for option in options:
                if not self.is_free((option.column, option.line), option.shape):
                    continue
                if self.neighbor_count(option.link) >= 2:
                    # Loops are only allowed on XL / Void floors, 1 time in 10.
                    if not (self.is_xl or self.is_void) or self.rng.next() % 10 != 0:
                        continue
                if not self.doors_line_up(option):
                    continue
                placed = self.place(option)
                if self.rng.next() % 3 == 0:
                    queue.append(placed.index)
                else:
                    queue.appendleft(placed.index)
                placed_total += 1
                placed_here += 1
                if placed_here >= wanted or placed_total >= target_count:
                    break

    def refresh_doors(self, room: LayoutRoom) -> None:
        room.doors = 0
        room.neighbors.clear()
        for slot in range(8):
            index = grid_index(door_target(room.column, room.line, room.shape, slot))
            if index >= 0 and self.room_map[index] >= 0:
                room.doors |= 1 << slot
                room.neighbors.add(self.room_map[index])

    def find_dead_ends(self) -> None:
        # A room is a dead end if its link cell has fewer than two neighbours...
        # (the flag is never cleared here, only set; see the parent pass below)
        for room in self.rooms[1:]:
            if self.neighbor_count(room.link) < 2:
                room.dead_end = True
        # ...and it is not the parent of another room.
        for room in self.rooms[1:]:
            if room.link == NO_POSITION:
                continue
            dx, dy = DIRECTION_OFFSETS[(room.parent_direction + 2) & 3]
            parent = self.room_map[grid_index((room.link[0] + dx, room.link[1] + dy))]
            if parent < 0:
                raise AssertionError("a placed room lost its parent")
            self.rooms[parent].dead_end = False

        self.dead_ends.clear()
        self.non_dead_ends.clear()
        for room in self.rooms:
            self.refresh_doors(room)
            (self.dead_ends if room.dead_end else self.non_dead_ends).append(room.index)

    def add_forced_dead_end(self) -> bool:
        for room in self.rooms:
            for option in self.candidates_around(room.index, force_big_rooms=True):
                if self.is_free((option.column, option.line), option.shape) and self.neighbor_count(option.link) < 2:
                    self.place(option)
                    return True
        return False

    def generate(self, target_count: int, required_dead_ends: int, allowed_shapes: int, start: LayoutRoom) -> None:
        """One layout attempt (``LevelGenerator::generate``). The caller retries if dead ends are missing."""

        self.allowed_shapes = allowed_shapes
        self.room_map[:] = [-1] * len(self.room_map)
        self.rooms.clear()
        self.forced_dead_end_attempts = 0
        self.grow(target_count, start)
        self.find_dead_ends()
        for _ in range(FORCED_DEAD_END_TRIES):
            if len(self.dead_ends) >= required_dead_ends:
                break
            self.forced_dead_end_attempts += 1
            self.add_forced_dead_end()
            self.find_dead_ends()
        self._sort_dead_ends_farthest_first()

    def _sort_dead_ends_farthest_first(self) -> None:
        # An in-place selection sort, not a stable sort: rooms at equal distance
        # end up in the order the game leaves them, and later picks depend on it.
        ends = self.dead_ends
        for position in range(len(ends)):
            best = position
            for scan in range(position + 1, len(ends)):
                if self.rooms[ends[best]].distance < self.rooms[ends[scan]].distance:
                    best = scan
            ends[position], ends[best] = ends[best], ends[position]
