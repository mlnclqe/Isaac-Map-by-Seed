"""``bosspools.xml``: which bosses each chapter can roll, with their weights.

The shipped file closes ``<bosspools>`` with ``</pool>``, which the game
accepts but a strict XML parser rejects, so it is read line by line.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass
from pathlib import Path

_POOL_OPEN = re.compile(r'<pool\s+name="([^"]+)"(?:\s+doubletrouble="([^"]+)")?\s*>')
_POOL_EMPTY = re.compile(r'<pool\s+name="([^"]+)"\s*/>')
_BOSS = re.compile(
    r'<boss\s+id="(\d+)"\s+weight="([0-9.]+)"(?:\s+achievement="(-?\d+)")?(?:\s+doubletrouble="(-?\d+)")?\s*/>'
)


def _float32(value: float) -> float:
    return struct.unpack("<f", struct.pack("<f", value))[0]


@dataclass(frozen=True)
class BossEntry:
    boss_id: int
    weight: float  # stored as binary32, like the game
    achievement: int = -1  # -1: always available
    double_trouble_id: int = 0


def parse_boss_pools(text: str) -> dict[str, tuple[BossEntry, ...]]:
    """Pool name (e.g. ``"basement"``, ``"burning basement"``) -> entries in file order."""

    pools: dict[str, list[BossEntry]] = {}
    current: list[BossEntry] | None = None
    for line in text.splitlines():
        if match := _POOL_EMPTY.search(line):
            pools[match.group(1)] = []
            current = None
        elif match := _POOL_OPEN.search(line):
            current = pools[match.group(1)] = []
        elif (match := _BOSS.search(line)) and current is not None:
            boss_id, weight, achievement, double_trouble = match.groups()
            current.append(
                BossEntry(
                    boss_id=int(boss_id),
                    weight=_float32(float(weight)),
                    achievement=int(achievement) if achievement else -1,
                    double_trouble_id=int(double_trouble) if double_trouble else 0,
                )
            )
    return {name: tuple(entries) for name, entries in pools.items()}


def parse_double_trouble(text: str) -> dict[str, int]:
    """Pool name -> first variant of its Double Trouble arenas (``doubletrouble="3700"``); pools without one are left out."""

    return {match.group(1): int(match.group(2)) for match in _POOL_OPEN.finditer(text) if match.group(2)}


def load_boss_pools(path: Path | str) -> dict[str, tuple[BossEntry, ...]]:
    return parse_boss_pools(Path(path).read_text(encoding="utf-8"))


def load_double_trouble(path: Path | str) -> dict[str, int]:
    return parse_double_trouble(Path(path).read_text(encoding="utf-8"))
