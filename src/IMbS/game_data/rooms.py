"""``.stb`` room lists (``resources/rooms/*.stb``, format ``STB1``).

Stored coordinates exclude the wall border; ``grid_x``/``grid_y`` and
``grid_width``/``grid_height`` include it (+1 / +2), which is what the game's
room grid and our renderer use.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path


class RoomFileError(ValueError):
    """A truncated or malformed ``.stb`` file."""


@dataclass(frozen=True)
class RoomDoor:
    grid_x: int
    grid_y: int
    exists: bool


@dataclass(frozen=True)
class SpawnOption:
    """One entity a spawn point may produce, chosen by ``weight``."""

    entity_type: int
    variant: int
    subtype: int
    weight: float


@dataclass(frozen=True)
class SpawnPoint:
    grid_x: int
    grid_y: int
    options: tuple[SpawnOption, ...]


@dataclass(frozen=True)
class RoomLayout:
    room_type: int
    variant: int
    subtype: int
    difficulty: int
    name: str
    weight: float
    grid_width: int
    grid_height: int
    shape: int
    doors: tuple[RoomDoor, ...]
    spawns: tuple[SpawnPoint, ...]


class _Cursor:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.offset = 0

    def take(self, layout: struct.Struct) -> tuple:
        if self.offset + layout.size > len(self.data):
            raise RoomFileError(f"truncated at offset 0x{self.offset:X}")
        values = layout.unpack_from(self.data, self.offset)
        self.offset += layout.size
        return values

    def take_bytes(self, count: int) -> bytes:
        if self.offset + count > len(self.data):
            raise RoomFileError(f"truncated at offset 0x{self.offset:X}")
        chunk = self.data[self.offset : self.offset + count]
        self.offset += count
        return chunk


_HEADER = struct.Struct("<4sI")
_ROOM_HEAD = struct.Struct("<IIIBH")  # type, variant, subtype, difficulty, name length
_ROOM_BODY = struct.Struct("<fBBBBH")  # weight, width, height, shape, door count, spawn count
_DOOR = struct.Struct("<hh?")
_SPAWN = struct.Struct("<hhB")
_OPTION = struct.Struct("<HHHf")


def parse_room_file(data: bytes) -> list[RoomLayout]:
    cursor = _Cursor(data)
    magic, room_count = cursor.take(_HEADER)
    if magic != b"STB1":
        raise RoomFileError(f"expected STB1, got {magic!r}")
    rooms = []
    for number in range(room_count):
        try:
            room_type, variant, subtype, difficulty, name_length = cursor.take(_ROOM_HEAD)
            name = cursor.take_bytes(name_length).decode("utf-8")
            weight, width, height, shape, door_count, spawn_count = cursor.take(_ROOM_BODY)
            doors = tuple(RoomDoor(x + 1, y + 1, exists) for x, y, exists in (cursor.take(_DOOR) for _ in range(door_count)))
            spawns = []
            for _ in range(spawn_count):
                x, y, option_count = cursor.take(_SPAWN)
                options = tuple(SpawnOption(*cursor.take(_OPTION)) for _ in range(option_count))
                spawns.append(SpawnPoint(x + 1, y + 1, options))
        except (RoomFileError, UnicodeDecodeError) as error:
            raise RoomFileError(f"room {number}: {error}") from error
        rooms.append(
            RoomLayout(room_type, variant, subtype, difficulty, name, weight, width + 2, height + 2, shape, doors, tuple(spawns))
        )
    if cursor.offset != len(data):
        raise RoomFileError(f"{len(data) - cursor.offset} unexpected bytes after {room_count} rooms")
    return rooms


def load_room_file(path: Path | str) -> tuple[RoomLayout, ...]:
    path = Path(path)
    try:
        return tuple(parse_room_file(path.read_bytes()))
    except RoomFileError as error:
        raise RoomFileError(f"{path.name}: {error}") from error
