"""Run seeds: the ``XXXX XXXX`` text form, per-stage seeds and stage types."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Callable, Iterator

from .rng import MASK32, IsaacRng

SEED_ALPHABET = "ABCDEFGHJKLMNPQRSTWXYZ01234V6789"
_SEED_XOR = 0x0FEF7FFD
_ALPHABET_INDEX = {char: index for index, char in enumerate(SEED_ALPHABET)}

STAGE_COUNT = 14  # LevelStage slots 0..13
_STAGE_SEQUENCE_SHIFT = 27  # Seeds::set_start_seed

# StageType values.
STAGE_TYPE_ORIGINAL = 0
STAGE_TYPE_WOTL = 1
STAGE_TYPE_AFTERBIRTH = 2
STAGE_TYPE_REPENTANCE = 4
STAGE_TYPE_REPENTANCE_B = 5


class InvalidSeedError(ValueError):
    """The text is not a valid run seed."""


# Not a seed the game can give out (O is not even in the alphabet): the app shows its sprite catalogue instead of a
# floor (``app.sprite_catalog``). It decodes to a number of its own so everything downstream keeps working.
CATALOG_SEED_TEXT = "TEST MOBS"
CATALOG_SEED = 0x7E57B055


def _check_run_seed(seed: int) -> int:
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise TypeError("run seed must be an integer")
    if not 1 <= seed <= MASK32:
        raise ValueError("run seed must be in 1..0xFFFFFFFF")
    return seed


def seed_checksum(seed: int) -> int:
    """The 8-bit checksum stored in the last characters of a seed."""

    _check_run_seed(seed)
    checksum = 0
    while seed:
        checksum = (checksum + (seed & 0xFF)) & 0xFF
        seed >>= 5
        checksum = ((checksum << 1) | (checksum >> 7)) & 0xFF
    return checksum


def encode_seed(seed: int) -> str:
    """Run seed number -> ``XXXX XXXX`` (``Seed2String``)."""

    bits = ((_check_run_seed(seed) ^ _SEED_XOR) << 8) | seed_checksum(seed)
    text = "".join(SEED_ALPHABET[(bits >> shift) & 0x1F] for shift in range(35, -1, -5))
    return f"{text[:4]} {text[4:]}"


def decode_seed(text: str) -> int:
    """``XXXX XXXX`` -> run seed number (``String2Seed``), with the checksum verified."""

    if not isinstance(text, str):
        raise TypeError("seed text must be a string")
    if text == CATALOG_SEED_TEXT:
        return CATALOG_SEED
    if len(text) != 9 or text[4] != " ":
        raise InvalidSeedError("seed must look like 'XXXX XXXX'")
    bits = 0
    for position, char in enumerate(text):
        if position == 4:
            continue
        if char not in _ALPHABET_INDEX:
            raise InvalidSeedError(f"invalid seed character {char!r} at position {position}")
        bits = (bits << 5) | _ALPHABET_INDEX[char]
    seed = ((bits >> 8) ^ _SEED_XOR) & MASK32
    if seed == 0:
        raise InvalidSeedError("seed 0 is reserved")
    if seed_checksum(seed) != bits & 0xFF:
        raise InvalidSeedError("seed checksum mismatch")
    return seed


def is_valid_seed(text: object) -> bool:
    try:
        decode_seed(text)  # type: ignore[arg-type]
    except (InvalidSeedError, TypeError):
        return False
    return True


def stage_seeds(run_seed: int, reseeds: int | None = None) -> tuple[int, ...]:
    """The 14 per-stage seeds precomputed at run start; ``reseeds`` R Key uses later (default: the ``reseeded`` block
    this runs in, else none)."""

    rng = IsaacRng(_check_run_seed(run_seed), _STAGE_SEQUENCE_SHIFT, strict=True)
    seeds = tuple(rng.next() for _ in range(STAGE_COUNT))
    for _ in range(_RESEEDS.get() if reseeds is None else reseeds):
        seeds = tuple(IsaacRng(seed, _RESEED_SHIFT).next() for seed in seeds)
    steps = _SLOT_STEPS.get()
    if steps:
        stepped = list(seeds)
        for slot, count in steps:
            for _ in range(count):
                stepped[slot] = IsaacRng(stepped[slot], _RESEED_SHIFT).next()
        seeds = tuple(stepped)
    return seeds


# R Key restarts the run at Basement I with the same start seed but every stage seed stepped once by
# RNG(seed, 39) (all five floors of G36A T0JJ after an R Key match only this way).
_RESEED_SHIFT = 39
_RESEEDS: ContextVar[int] = ContextVar("reseeds", default=0)


@contextmanager
def reseeded(count: int) -> Iterator[None]:
    """Stage seeds inside the block are those after ``count`` R Key uses."""

    token = _RESEEDS.set(count)
    try:
        yield
    finally:
        _RESEEDS.reset(token)


# A Dice Room's five pips make the floor again: only the stage-seed slot the floor uses is stepped, once per use, by
# the same RNG(seed, 39) (G7A7 HALV Ashpit I: the rooms entered after the dice match only this way, and Mines II's
# dump shows slot 4 stepped once while every other slot kept its value).
_SLOT_STEPS: ContextVar[tuple[tuple[int, int], ...]] = ContextVar("slot_steps", default=())


@contextmanager
def stepped_slot(slot: int, count: int) -> Iterator[None]:
    """Stage seeds inside the block have ``slot`` stepped ``count`` more times (Dice Room rerolls of that floor)."""

    token = _SLOT_STEPS.set(_SLOT_STEPS.get() + ((slot, count),))
    try:
        yield
    finally:
        _SLOT_STEPS.reset(token)


def _check_stage(level_stage: int) -> int:
    if isinstance(level_stage, bool) or not isinstance(level_stage, int):
        raise TypeError("level stage must be an integer")
    if not 0 <= level_stage < STAGE_COUNT:
        raise ValueError("level stage must be in 0..13")
    return level_stage


def stage_seed(run_seed: int, level_stage: int) -> int:
    return stage_seeds(run_seed)[_check_stage(level_stage)]


def floor_seed_slot(level_stage: int, stage_type: int) -> int:
    """Stage-seed slot used by ``Level::Init``: alt (Repentance) floors take the next slot."""

    _check_stage(level_stage)
    if isinstance(stage_type, bool) or not isinstance(stage_type, int):
        raise TypeError("stage type must be an integer")
    if not 0 <= stage_type <= STAGE_TYPE_REPENTANCE_B:
        raise ValueError("stage type must be in 0..5")
    is_alt = stage_type in (STAGE_TYPE_REPENTANCE, STAGE_TYPE_REPENTANCE_B)
    return min(level_stage + is_alt, STAGE_COUNT - 1)


def floor_stage_seed(run_seed: int, level_stage: int, stage_type: int) -> int:
    return stage_seed(run_seed, floor_seed_slot(level_stage, stage_type))


def predict_stage_type(run_seed: int, level_stage: int, *, alt_path: bool = False,
                       unlocked: Callable[[int, int], bool] | None = None) -> int:
    """Which variant of a chapter the floor is.

    Main path: stage seed % 3 == 0 -> Afterbirth, else even -> Wrath of the Lamb,
    else Original (the game checks 3 before 2). Alt path: Womb stages are always
    Repentance (Corpse); otherwise the next stage seed // 2 decides between
    Repentance (odd) and Repentance B (even).

    ``unlocked(level_stage, stage_type)``: whether the save has that variant (exe 0x346D2A..0x347045); a locked one
    leaves the floor at the variant chosen before it. None: every variant unlocked.
    """

    allowed = unlocked or (lambda _level, _type: True)
    if alt_path:
        if level_stage in (7, 8):
            return STAGE_TYPE_REPENTANCE
        half = stage_seed(run_seed, level_stage + 1) // 2
        if half % 2 == 0 and allowed(level_stage, STAGE_TYPE_REPENTANCE_B):
            return STAGE_TYPE_REPENTANCE_B
        return STAGE_TYPE_REPENTANCE
    seed = stage_seed(run_seed, level_stage)
    stage_type = STAGE_TYPE_ORIGINAL
    if seed % 2 == 0 and allowed(level_stage, STAGE_TYPE_WOTL):
        stage_type = STAGE_TYPE_WOTL
    if seed % 3 == 0 and allowed(level_stage, STAGE_TYPE_AFTERBIRTH):
        stage_type = STAGE_TYPE_AFTERBIRTH
    return stage_type
