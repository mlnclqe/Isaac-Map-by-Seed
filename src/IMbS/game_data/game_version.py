"""Version of the installed game, read from the text inside isaac-ng.exe (the game is never started)."""

from __future__ import annotations

import re
from pathlib import Path

from .install import find_game_dir

# The game build all generation rules were checked against.
REFERENCE_VERSION = (1, 9, 7, 17, 460)

_VERSION_TEXT = re.compile(rb"v(\d+)\.(\d+)\.(\d+)\.(\d+)\.J(\d+)")


def version_text(version: tuple[int, ...]) -> str:
    return "v" + ".".join(map(str, version[:4])) + f".J{version[4]}"


def read_game_version(game_dir: Path | str | None = None) -> tuple[int, ...] | None:
    """(major, minor, patch, build, J-number) of the installed game, or None when it cannot be read."""

    game_dir = Path(game_dir) if game_dir is not None else find_game_dir()
    if game_dir is None:
        return None
    try:
        data = (game_dir / "isaac-ng.exe").read_bytes()
    except OSError:
        return None
    match = _VERSION_TEXT.search(data)
    return tuple(int(part) for part in match.groups()) if match else None


def compare_with_reference(version: tuple[int, ...]) -> int:
    """-1 when the game is older than the reference build, 0 when the same, 1 when newer."""

    return (version > REFERENCE_VERSION) - (version < REFERENCE_VERSION)
