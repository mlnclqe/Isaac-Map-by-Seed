"""One floor: repeat layout attempts until every room has a layout (``Level::generate_dungeon``)."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..core.rng import IsaacRng
from .bosses import BossPools
from .floor_start import FloorStart
from .grid import RoomShape
from .layout import LayoutRoom, LevelGenerator
from .normal_rooms import fill_normal_rooms
from .plan import FloorPlan, FloorRoom
from .room_pool import RoomCatalog, RoomWeights
from .special_rooms import (AttemptFailed, FloorRules, SpecialRoomPlacer, SpecialRooms,
                            place_broken_glasses, place_surprise_minibosses)

# The game retries without a limit (its target room count grows every 10 failures). A crowded XL alt floor can need
# more than 100 attempts (G4NA Downpour XL with 5 coins: 114), so the cap only guards against a real endless loop.
MAX_ATTEMPTS = 1000
LEVEL_RNG_SHIFT = 35


class FloorNotGenerated(RuntimeError):
    """No attempt was accepted. ``attempts`` keeps every attempt's outcome, so the reason can be counted."""

    def __init__(self, message: str, attempts: "list[AttemptRecord]" | None = None) -> None:
        super().__init__(message)
        self.attempts = attempts or []


@dataclass
class RunState:
    """What carries over from floor to floor within a run."""

    run_seed: int
    weights: RoomWeights = field(default_factory=RoomWeights)
    bosses: BossPools | None = None
    used_bits: set[int] = field(default_factory=set)

    def __post_init__(self) -> None:
        if self.bosses is None:
            self.bosses = BossPools(self.run_seed)


@dataclass(frozen=True)
class AttemptRecord:
    outcome: str  # "accepted" or the step that failed
    layout_usable: bool
    target_room_count: int
    level_rng_start: int
    level_rng_end: int
    generator_rng_start: int
    generator_rng_end: int


@dataclass
class FloorResult:
    start: FloorStart
    rules: FloorRules
    plan: FloorPlan
    specials: SpecialRooms
    attempts: list[AttemptRecord]
    boss_pool_state: int

    @property
    def rooms(self) -> list[FloorRoom]:
        return self.plan.rooms

    @property
    def ghost_rooms(self) -> list[FloorRoom]:
        """Descriptors a later room was added on top of: off the map, but in the game's room list (``FloorPlan.ghosts``)."""

        return self.plan.ghosts

    @property
    def room_map(self) -> list[int]:
        return self.plan.room_map


def generate_floor(run: RunState, start: FloorStart, rules: FloorRules, catalog: RoomCatalog) -> FloorResult:
    generator = LevelGenerator(start.generator_seed)
    generator.is_xl = start.is_xl
    generator.keeps_above_start_free = start.level_stage == 11
    generator.is_void = start.level_stage == 12
    level_rng = IsaacRng(start.generator_seed, LEVEL_RNG_SHIFT, strict=True)
    target = start.target_room_count
    attempts: list[AttemptRecord] = []

    for number in range(1, MAX_ATTEMPTS + 1):
        run.bosses.begin_attempt()
        level_start, generator_start, attempt_target = level_rng.state, generator.rng.state, target
        generator.blocked[:] = [False] * len(generator.blocked)
        for cell in rules.blocked_cells:
            generator.blocked[cell] = True
        generator.generate(target, start.required_dead_ends, start.allowed_shapes, LayoutRoom(6, 6, RoomShape.ROOMSHAPE_1x1))
        usable = len(generator.dead_ends) >= start.required_dead_ends
        outcome, plan, specials = "Topology dead-end requirement", None, None
        if usable:
            plan = FloorPlan.from_generator(generator, level_rng)
            try:
                specials = SpecialRoomPlacer(plan, rules, catalog, run.weights, run.bosses, run.used_bits).place_all()
                outcome = "accepted" if fill_normal_rooms(plan, rules, catalog, run.weights) else "Late ROOM_DEFAULT RoomConfig"
                if outcome == "accepted":
                    # Last of all, and only on the attempt that is kept: a Shop or a Secret Room can be turned into
                    # a Greed room. It comes after the layout is final, which is why it moves nothing.
                    place_surprise_minibosses(plan, rules, specials, catalog, run.weights, run.used_bits)
                    # Broken Glasses works the same way round: the room keeps its place and its variant, and the
                    # layout it is built from comes from the next subtype up.
                    place_broken_glasses(plan, rules, specials, catalog, run.weights)
            except AttemptFailed as failure:
                outcome = failure.step
        elif number >= 10 and number % 5 == 0 and target < 64:
            target += 1  # keep failing to find dead ends: ask for a slightly bigger floor

        attempts.append(AttemptRecord(outcome, usable, attempt_target, level_start, level_rng.state, generator_start, generator.rng.state))
        if outcome == "accepted":
            run.bosses.commit_floor()
            return FloorResult(start, rules, plan, specials, attempts, run.bosses.rngs[rules.room_stage].state)
    raise FloorNotGenerated(f"no accepted layout for level stage {start.level_stage} in {MAX_ATTEMPTS} attempts",
                            attempts)
