"""The rooms of one floor attempt after the layout is grown, and reshaping of dead ends.

Special rooms are placed into dead ends; a dead end may grow into the shape of
the picked layout (``LevelGenerator::room_matches_mask``) as long as it still
fits, connects only to its parent and every neighbour gets a door.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..core.rng import IsaacRng
from .grid import DIRECTION_OFFSETS, GRID_HEIGHT, GRID_WIDTH, RoomShape, big_room_options, door_target, grid_index, room_cells
from .layout import LayoutRoom, LevelGenerator
from .room_pool import RoomEntry


@dataclass
class FloorRoom:
    index: int
    column: int
    line: int
    shape: RoomShape
    parent_direction: int
    link: tuple[int, int]
    distance: int
    doors: int = 0
    neighbors: set[int] = field(default_factory=set)
    room_type: int = 1
    variant: int = -1
    subtype: int = -1
    entry: RoomEntry | None = None  # the .stb layout the generator assigned
    placement_seed: int | None = None  # seeds the room's decoration/spawn/award seeds
    # Where and in what shape the room stood when its descriptor was made. A descriptor is a snapshot: a later
    # block may reshape the room again, and the descriptor underneath keeps the old shape (see ``FloorPlan.ghosts``).
    descriptor: tuple[int, int, RoomShape] | None = None
    # A Shop or a Secret Room the game turned into a Greed room: its own type and variant stay, its contents come
    # from this MiniBoss layout instead (``special_rooms.place_surprise_minibosses``).
    surprise_entry: RoomEntry | None = None
    # A Treasure Room built from a layout with one more item than its own subtype asks for: Broken Glasses
    # (``special_rooms.place_broken_glasses``). Like the Greed room, the descriptor keeps its own variant.
    swapped_entry: RoomEntry | None = None

    @property
    def contents_entry(self) -> RoomEntry | None:
        """The layout the room is really built from: a swapped-in one where there is one, else the room's own."""

        return self.surprise_entry or self.swapped_entry or self.entry

    @property
    def cells(self) -> tuple[tuple[int, int], ...]:
        return room_cells(self.column, self.line, self.shape)

    @property
    def grid_index(self) -> int:
        return self.line * GRID_WIDTH + self.column

    def assign(self, entry: RoomEntry, placement_seed: int | None = None) -> None:
        self.room_type, self.variant, self.subtype = entry.room_type, entry.variant, entry.subtype
        self.entry = entry
        self.descriptor = (self.column, self.line, self.shape)
        if placement_seed is not None:
            self.placement_seed = placement_seed


@dataclass
class FloorPlan:
    rooms: list[FloorRoom]
    room_map: list[int]
    dead_ends: list[int]  # unassigned end rooms, farthest first
    non_dead_ends: tuple[int, ...]  # as the layout generator classified them
    level_rng: IsaacRng
    generator: LevelGenerator
    # Descriptors that a later room was added on top of. ``Level::AddRoom`` (exe 0x338AB0) appends a new descriptor
    # and only then points the cell at it, so the one underneath stays in the level's list: it is off the map but
    # still blocks Secret and Ultra Secret cells, and the game's dumps list it. The only way into this state is a
    # block that places or hands back a room it never took (``SpecialRoomPlacer._miniboss``).
    ghosts: list[FloorRoom] = field(default_factory=list)
    # Ordinary rooms to swap for subtype-1 layouts after the fill: 1 with a mirror room, 2 with a mineshaft entrance.
    alt_extra_rooms: int = 0

    @classmethod
    def from_generator(cls, generator: LevelGenerator, level_rng: IsaacRng) -> "FloorPlan":
        rooms = [
            FloorRoom(r.index, r.column, r.line, r.shape, r.parent_direction, r.link, r.distance, r.doors, set(r.neighbors))
            for r in generator.rooms
        ]
        return cls(rooms, list(generator.room_map), list(generator.dead_ends), tuple(generator.non_dead_ends), level_rng, generator)

    def room_at(self, index: int) -> int:
        return self.room_map[index] if index >= 0 else -1

    def assign(self, room_id: int, entry: RoomEntry, placement_seed: int | None = None) -> None:
        """Give a room its layout, keeping whatever descriptor was there as a ghost (see ``ghosts``)."""

        room = self.rooms[room_id]
        if room.entry is not None:
            column, line, shape = room.descriptor or (room.column, room.line, room.shape)
            ghost = FloorRoom(room.index, column, line, shape, room.parent_direction, room.link,
                              room.distance, room.doors, set(room.neighbors), room.room_type, room.variant,
                              room.subtype, room.entry, room.placement_seed, room.descriptor)
            self.ghosts.append(ghost)
        room.assign(entry, placement_seed)

    def rebuild_doors(self, room: FloorRoom) -> None:
        room.doors = 0
        room.neighbors.clear()
        for slot in range(8):
            other = self.room_at(grid_index(door_target(room.column, room.line, room.shape, slot)))
            if other >= 0 and other != room.index:
                room.doors |= 1 << slot
                room.neighbors.add(other)

    def rebuild_all_doors(self) -> None:
        for room in self.rooms:
            self.rebuild_doors(room)

    def sync_generator(self) -> None:
        """Copy the rooms back into the layout generator before it places more rooms."""

        ends = set(self.dead_ends)
        self.generator.rooms = [
            LayoutRoom(
                r.column, r.line, r.shape, index=r.index, doors=r.doors, parent_direction=r.parent_direction,
                parent_slot=r.parent_direction,  # as the game's copy does; only the direction is used later
                link=r.link, neighbors=set(r.neighbors), dead_end=r.index in ends, distance=r.distance,
            )
            for r in self.rooms
        ]
        self.generator.room_map[:] = self.room_map
        self.generator.dead_ends[:] = self.dead_ends


# The exe has no separate "there must be a door towards the parent" test: the parent is simply one of the neighbours
# the loop below walks (0x5B1620..0x5B168B in the file), and that loop already demands a door at every neighbour's
# slot. A table of per-option slot offsets stood here instead and had the two 1x2 options the wrong way round, so a
# 1x2 the game grows UPWARDS out of a dead end was refused -- which threw away every layout attempt of X0JQ PRA4's
# Mines II, whose mineshaft entrance is exactly that (the game took it on attempt 1).
# Rooms you bomb into: they have no doors of their own, so a dead end may touch one and still be reshaped.
# The exe counts a neighbour only when the byte at its room record + 0x44 is zero (file 0x5B0A72, then
# `cmp ebx, 1; cmovbe` at 0x5B0AA2 -- at most one that does count). Ignoring exactly these three scores 783 of 809
# dumped floors against 780 counting everything and 782 ignoring every special room, which is how the set was chosen.
_DOORLESS_ROOM_TYPES = frozenset({7, 8, 29})  # Secret, Super Secret, Ultra Secret


def reshape_end_room(plan: FloorPlan, room_id: int, shape: int, required_doors: int) -> bool:
    """Try to turn a dead end into ``shape`` with exactly the layout's doors; True if it now fits."""

    room = plan.rooms[room_id]
    direction = room.parent_direction
    options = [(room.link, RoomShape.ROOMSHAPE_1x1)] + [
        (option.anchor, option.shape) for option in big_room_options(room.link, direction)
    ]
    for anchor, option_shape in options:
        if int(option_shape) != shape:
            continue
        cells = room_cells(anchor[0], anchor[1], option_shape)
        if any(grid_index(cell) < 0 or plan.room_map[grid_index(cell)] not in (-1, room_id) for cell in cells):
            continue
        outside_neighbors = 0
        doors_ok = True
        for slot in range(8):
            other = plan.room_at(grid_index(door_target(anchor[0], anchor[1], option_shape, slot)))
            if other < 0 or other == room_id or plan.rooms[other].room_type in _DOORLESS_ROOM_TYPES:
                continue
            outside_neighbors += 1
            if not required_doors & (1 << slot):
                doors_ok = False
                break
        if not doors_ok or outside_neighbors >= 2:
            continue

        for cell in room.cells:
            index = grid_index(cell)
            if index >= 0 and plan.room_map[index] == room_id:
                plan.room_map[index] = -1
        room.column, room.line = anchor
        room.shape = RoomShape(option_shape)
        for cell in room.cells:
            plan.room_map[grid_index(cell)] = room_id
        plan.rebuild_all_doors()
        return True
    return False


def take_end_room(plan: FloorPlan, entry: RoomEntry, *, farther_than: int | None = None) -> int:
    """``GetNewEndRoom``: the first dead end that can take the layout, removed from the list; -1 if none."""

    for position, room_id in enumerate(plan.dead_ends):
        if farther_than is not None and plan.rooms[room_id].distance <= farther_than:
            continue
        if reshape_end_room(plan, room_id, entry.shape, entry.door_mask):
            del plan.dead_ends[position]
            return room_id
    return -1


def _room_leaves_space(plan: FloorPlan, room: FloorRoom) -> bool:
    """XL boss rooms (``0x5AED50``): the three cells further along the room's own direction must be on the map, free
    (or this room) and touch no other room, so the second boss room can be grown there."""

    dx, dy = DIRECTION_OFFSETS[room.parent_direction & 3]
    x, y = room.link  # the cell the room hangs from, not its top-left corner (a tall dead end differs)
    fits = True
    for _step in range(3):
        x, y = x + dx, y + dy
        if not (0 <= x < GRID_WIDTH and 0 <= y < GRID_HEIGHT):
            fits = False
        else:
            occupant = plan.room_map[y * GRID_WIDTH + x]
            if occupant >= 0 and occupant != room.index:
                fits = False
        touching = 0
        for ox, oy in DIRECTION_OFFSETS:
            nx, ny = x + ox, y + oy
            if 0 <= nx < GRID_WIDTH and 0 <= ny < GRID_HEIGHT:
                occupant = plan.room_map[ny * GRID_WIDTH + nx]
                if occupant >= 0 and occupant != room.index:
                    touching += 1
        fits = fits and touching == 0
    return fits


def take_xl_boss_room(plan: FloorPlan, entry: RoomEntry) -> int:
    """The boss dead end of an XL floor: farther than one step, with room to grow the second boss room behind it."""

    for position, room_id in enumerate(plan.dead_ends):
        room = plan.rooms[room_id]
        if room.distance <= 1 or not _room_leaves_space(plan, room):
            continue
        if reshape_end_room(plan, room_id, entry.shape, entry.door_mask):
            del plan.dead_ends[position]
            return room_id
    return -1


def block_boss_surroundings(plan: FloorPlan, room_id: int) -> None:
    """Mark the boss room's cells and their four neighbours as unusable for secret rooms."""

    for column, line in plan.rooms[room_id].cells:
        for dx, dy in ((0, 0), (-1, 0), (0, -1), (1, 0), (0, 1)):
            x, y = column + dx, line + dy
            if 0 <= x < GRID_WIDTH and 0 <= y < GRID_HEIGHT:
                plan.generator.blocked[y * GRID_WIDTH + x] = True
