"""The game files the generator reads, extracted once from the user's own game.

On first use the room lists and XML tables are copied out of the game's
``resources/packed/*.a`` archives into ``cache/game_files``; later runs read
that copy. The game itself is only read, never started.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from .archive import Archive, ArchiveError
from .boss_pools import BossEntry, load_boss_pools, load_double_trouble
from .install import packed_dir
from .rooms import RoomLayout, load_room_file

from ..paths import DATA_DIR as PROJECT_DIR
GAME_FILES_DIR = PROJECT_DIR / "cache" / "game_files"

# RoomConfig stage -> room file used by the generator.
# RoomConfig stage -> .stb. Chapter variants are the base stage + stage type (1 WotL, 2 Afterbirth).
ROOM_FILES = {
    0: "00.special rooms.stb", 1: "01.basement.stb", 2: "02.cellar.stb", 3: "03.burning basement.stb",
    4: "04.caves.stb", 5: "05.catacombs.stb", 6: "06.flooded caves.stb",
    7: "07.depths.stb", 8: "08.necropolis.stb", 9: "09.dank depths.stb",
    10: "10.womb.stb", 11: "11.utero.stb", 12: "12.scarred womb.stb", 13: "13.blue womb.stb",
    27: "27.downpour.stb", 28: "28.dross.stb", 29: "29.mines.stb", 30: "30.ashpit.stb",
    31: "31.mausoleum.stb", 32: "32.gehenna.stb",
    14: "14.sheol.stb", 15: "15.cathedral.stb", 16: "16.dark room.stb", 17: "17.chest.stb",
    26: "26.the void.stb", 33: "33.corpse.stb", 35: "35.home.stb", 36: "36.backwards.stb",
}
EXTRA_ROOM_FILES: tuple[str, ...] = ()  # every extracted room file is now in ROOM_FILES
# Greed mode reads its own lists from rooms/greed/ (same stage numbers; 24 The Shop, 25 Ultra Greed).
GREED_ROOM_FILES = {
    0: "00.special rooms.stb", 1: "01.basement.stb", 2: "02.cellar.stb", 3: "03.burning basement.stb",
    4: "04.caves.stb", 5: "05.catacombs.stb", 6: "06.flooded caves.stb", 7: "07.depths.stb", 8: "08.necropolis.stb",
    9: "09.dank depths.stb", 10: "10.womb.stb", 11: "11.utero.stb", 12: "12.scarred womb.stb", 14: "14.sheol.stb",
    24: "24.the shop.stb", 25: "25.ultra greed.stb",
}
# ``items_metadata.xml`` carries each item's quality and TAGS, which items.xml does not have at all; the tag
# ``offensive`` is the whitelist the Tainted Lost rolls from (the game's own enums.lua: "Whitelisted item for
# Lost B"). Only afterbirthp.a has the file -- repentance.a does not -- so ARCHIVE_ORDER picks it up there.
XML_FILES = ("bosspools.xml", "entities2.xml", "itempools.xml", "items.xml", "items_metadata.xml",
             "pocketitems.xml", "stringtable.sta")
# REPENTOGON starts the game from its own folder with its own copy of the archives, which can be an older build
# (its devil pool still has Brother Bobby + Sister Maggy instead of Dry Baby). Its item pools are kept too.
REPENTOGON_ITEM_POOLS = "itempools_repentogon.xml"
# When several archives hold a file, the one later in this list wins.
ARCHIVE_ORDER = ("repentance.a", "config.a", "rooms.a", "afterbirth.a", "afterbirthp.a")
_MARKER = "extracted.json"


class MissingResources(FileNotFoundError):
    pass


def _wanted_files() -> list[str]:
    return [f"resources/{name}" for name in XML_FILES] + [
        f"resources/rooms/{name}" for name in (*ROOM_FILES.values(), *EXTRA_ROOM_FILES)
    ] + [f"resources/rooms/greed/{name}" for name in GREED_ROOM_FILES.values()] + [f"repentogon/{REPENTOGON_ITEM_POOLS}"]


def _extract_repentogon_pools(source: Path, target: Path) -> bool:
    packed = source.parent.parent / "Repentogon" / "resources" / "packed" / "afterbirthp.a"
    if not packed.is_file():
        return False
    try:
        data = Archive(packed).read("resources/itempools.xml")
    except (OSError, ArchiveError):
        return False
    if not data:
        return False
    path = target / "resources" / REPENTOGON_ITEM_POOLS
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return True


def extract_game_files(target: Path = GAME_FILES_DIR, game_packed_dir: Path | None = None) -> Path:
    """Copy the needed files out of the game archives; returns the ``resources`` folder."""

    source = game_packed_dir or packed_dir()
    if source is None:
        raise MissingResources("The Binding of Isaac folder was not found: choose isaac-ng.exe in the app or set ISAAC_GAME_ROOT")
    archives = [Archive(source / name) for name in reversed(ARCHIVE_ORDER) if (source / name).is_file()]
    written = []
    for logical in _wanted_files():
        for archive in archives:
            try:
                data = archive.read(logical)
            except ArchiveError:
                continue
            if data is not None:
                path = target / Path(*logical.split("/"))
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
                written.append(logical)
                break
    if _extract_repentogon_pools(source, target):
        written.append(f"repentogon/{REPENTOGON_ITEM_POOLS}")
    (target / _MARKER).write_text(json.dumps({"files": written, "wanted": _wanted_files()}, indent=1), encoding="utf-8")
    return target / "resources"


def _extraction_outdated(target: Path) -> bool:
    """The copy was made before this version asked for more files (the late floors' room lists)."""

    try:
        wanted = json.loads((target / _MARKER).read_text(encoding="utf-8")).get("wanted")
    except (OSError, ValueError):
        return True
    return set(wanted or ()) != set(_wanted_files())


def forget_game_files(target: Path = GAME_FILES_DIR) -> None:
    """Make the next ``game_files_root`` copy the files again (another game folder was chosen)."""

    (target / _MARKER).unlink(missing_ok=True)


def game_files_ready(target: Path = GAME_FILES_DIR) -> bool:
    """True once the files were extracted; the game is not needed after that."""

    return (target / _MARKER).is_file()


def game_files_root(target: Path = GAME_FILES_DIR) -> Path:
    """The extracted ``resources`` folder, extracting it first if needed (or again, when more files are needed now)."""

    if not (target / _MARKER).is_file():
        return extract_game_files(target)
    if _extraction_outdated(target) and packed_dir() is not None:
        try:
            return extract_game_files(target)
        except (OSError, ArchiveError):
            pass  # keep the older copy: the floors it covers still work
    return target / "resources"


class GameResources:
    def __init__(self, root: Path | str | None = None) -> None:
        self._root = Path(root) if root is not None else None

    @property
    def root(self) -> Path:
        if self._root is None:
            self._root = game_files_root()
        return self._root

    def has_rooms(self, stage: int) -> bool:
        return stage in ROOM_FILES and (self.root / "rooms" / ROOM_FILES[stage]).is_file()

    def rooms(self, stage: int) -> tuple[RoomLayout, ...]:
        return _load_rooms(str(self.root), stage)

    def has_greed_rooms(self, stage: int) -> bool:
        return stage in GREED_ROOM_FILES and (self.root / "rooms" / "greed" / GREED_ROOM_FILES[stage]).is_file()

    def greed_rooms(self, stage: int) -> tuple[RoomLayout, ...]:
        return _load_greed_rooms(str(self.root), stage)

    def boss_pool(self, name: str) -> tuple[BossEntry, ...]:
        return _load_boss_pools(str(self.root)).get(name, ())

    def text(self, name: str) -> str | None:
        """An extracted XML / string table file as text, None when this copy does not have it."""

        path = self.root / name
        return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else None

    def double_trouble(self, name: str) -> int:
        """First Double Trouble arena variant of a boss pool, 0 if the pool has none."""

        return _load_double_trouble(str(self.root)).get(name, 0)


@lru_cache(maxsize=None)
def _load_greed_rooms(root: str, stage: int) -> tuple[RoomLayout, ...]:
    path = Path(root) / "rooms" / "greed" / GREED_ROOM_FILES[stage]
    if not path.is_file():
        raise MissingResources(path)
    return load_room_file(path)


@lru_cache(maxsize=None)
def _load_double_trouble(root: str) -> dict[str, int]:
    path = Path(root) / "bosspools.xml"
    if not path.is_file():
        raise MissingResources(path)
    return load_double_trouble(path)


@lru_cache(maxsize=None)
def _load_rooms(root: str, stage: int) -> tuple[RoomLayout, ...]:
    path = Path(root) / "rooms" / ROOM_FILES[stage]
    if not path.is_file():
        raise MissingResources(path)
    return load_room_file(path)


@lru_cache(maxsize=None)
def _load_boss_pools(root: str) -> dict[str, tuple[BossEntry, ...]]:
    path = Path(root) / "bosspools.xml"
    if not path.is_file():
        raise MissingResources(path)
    return load_boss_pools(path)
