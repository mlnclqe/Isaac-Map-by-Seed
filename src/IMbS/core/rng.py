"""The game's 32-bit xorshift RNG (``RNG`` class in the executable)."""

from __future__ import annotations

import struct

MASK32 = 0xFFFFFFFF

# Shift triples at VA 0x00B1F4C8. Entry 60 is (9, 5, 14) in this executable;
# older public tables list (9, 5, 1).
SHIFT_TRIPLES: tuple[tuple[int, int, int], ...] = (
    (1, 3, 10), (1, 5, 16), (1, 5, 19), (1, 9, 29), (1, 11, 6),
    (1, 11, 16), (1, 19, 3), (1, 21, 20), (1, 27, 27), (2, 5, 15),
    (2, 5, 21), (2, 7, 7), (2, 7, 9), (2, 7, 25), (2, 9, 15),
    (2, 15, 17), (2, 15, 25), (2, 21, 9), (3, 1, 14), (3, 3, 26),
    (3, 3, 28), (3, 3, 29), (3, 5, 20), (3, 5, 22), (3, 5, 25),
    (3, 7, 29), (3, 13, 7), (3, 23, 25), (3, 25, 24), (3, 27, 11),
    (4, 3, 17), (4, 3, 27), (4, 5, 15), (5, 3, 21), (5, 7, 22),
    (5, 9, 7), (5, 9, 28), (5, 9, 31), (5, 13, 6), (5, 15, 17),
    (5, 17, 13), (5, 21, 12), (5, 27, 8), (5, 27, 21), (5, 27, 25),
    (5, 27, 28), (6, 1, 11), (6, 3, 17), (6, 17, 9), (6, 21, 7),
    (6, 21, 13), (7, 1, 9), (7, 1, 18), (7, 1, 25), (7, 13, 25),
    (7, 17, 21), (7, 25, 12), (7, 25, 20), (8, 7, 23), (8, 9, 23),
    (9, 5, 14), (9, 5, 25), (9, 11, 19), (9, 21, 16), (10, 9, 21),
    (10, 9, 25), (11, 7, 12), (11, 7, 16), (11, 17, 13), (11, 21, 13),
    (12, 9, 23), (13, 3, 17), (13, 3, 27), (13, 5, 19), (13, 17, 15),
    (14, 1, 15), (14, 13, 15), (15, 1, 29), (17, 15, 20), (17, 15, 23),
    (17, 15, 26),
)
assert len(SHIFT_TRIPLES) == 81

# Binary32 constant 0x2F7FFFFE that scales a draw into [0, 1).
_FLOAT_SCALE = struct.unpack("<f", struct.pack("<I", 0x2F7FFFFE))[0]


def _to_float32(value: float) -> float:
    return struct.unpack("<f", struct.pack("<f", value))[0]


def _check_uint32(value: int, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{what} must be an integer")
    if not 0 <= value <= MASK32:
        raise ValueError(f"{what} must fit in 32 bits")
    return value


class IsaacRng:
    """Mutable RNG state: the current value and one shift triple.

    ``RNG::SetSeed`` clamps a shift index above 80 to 80; the RNG constructor
    asserts instead, which ``strict=True`` reproduces as an error. A zero state
    never advances in the game (it hits an assertion), so drawing from it raises.
    """

    __slots__ = ("state", "shifts")

    def __init__(self, seed: int, shift_index: int, *, strict: bool = False) -> None:
        _check_uint32(seed, "seed")
        _check_uint32(shift_index, "shift index")
        if strict and shift_index >= len(SHIFT_TRIPLES):
            raise ValueError("shift index must be below 81")
        self.state = seed
        self.shifts = SHIFT_TRIPLES[min(shift_index, 80)]

    def __repr__(self) -> str:
        return f"IsaacRng(state=0x{self.state:08X}, shifts={self.shifts})"

    def next(self) -> int:
        """Advance and return the new 32-bit state."""

        if self.state == 0:
            raise ValueError("a zero RNG state cannot advance")
        a, b, c = self.shifts
        value = self.state
        value ^= value >> a
        value ^= (value << b) & MASK32
        value ^= value >> c
        self.state = value
        return value

    def random_int(self, limit: int) -> int:
        """``RNG::RandomInt``: next() % limit, or 0 for a zero limit (still draws)."""

        _check_uint32(limit, "limit")
        value = self.next()
        return value % limit if limit else 0

    def random_float(self) -> float:
        """``RNG::RandomFloat``: the draw rounded to binary32, scaled, rounded again."""

        return _to_float32(_to_float32(float(self.next())) * _FLOAT_SCALE)
