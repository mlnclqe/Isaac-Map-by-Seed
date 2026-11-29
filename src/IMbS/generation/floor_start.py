"""Values ``Level::Init`` / ``Level::generate_dungeon`` compute before rooms are placed.

One formula covers every chapter floor (stage type 0-2) and alt-path floor
(stage type 4/5, Downpour..Gehenna).
"""

from __future__ import annotations

from dataclasses import dataclass

from ..core.profile import GenerationProfile, resolve_profile
from ..core.rng import IsaacRng
from ..core.seeds import floor_seed_slot, stage_seed

LEVEL_RNG_SHIFT = 35

# Curse bits (LevelCurse).
CURSE_DARKNESS = 0x01
CURSE_LABYRINTH = 0x02
CURSE_LOST = 0x04
CURSE_UNKNOWN = 0x08
CURSE_MAZE = 0x20
CURSE_BLIND = 0x40
_CURSE_BY_ROLL = (CURSE_LABYRINTH, CURSE_LOST, CURSE_DARKNESS, CURSE_UNKNOWN, CURSE_MAZE, CURSE_BLIND)

ALL_ROOM_SHAPES = sum(1 << shape for shape in range(1, 13))
START_GRID_INDEX = 84  # the middle of the 13x13 grid
# RoomConfig stage (which .stb) of chapter floors; stage-type variants
# (Cellar, Burning Basement) are chosen by the floor definition.
_CHAPTER_ROOM_STAGE = {1: 1, 2: 1, 3: 4, 4: 4, 5: 7, 6: 7, 7: 10, 8: 10}
VOID_STAGE, VOID_ROOM_STAGE = 12, 26
HOME_LEVEL = 13
_VOID_ROOMS, _VOID_ROOM_ROLL, _VOID_DEAD_ENDS = 50, 5, 2


@dataclass(frozen=True)
class FloorStart:
    level_stage: int
    stage_type: int
    stage_seed: int
    level_rng_draws: tuple[int, int, int, int]
    curse_mask: int
    target_room_count: int
    required_dead_ends: int
    generator_seed: int
    room_config_stage: int
    room_difficulty_range: tuple[int, int]
    allowed_shapes: int = ALL_ROOM_SHAPES

    @property
    def is_xl(self) -> bool:
        return bool(self.curse_mask & CURSE_LABYRINTH)


def room_difficulty_range(difficulty: str, level_stage: int, is_xl: bool) -> tuple[int, int]:
    """Ordinary-room difficulties (exe 0x341275): odd stages take the easier half, even stages the harder one;
    XL floors and stage 9 on take the whole span."""

    hard = difficulty == "HARD"
    if level_stage == VOID_STAGE:
        return (5, 15)  # exe 0x341364, either difficulty (the room picks then allow up to 20, room_pool)
    if is_xl or level_stage >= 9:
        return (5, 15) if hard else (1, 10)
    if level_stage % 2 == 0:
        return (10, 15) if hard else (5, 10)
    return (5, 10) if hard else (1, 5)


def labyrinth_allowed(level_stage: int, *, game_mode: int = 0, transition_id: int = 0) -> bool:
    """``Level::can_apply_labyrinth``: odd stages below 8, not in modes 2/3 or after transition 0x2C."""

    return transition_id != 0x2C and level_stage % 2 == 1 and level_stage < 8 and game_mode not in (2, 3)


def derive_floor_start(
    run_seed: int,
    level_stage: int,
    stage_type: int,
    difficulty: str,
    profile: GenerationProfile | str | None = None,
    *,
    black_candle: bool = False,
    voodoo_head: bool = False,
    greed: bool = False,
) -> FloorStart:
    """``black_candle``: a player holds Black Candle (collectible 260), so the curse roll is not even drawn
    (exe 0x344EE3) and the Hard room bonus takes the first draw of the side RNG.

    ``voodoo_head``: a player holds Voodoo Head (599), which adds a second Curse Room, so the floor needs one more
    dead end (exe 0x3411A6 asks ``AnyoneHasCollectible(0x257)`` right where the count is built)."""

    if difficulty not in ("NORMAL", "HARD"):
        raise ValueError("difficulty must be NORMAL or HARD")
    alt_path = stage_type in (4, 5)
    if alt_path and not 1 <= level_stage <= 8:
        raise ValueError("alt-path floors are level stages 1..8")

    seed = stage_seed(run_seed, floor_seed_slot(level_stage, stage_type))
    level_rng = IsaacRng(seed, LEVEL_RNG_SHIFT, strict=True)
    first, second = level_rng.next(), level_rng.next()
    # A copy of the level RNG taken here owns the curse roll and the Hard bonus.
    side_rng = IsaacRng(second, LEVEL_RNG_SHIFT)

    curse_mask = 0
    profile = resolve_profile(profile)
    # Before "Everything Is Terrible!!!" level 1 has no curse roll at all (exe 0x344E54): the draw is not made either.
    # Home (level 13) skips the curse roll (exe 0x344E7E); its rooms still come from the same level draws.
    rolls_curse = not black_candle and (level_stage != 1 or profile.first_floor_curses) and level_stage != HOME_LEVEL
    if rolls_curse and side_rng.next() % profile.curse_rate(difficulty) == 0:
        curse = _CURSE_BY_ROLL[side_rng.next() % 6]
        # A curse that can't apply leaves none: Labyrinth where the floor can't be XL, Lost and Maze in Greed (0x344F8F).
        if curse == CURSE_LABYRINTH:
            allowed = labyrinth_allowed(level_stage, game_mode=2 if greed else 0)
        else:
            allowed = not (greed and curse in (CURSE_LOST, CURSE_MAZE))
        if allowed:
            curse_mask = curse
    is_xl = bool(curse_mask & CURSE_LABYRINTH)

    third = level_rng.next()
    room_count = min(level_stage * 10 // 3 + 5 + (third & 1), 20)
    # Alt floors 2 and 4 (and 1/3 when they are XL) are the first halves of a
    # merged chapter: three rooms fewer and one more dead end.
    half_chapter = alt_path and (level_stage in (2, 4) or (level_stage in (1, 3) and is_xl))
    if half_chapter:
        room_count -= 3
    if is_xl:
        room_count = min(room_count * 18 // 10, 45)
    elif curse_mask & CURSE_LOST:
        room_count += 4
    if level_stage == VOID_STAGE:
        # The Void: 50..54 rooms from one more level draw (exe 0x341018), whatever came before.
        room_count = _VOID_ROOMS + level_rng.next() % _VOID_ROOM_ROLL
    hard_roll = side_rng.next()
    if difficulty == "HARD":
        room_count += 2 + (hard_roll & 1)
    fourth = level_rng.next()

    dead_ends = 5 + (level_stage != 1) + is_xl + half_chapter + voodoo_head
    if level_stage == VOID_STAGE:
        dead_ends += _VOID_DEAD_ENDS  # room for the extra boss rooms (exe 0x341199)

    if level_stage == VOID_STAGE:
        room_stage = VOID_ROOM_STAGE
    elif alt_path:
        room_stage = ((level_stage - 1) & ~1) + 27 if stage_type == 4 else ((level_stage - 1) >> 1) * 2 + 28
    else:
        room_stage = _CHAPTER_ROOM_STAGE.get(level_stage, 0)

    difficulty_range = room_difficulty_range(difficulty, level_stage, is_xl)

    return FloorStart(
        level_stage=level_stage,
        stage_type=stage_type,
        stage_seed=seed,
        level_rng_draws=(first, second, third, fourth),
        curse_mask=curse_mask,
        target_room_count=room_count,
        required_dead_ends=dead_ends,
        generator_seed=fourth,
        room_config_stage=room_stage,
        room_difficulty_range=difficulty_range,
        allowed_shapes=allowed_shapes_for(level_stage, stage_type),
    )


_IIV = 5  # ROOMSHAPE_IIV, the two-cell narrow vertical corridor


def allowed_shapes_for(level_stage: int, stage_type: int) -> int:
    """The Dark Room never grows an IIV corridor, though the Chest beside it does.

    Measured on the layout walks the mod records: 0 of 711 Dark Room rooms are IIV against 2 of 354 Chest ones, and
    forbidding it only there takes the walk from 2508/2772 rooms to 2694/2772 (forbidding it on both drops to 2631).
    """

    if level_stage == 11 and stage_type == 0:
        return ALL_ROOM_SHAPES & ~(1 << _IIV)
    return ALL_ROOM_SHAPES
