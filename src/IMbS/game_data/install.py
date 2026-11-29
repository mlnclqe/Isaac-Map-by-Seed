"""Finding the game installation (read only; the game is never started).

Search order: the ``ISAAC_GAME_ROOT`` environment variable, the folder the user
picked earlier (``cache/game_folder.json``), then every Steam library.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from ..paths import DATA_DIR as PROJECT_DIR
SAVED_GAME_DIR = PROJECT_DIR / "cache" / "game_folder.json"
STEAM_GAME_DIR = Path("steamapps") / "common" / "The Binding of Isaac Rebirth"
ENV_VAR = "ISAAC_GAME_ROOT"
# Repentance+ keeps its room lists, boss pools and minimap icons in these archives.
MARKER_ARCHIVE = Path("resources") / "packed" / "afterbirthp.a"


def is_game_dir(path: Path | str) -> bool:
    return (Path(path) / MARKER_ARCHIVE).is_file()


def game_dir_from_selection(path: Path | str) -> Path | None:
    """The game folder for a picked file or folder (isaac-ng.exe, the game folder, resources or packed)."""

    path = Path(path)
    for candidate in [path, *list(path.parents)[:4]]:
        if candidate.is_dir() and is_game_dir(candidate):
            return candidate
    return None


def remember_game_dir(path: Path | str) -> None:
    SAVED_GAME_DIR.parent.mkdir(parents=True, exist_ok=True)
    SAVED_GAME_DIR.write_text(json.dumps({"game_dir": str(Path(path))}, ensure_ascii=False), encoding="utf-8")


def forget_game_dir() -> None:
    """Back to finding the game automatically (Steam libraries)."""

    SAVED_GAME_DIR.unlink(missing_ok=True)


def saved_game_dir() -> Path | None:
    try:
        folder = Path(json.loads(SAVED_GAME_DIR.read_text(encoding="utf-8"))["game_dir"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return folder if is_game_dir(folder) else None


def _steam_dirs() -> list[Path]:
    dirs = [Path(r"C:\Program Files (x86)\Steam")]
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            dirs.insert(0, Path(winreg.QueryValueEx(key, "SteamPath")[0]))
    except (ImportError, OSError):
        pass
    return dirs


def _library_dirs(steam: Path) -> list[Path]:
    found = [steam]
    try:
        text = (steam / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return found
    for line in text.splitlines():
        parts = line.strip().split('"')
        if len(parts) >= 4 and parts[1] == "path":
            found.append(Path(parts[3].replace("\\\\", "\\")))
    return found


def steam_game_dir() -> Path | None:
    for steam in _steam_dirs():
        for library in _library_dirs(steam):
            if is_game_dir(library / STEAM_GAME_DIR):
                return library / STEAM_GAME_DIR
    return None


def find_game_dir() -> Path | None:
    if os.environ.get(ENV_VAR):
        from_env = game_dir_from_selection(os.environ[ENV_VAR])
        if from_env is not None:
            return from_env
    return saved_game_dir() or steam_game_dir()


def packed_dir(game_dir: Path | None = None) -> Path | None:
    game_dir = game_dir or find_game_dir()
    return None if game_dir is None else game_dir / "resources" / "packed"
