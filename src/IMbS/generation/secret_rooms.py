"""Secret Room (``PlaceSecretRoom``) and Ultra Secret Room (``PlaceUltraSecretRoom``).

Both score every free cell with the layout generator's RNG and pick among the
best. Cells next to a door-less wall of an already assigned special room are
excluded first.
"""

from __future__ import annotations

from .grid import DIRECTION_OFFSETS, GRID_HEIGHT, GRID_WIDTH, NO_POSITION, RoomShape, door_target, grid_index
from .plan import FloorPlan, FloorRoom

SECRET_BLOCKING_TYPES = frozenset((5, 7, 8))  # Boss, Secret, Super Secret: never a secret door
ULTRA_BLOCKING_TYPES = frozenset((5, 7, 8, 10))  # ... and Curse
_SIZE = {1: (1, 1), 2: (1, 1), 3: (1, 1), 4: (1, 2), 5: (1, 2), 6: (2, 1), 7: (2, 1)}
_SLOTS_BY_LAYOUT_SHAPE = {1: (0, 1, 2, 3), 4: (0, 1, 2, 3, 4, 6), 6: (0, 1, 2, 3, 5, 7)}
# Cells two steps away or diagonal, checked around an Ultra Secret candidate.
_ULTRA_OUTER = ((-2, 0), (-1, -1), (0, -2), (1, -1), (2, 0), (1, 1), (0, 2), (-1, 1))


def _score_penalty(neighbours: int, score: int) -> int:
    return score if neighbours >= 3 else score - (3 if neighbours == 2 else 6)


def secret_excluded_cells(plan: FloorPlan, *, level_stage: int) -> set[int]:
    """``Level::build_secret_candidate_set``."""

    excluded: set[int] = set()
    if level_stage == 11:
        for dx, dy in DIRECTION_OFFSETS:
            index = grid_index((6 + dx, 6 + dy))
            if index >= 0:
                excluded.add(index)
    for room in plan.rooms + plan.ghosts:
        entry = room.entry
        if entry is None:
            continue
        width, height = _SIZE.get(int(room.shape), (2, 2))
        x, y = room.column, room.line
        perimeter = ((x - 1, y), (x, y - 1), (x + width, y), (x, y + height),
                     (x - 1, y + 1), (x + 1, y - 1), (x + width, y + 1), (x + 1, y + height))
        always = entry.room_type in SECRET_BLOCKING_TYPES
        for slot in _SLOTS_BY_LAYOUT_SHAPE.get(entry.shape, range(8)):
            index = grid_index(perimeter[slot])
            if index >= 0 and (always or not entry.door_mask & (1 << slot)):
                excluded.add(index)
    return excluded


def _new_room(plan: FloorPlan, cell: int) -> FloorRoom:
    room = FloorRoom(len(plan.rooms), cell % GRID_WIDTH, cell // GRID_WIDTH, RoomShape.ROOMSHAPE_1x1, -1, NO_POSITION, 0)
    plan.rooms.append(room)
    plan.room_map[cell] = room.index
    return room


def place_secret_room(plan: FloorPlan, excluded: set[int]) -> int:
    """Returns the new room index, or -1 if no cell qualifies."""

    rng = plan.generator.rng
    best: list[int] = []
    best_score = 0
    for cell in range(GRID_WIDTH * GRID_HEIGHT):
        if plan.room_map[cell] >= 0 or cell in excluded or plan.generator.blocked[cell]:
            continue
        score = rng.next() % 5 + 10
        x, y = cell % GRID_WIDTH, cell // GRID_WIDTH
        neighbours = 0
        for direction, (dx, dy) in enumerate(DIRECTION_OFFSETS):
            other = plan.room_at(grid_index((x + dx, y + dy)))
            if other < 0:
                continue
            room = plan.rooms[other]
            # A neighbour without a door slot facing this cell makes it unusable.
            if door_target(room.column, room.line, room.shape, (direction - 2) & 3) == NO_POSITION:
                score -= 100
            else:
                neighbours += 1
        if neighbours and score >= 0:
            final = _score_penalty(neighbours, score)
            if final > best_score:
                best_score, best = final, [cell]
            elif final == best_score:
                best.append(cell)
    if not best:
        return -1

    room = _new_room(plan, best[rng.next() % len(best)])
    plan.rebuild_doors(room)
    for dx, dy in DIRECTION_OFFSETS:
        other = plan.room_at(grid_index((room.column + dx, room.line + dy)))
        if other >= 0:
            plan.rebuild_doors(plan.rooms[other])
    return room.index


def ultra_excluded_cells(plan: FloorPlan) -> set[int]:
    excluded: set[int] = set()
    for room in plan.rooms + plan.ghosts:
        entry = room.entry
        if entry is None or grid_index((room.column, room.line)) < 0:
            continue
        always = entry.room_type in ULTRA_BLOCKING_TYPES
        for slot in range(8):
            if not always and entry.door_mask & (1 << slot):
                continue
            index = grid_index(door_target(room.column, room.line, entry.shape, slot, ignore_narrow=True))
            if index >= 0:
                excluded.add(index)
    return excluded


def _faces_candidate(room: FloorRoom, offset: tuple[int, int], excluded: set[int]) -> bool:
    for direction, (dx, dy) in enumerate(DIRECTION_OFFSETS):
        if dx * offset[0] + dy * offset[1] <= 0:
            continue
        index = grid_index(door_target(room.column, room.line, room.shape, (direction - 2) & 3))
        if index < 0 or index in excluded:
            return False
    return True


def place_ultra_secret_room(plan: FloorPlan, excluded: set[int]) -> int:
    """Returns the new room index, or -1. Rooms around it get red-door bits towards it."""

    rng = plan.generator.rng
    blocked = plan.generator.blocked
    best: list[int] = []
    best_score = 0
    for cell in range(GRID_WIDTH * GRID_HEIGHT):
        if plan.room_map[cell] >= 0 or blocked[cell] or cell in excluded:
            continue
        score = rng.next() % 5 + 10
        x, y = cell % GRID_WIDTH, cell // GRID_WIDTH
        for dx, dy in DIRECTION_OFFSETS:  # must not touch any room directly
            index = grid_index((x + dx, y + dy))
            if index >= 0 and (plan.room_map[index] >= 0 or blocked[index]):
                score -= 100
                break
        neighbours = 0
        if score >= 0:
            for offset in _ULTRA_OUTER:
                if score < 0:
                    break
                other = plan.room_at(grid_index((x + offset[0], y + offset[1])))
                if other < 0:
                    continue
                if not _faces_candidate(plan.rooms[other], offset, excluded):
                    score -= 100
                neighbours += 1
        if neighbours and score >= 0:
            final = _score_penalty(neighbours, score)
            if final > best_score:
                best_score, best = final, [cell]
            elif final == best_score:
                best.append(cell)
    if not best:
        return -1

    cell = best[rng.next() % len(best)]
    room = _new_room(plan, cell)
    plan.rebuild_doors(room)
    ux, uy = room.column, room.line
    for dx, dy in _ULTRA_OUTER:
        other = plan.room_at(grid_index((ux + dx, uy + dy)))
        if other < 0:
            continue
        neighbour = plan.rooms[other]
        for slot in range(8):
            target = grid_index(door_target(neighbour.column, neighbour.line, neighbour.shape, slot))
            if target < 0 or plan.room_map[target] >= 0:
                continue
            if abs(target % GRID_WIDTH - ux) + abs(target // GRID_WIDTH - uy) == 1:
                neighbour.doors |= 1 << slot
    return room.index
