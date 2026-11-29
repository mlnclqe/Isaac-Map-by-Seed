"""The player's own save (``persistentgamedata<N>.dat``), read only.

File layout (Repentance+, header ``ISAACNGSAVE09R``): 16-byte header, a 4-byte checksum, then sections of
``uint32 kind, uint32 byte size, uint32 count`` followed by the data. Kind 1 holds one byte per achievement,
kind 2 one int32 per event counter; later sections are not needed here.
"""

from __future__ import annotations

import json
import os
import struct
from pathlib import Path

from ..core.progress import SaveProgress
from .install import PROJECT_DIR

HEADER = b"ISAACNGSAVE09R"
_SECTION = struct.Struct("<III")
ACHIEVEMENTS, COUNTERS = 1, 2
SAVE_DIR_NAME = "Binding of Isaac Repentance+"
REPENTOGON_DIR_NAME, REPENTOGON_PREFIX = "Repentogon", "rgon_"
SAVED_SAVE_DIR = PROJECT_DIR / "cache" / "save_folder.json"


class SaveFileError(ValueError):
    pass


def parse_progress(data: bytes, source: str = "") -> SaveProgress:
    if not data.startswith(HEADER):
        raise SaveFileError("not a Repentance+ save file (unexpected header)")
    sections: dict[int, tuple[int, bytes]] = {}
    position = 20
    while position + _SECTION.size <= len(data) and len(sections) < 2:
        kind, size, count = _SECTION.unpack_from(data, position)
        body = data[position + _SECTION.size:position + _SECTION.size + size]
        if len(body) != size:
            raise SaveFileError(f"section {kind} is cut off")
        sections[kind] = (count, body)
        position += _SECTION.size + size
    if ACHIEVEMENTS not in sections or COUNTERS not in sections:
        raise SaveFileError("achievement or counter section missing")
    count, body = sections[ACHIEVEMENTS]
    achievements = frozenset(index for index in range(1, min(count, len(body))) if body[index])
    count, body = sections[COUNTERS]
    counters = struct.unpack_from(f"<{count}i", body) if len(body) >= 4 * count else ()
    return SaveProgress(achievements, tuple(counters), source)


def read_progress(path: Path | str) -> SaveProgress:
    path = Path(path)
    return parse_progress(path.read_bytes(), str(path))


def auto_save_dirs() -> list[Path]:
    """Where the game keeps saves: Documents\\My Games\\Binding of Isaac Repentance+ (also under a OneDrive folder),
    and its Repentogon subfolder, where REPENTOGON's own launcher writes ``rgon_``-prefixed saves."""

    homes = [Path.home() / "Documents", Path.home() / "OneDrive" / "Documents"]
    if os.environ.get("USERPROFILE"):
        homes.append(Path(os.environ["USERPROFILE"]) / "Documents")
    dirs = []
    for home in homes:
        folder = home / "My Games" / SAVE_DIR_NAME
        for candidate in (folder, folder / REPENTOGON_DIR_NAME):
            if candidate.is_dir() and candidate not in dirs:
                dirs.append(candidate)
    return dirs


def saved_save_dir() -> Path | None:
    """The folder the player picked in the settings (None: find the saves automatically)."""

    try:
        folder = Path(json.loads(SAVED_SAVE_DIR.read_text(encoding="utf-8"))["save_dir"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return folder if folder.is_dir() else None


def remember_save_dir(path: Path | str | None) -> None:
    """Use this folder for the saves from now on; None goes back to finding them automatically."""

    if path is None:
        SAVED_SAVE_DIR.unlink(missing_ok=True)
        return
    SAVED_SAVE_DIR.parent.mkdir(parents=True, exist_ok=True)
    SAVED_SAVE_DIR.write_text(json.dumps({"save_dir": str(Path(path))}, ensure_ascii=False), encoding="utf-8")


def save_dirs() -> list[Path]:
    """Every folder of this install that holds saves, the one written last first.

    This used to return only that newest folder, on the idea that progress and the run in progress should come from the
    same launcher. REPENTOGON breaks it: it writes its own ``rgon_persistentgamedata`` into the Repentogon subfolder but
    leaves ``gamestate`` in the parent, so after a REPENTOGON session the subfolder is the newest and the run save
    becomes invisible -- which is how auto mode stopped working (reported 2026-09-27). The callers already take the
    newest file of the kind they want across these folders, which picks the right launcher per kind by itself.
    """

    picked = saved_save_dir()
    if picked is not None:
        siblings = [picked / REPENTOGON_DIR_NAME]
        if picked.name == REPENTOGON_DIR_NAME:
            siblings.append(picked.parent)  # the run save lives there, whichever half the player pointed at
        return [picked, *[folder for folder in siblings if folder.is_dir()]]
    found = [(max(path.stat().st_mtime for path in files), str(folder), folder) for folder in auto_save_dirs()
             if (files := save_files(folder, "persistentgamedata[123].dat") + save_files(folder, "gamestate[123].dat"))]
    return [folder for _, _, folder in sorted(found, reverse=True)]


def save_files(folder: Path, name_glob: str) -> list[Path]:
    """``name_glob`` (e.g. ``persistentgamedata[123].dat``) in the folder, plain or with REPENTOGON's prefix."""

    return sorted([*folder.glob(name_glob), *folder.glob(REPENTOGON_PREFIX + name_glob)])


def has_saves(folder: Path) -> bool:
    return bool(save_files(folder, "persistentgamedata[123].dat") or save_files(folder, "gamestate[123].dat"))


def save_slots(folder: Path | None = None, *, repentogon: bool | None = None) -> list[Path]:
    """``repentogon``: True only REPENTOGON's own slots, False only the plain ones, None (default) both."""

    folders = [folder] if folder is not None else save_dirs()
    slots = [path for folder in folders for path in save_files(folder, "persistentgamedata[123].dat")]
    if repentogon is None:
        return slots
    return [path for path in slots if path.name.startswith(REPENTOGON_PREFIX) == repentogon]


# (Slot, build) -> the files it was last read from (path, write time, size) and what came out of them. The app asks
# for the progress on nearly every line of its answer to the page -- about twenty times per call, each one reading
# and parsing every save slot -- so the files are only read again once one of them has changed on disk.
_PROGRESS_CACHE: dict[tuple[int | None, bool | None], tuple[tuple, SaveProgress | None]] = {}


def _signature(paths: list[Path]) -> tuple:
    marks = []
    for path in paths:
        try:
            stat = path.stat()
        except OSError:
            continue
        marks.append((str(path), stat.st_mtime_ns, stat.st_size))
    return tuple(marks)


def find_progress(slot: int | None = None, *, repentogon: bool | None = None) -> SaveProgress | None:
    """The save slot asked for, else the one played last. None when there is no readable save.

    "Played last" is the most recently written slot that **has any progress in it**. The game rewrites all three
    slots when it closes, within the same second, so the newest file alone is a coin toss -- and an untouched slot
    read as the player's progress means no unlocks at all, which quietly changes what the generator predicts (seen
    2026-10-17: slot 3 was written last and the corpus lost three Ascent floors).

    ``repentogon``: which half to read. REPENTOGON keeps a **separate** progress of its own
    (``Repentogon/rgon_persistentgamedata<N>.dat``), so "played last" can hand back the other build's unlocks --
    which is how a run has to be judged by the build it was played on, not by whichever half was touched most
    recently (see ``tools/game_dumps._progress``). None (default) keeps the old behaviour: whichever is newest.
    """

    slots = save_slots(repentogon=repentogon)
    if slot is not None:
        slots = [path for path in slots if path.stem.endswith(str(slot))]
    signature = _signature(slots)
    cached = _PROGRESS_CACHE.get((slot, repentogon))
    if cached is not None and cached[0] == signature:
        return cached[1]
    found = []
    for path, _mtime, _size in sorted(signature, key=lambda mark: mark[1], reverse=True):
        try:
            found.append(read_progress(path))
        except (OSError, SaveFileError, struct.error):
            continue
    progress = next((item for item in found if item.achievements), found[0] if found else None)
    _PROGRESS_CACHE[(slot, repentogon)] = (signature, progress)
    return progress


def forget_progress() -> None:
    """Read the saves again on the next ask (a folder was picked, or a test wrote one)."""

    _PROGRESS_CACHE.clear()
