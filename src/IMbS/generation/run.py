"""Supported floors and the public entry point: seed + difficulty + floor -> generated floor.

Chapter floors are generated after replaying every earlier chapter floor of the
run (boss pools and used-room bits carry over; room weights restart every floor). Alt-path floors
are generated directly from the run seed.
"""

from __future__ import annotations

import copy
import threading
import time
from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence

from ..core.profile import GenerationProfile, resolve_profile
from ..core.progress import FULL_PROGRESS, SaveProgress
from ..core.seeds import (STAGE_TYPE_REPENTANCE, decode_seed, encode_seed, floor_seed_slot, predict_stage_type,
                          reseeded, stage_seeds, stepped_slot)
from ..game_data.resources import GameResources
from .blue_womb import generate_blue_womb
from .home import HOME_LEVEL, HOME_STAGE, generate_home
from .ascent import ASCENT_STAGE, generate_ascent

ASCENT_PREFIX = "Ascent "  # "Ascent Depths II": that floor on the way back up
ASCENT_FLOORS = tuple(f"{ASCENT_PREFIX}{name}" for name in
                      ("Mausoleum II", "Gehenna II", "Depths II", "Depths I", "Caves II", "Caves I", "Basement II",
                       "Basement I"))
from .greed import generate_greed
from .bosses import BossUnlocks
from .floor import FloorResult, RunState, generate_floor
from .floor_start import derive_floor_start
from .room_pool import VOID_ROOM_STAGE, VOID_STAGES, RoomCatalog, f32, room_entries
from .special_rooms import (BACKWARDS_PATH_BIT, BLACK_CANDLE, GENERATION_BITS as _GENERATION_BITS, VOODOO_HEAD,
                            FloorRules, PlayerState, lens_planetarium_step)

DIFFICULTIES = ("NORMAL", "HARD")


class UnsupportedFloor(ValueError):
    pass


class LabyrinthNotSupported(RuntimeError):
    """The asked floor does not exist: the first floor of its chapter is XL (Curse of the Labyrinth) on this seed.

    (The name is kept from when XL floors were not generated at all.)"""

    def __init__(self, floor: str, skipped: str | None = None) -> None:
        text = f"{floor} is XL on this seed" + (f", so there is no {skipped}" if skipped else "")
        super().__init__(text)
        self.floor = floor
        self.skipped = skipped


@dataclass(frozen=True)
class FloorDefinition:
    name: str
    slug: str
    level_stage: int
    alt_path_type: int  # 0 for chapter floors, otherwise the fixed stage type 4 or 5
    room_stage: int
    boss_pool: str
    chain: tuple[str, ...]  # floors generated before this one (chapter floors)
    xl_checked: tuple[str, ...]  # floors whose XL roll makes this floor unsupported
    fixed_stage_type: int | None = None  # floors past the Womb: the route, not the seed, picks Sheol or Cathedral

    @property
    def alt_path(self) -> bool:
        return self.alt_path_type != 0


_CHAPTER = (
    ("Basement I", "basement1", 1, 1, "basement"),
    ("Basement II", "basement2", 2, 1, "basement"),
    ("Caves I", "caves1", 3, 4, "caves"),
    ("Caves II", "caves2", 4, 4, "caves"),
    ("Depths I", "depths1", 5, 7, "depths"),
    ("Depths II", "depths2", 6, 7, "depths"),
    ("Womb I", "womb1", 7, 10, "womb"),
    ("Womb II", "womb2", 8, 10, "womb"),
)
# Alt-path chapters: (stage type 4 name, stage type 5 name, first level). Both floors of a chapter can be either
# kind; the seed decides which one a level has (predict_stage_type(..., alt_path=True)).
_ALT_CHAPTERS = (("Downpour", "Dross", 1), ("Mines", "Ashpit", 3), ("Mausoleum", "Gehenna", 5))
# Old names of the second alt floors, kept so saved settings and exports still resolve.
FLOOR_ALIASES = {"Dross": "Dross II", "Ashpit": "Ashpit II", "Gehenna": "Gehenna II"}

FLOORS: dict[str, FloorDefinition] = {}
for _position, (_name, _slug, _level, _stage, _pool) in enumerate(_CHAPTER):
    _earlier = tuple(entry[0] for entry in _CHAPTER[:_position])
    FLOORS[_name] = FloorDefinition(
        _name, _slug, _level, 0, _stage, _pool, _earlier,
        tuple(name for name in _earlier + (_name,) if name in ("Basement I", "Caves I", "Depths I", "Womb I")),
    )
for _first_name, _second_name, _first_level in _ALT_CHAPTERS:
    for _half, _numeral in ((0, "I"), (1, "II")):
        _level = _first_level + _half
        for _type, _chapter in ((4, _first_name), (5, _second_name)):
            _name = f"{_chapter} {_numeral}"
            _stage = ((_level - 1) & ~1) + 27 if _type == 4 else ((_level - 1) >> 1) * 2 + 28
            # Default chain: the main-path floors below; a known route (the history) replaces it.
            _earlier = tuple(entry[0] for entry in _CHAPTER if entry[2] < _level)
            FLOORS[_name] = FloorDefinition(_name, f"{_chapter.lower()}{_half + 1}", _level, _type, _stage,
                                            _chapter.lower(), _earlier, ())
_MAIN = tuple(entry[0] for entry in _CHAPTER)
FLOORS["Corpse I"] = FloorDefinition("Corpse I", "corpse1", 7, 4, 33, "corpse", _MAIN[:6], ())
FLOORS["Corpse II"] = FloorDefinition("Corpse II", "corpse2", 8, 4, 33, "corpse", _MAIN[:6] + ("Corpse I",), ())
# Past the Womb: (name, slug, level, stage type, RoomConfig stage, boss pool, default route).
_LATE = (
    ("Blue Womb", "bluewomb", 9, 0, 13, "blue womb", _MAIN),
    ("Sheol", "sheol", 10, 0, 14, "sheol", _MAIN),
    ("Cathedral", "cathedral", 10, 1, 15, "cathedral", _MAIN),
    ("Dark Room", "darkroom", 11, 0, 16, "dark room", _MAIN + ("Sheol",)),
    ("The Chest", "chest", 11, 1, 17, "chest", _MAIN + ("Cathedral",)),
)
for _name, _slug, _level, _type, _stage, _pool, _earlier in _LATE:
    FLOORS[_name] = FloorDefinition(_name, _slug, _level, 0, _stage, _pool, _earlier, (), _type)
# The Void: rooms of every floor list (room_pool.VOID_STAGES), Delirium plus 5..8 bosses of earlier chapters.
# Matches all six dumped Void floors.
FLOORS["The Void"] = FloorDefinition("The Void", "void", 12, 0, VOID_ROOM_STAGE, "void", _MAIN, (), 0)
# Home: a fixed map from 35.home.stb (generation.home), checked against three dumps.
FLOORS["Home"] = FloorDefinition("Home", "home", 13, 0, HOME_STAGE, "", _MAIN, (), 0)

# Greed / Greedier: one floor per chapter (Greed stage 1..7), rooms from rooms/greed/ (generation.greed).
GREED_DIFFICULTIES = ("GREED", "GREEDIER")
_GREED = (
    ("Basement I", "greed_basement", 1, 1), ("Caves I", "greed_caves", 2, 4), ("Depths I", "greed_depths", 3, 7),
    ("Womb I", "greed_womb", 4, 10), ("Sheol", "greed_sheol", 5, 14), ("The Shop", "greed_shop", 6, 24),
    ("Ultra Greed", "greed_ultra", 7, 25),
)
GREED_FLOORS = {name: FloorDefinition(name, slug, stage, 0, room_stage, "", (), ()) for name, slug, stage, room_stage in _GREED}
# A floor list choice -> the Greed floor of that chapter ("Caves II" is the one Caves floor of Greed).
_GREED_ALIASES = {"Basement II": "Basement I", "Caves II": "Caves I", "Depths II": "Depths I", "Womb II": "Womb I"}


def greed_floor_for(name: str) -> str | None:
    name = _GREED_ALIASES.get(name, name)
    return name if name in GREED_FLOORS else None


def greed_floor_for_stage(level_stage: int) -> str | None:
    return next((floor.name for floor in GREED_FLOORS.values() if floor.level_stage == level_stage), None)


# A Void room looks like the floor its layout comes from: RoomConfig stage -> (floor name, stage type) for drawing.
_VOID_ROOM_LOOK = {
    1: ("Basement I", 0), 2: ("Basement I", 1), 3: ("Basement I", 2), 4: ("Caves I", 0), 5: ("Caves I", 1),
    6: ("Caves I", 2), 7: ("Depths I", 0), 8: ("Depths I", 1), 9: ("Depths I", 2), 10: ("Womb I", 0), 11: ("Womb I", 1),
    12: ("Womb I", 2), 14: ("Sheol", 0), 15: ("Cathedral", 1), 16: ("Dark Room", 0), 17: ("The Chest", 1),
}


def room_look(floor: "GeneratedFloor", room) -> tuple[str, int]:
    """The floor name and stage type a room is drawn with (its own floor's on The Void)."""

    if floor.floor.level_stage == 12 and room.entry is not None:
        return _VOID_ROOM_LOOK.get(room.entry.key.stage, ("Dark Room", 0))
    return floor.floor.name, floor.stage_type


def floor_for_stage(level_stage: int, stage_type: int) -> str | None:
    """The floor name for the game's (level stage, stage type): (2, 5) -> "Dross II", (10, 1) -> "Cathedral"."""

    for floor in FLOORS.values():
        if floor.level_stage != level_stage:
            continue
        if stage_type in (4, 5):
            if floor.alt_path_type == stage_type:
                return floor.name
        elif floor.fixed_stage_type is not None:
            if floor.fixed_stage_type == stage_type:
                return floor.name
        elif not floor.alt_path:
            return floor.name  # chapter floors: stage types 0-2 are looks of the same floor
    return None


def stage_type_for(run_seed: int, level_stage: int, *, alt_path: bool = False,
                   progress: SaveProgress = FULL_PROGRESS) -> int:
    """The floor variant this seed gives at that level, with the variants the save has not unlocked left out."""

    unlocked = None if progress.achievements is None else progress.stage_type_unlocked
    return predict_stage_type(run_seed, level_stage, alt_path=alt_path, unlocked=unlocked)


def variant_floor_name(run_seed: int, name: str, progress: SaveProgress = FULL_PROGRESS) -> str:
    """The name this seed's floor is known by before it is built: "Caves II" -> "Catacombs II" where the seed gives
    the Catacombs. The alt path and the floors with a fixed look keep their names (``GeneratedFloor.display_name``
    says the same once the floor exists, XL included)."""

    floor = FLOORS.get(FLOOR_ALIASES.get(name, name))
    if floor is None or floor.alt_path or floor.fixed_stage_type is not None or " " not in floor.name:
        return name
    chapter, numeral = floor.name.rsplit(" ", 1)
    stage_type = stage_type_for(run_seed, floor.level_stage, progress=progress)
    return f"{_VARIANT_NAMES.get((floor.room_stage, stage_type), chapter)} {numeral}"


def alt_floor_for(run_seed: int, name: str, progress: SaveProgress = FULL_PROGRESS) -> str:
    """The alt floor this seed really has at that level: "Downpour I" on a Dross I seed gives "Dross I"."""

    name = FLOOR_ALIASES.get(name, name)
    floor = FLOORS.get(name)
    if floor is None or not floor.alt_path:
        return name
    kind = stage_type_for(run_seed, floor.level_stage, alt_path=True, progress=progress)
    if kind == floor.alt_path_type:
        return name
    return next(other.name for other in FLOORS.values()
                if other.alt_path and other.level_stage == floor.level_stage and other.alt_path_type == kind)

# Planetarium chance on entering each chapter floor with no treasure room visited yet:
# binary32 of (stage - 1) * 0.2 + 0.01. Womb floors never roll it.
_PLANETARIUM_CHANCE = {1: 0.01, 2: 0.21000000834465027, 3: 0.4099999964237213, 4: 0.6100000143051147,
                       5: 0.8100000023841858, 6: 1.0099999904632568, 7: 1.2099999, 8: 1.4099999}


@dataclass(frozen=True)
class FloorVisits:
    """What the player entered on one floor that changes later floors (exe 0x3F56C2 / 0x3F570C counters)."""

    treasure_rooms: int = 0
    planetariums: int = 0


SAUSAGE = 669  # a held Sausage raises the Planetarium chance by 0.069 (exe 0x34DD97)


def planetarium_chance(level_stage: int, treasure_rooms: int, planetariums: int, player: PlayerState | None = None,
                       *, alt_path: bool = False) -> float:
    """Chapter-floor chance (exe 0x34DBD0) from the floors already played and the items carried.

    0 means the floor cannot have one at all: from the Blue Womb (stage 9) on, whatever is carried, or on Womb I/II
    without a Telescope Lens. An alt-path floor counts one stage further for how much chance it has built up, but
    the Womb gate goes by the floor's own stage: Mausoleum II and Gehenna II are Depths-deep, and the game does give
    them a Planetarium with no lens at all (20 such floors in the dumps, every one of them with a Planetarium we
    were not placing).
    """

    player = player or PlayerState()
    lens = player.telescope_lens
    # From the Blue Womb on there is no Planetarium at all: 135 dumped floors of stage 9..13 have none, five of them
    # with a Telescope Lens (two of those golden, two golden with Mom's Box) and a chance of 1.0. The chance function
    # itself (exe 0x34DBD0) would allow stages 9 and 10 with a golden lens or Mom's Box; what removes the room is the
    # stage's own list of skipped room types, which the Planetarium block consults at 0x33A9A6 (type 24).
    if level_stage >= 9 or (level_stage >= 7 and not lens):
        return 0.0
    counted_stage = level_stage + alt_path
    chance = 0.01
    if planetariums:
        # Exe 0x34DCA0: a Planetarium already seen this run jumps straight to 0x34DDCF, past the whole build-up --
        # the Magic 8 Ball, the Crystal Ball, the Sausage and the Telescope Lens's own flat part are all skipped and
        # only the lens's golden / Mom's Box step is added to the 0.01 floor. Four runs with a lens lost their Sheol
        # Planetarium to this (7QJG 46CL, 8FJN PS4Q, RCN2 DPJG, ZQY3 HLKW): we were asking 0.49 where the game asks
        # 0.34, and RCN2 DPJG's Basement II gained one the same way.
        if lens:
            chance = f32(chance + lens_planetarium_step(lens))
        return min(max(chance, 0.01), 1.0)
    if treasure_rooms == 0 and planetariums == 0 and not player.crystal_ball:
        # the plain table, kept exactly as it was recorded; the same formula covers the deeper floors
        chance = _PLANETARIUM_CHANCE.get(counted_stage) or f32(f32(float(counted_stage - 1)) * f32(0.2) + f32(0.01))
    else:
        floors_without_treasure = counted_stage - 1 - treasure_rooms
        if planetariums == 0 and floors_without_treasure > 0:
            chance = f32(f32(float(floors_without_treasure)) * f32(0.2) + f32(0.01))
            if player.crystal_ball:
                chance = f32(chance + 1.0)  # a skipped Treasure Room with Crystal Ball is a guaranteed Planetarium
    if player.magic_8_ball:
        chance = f32(chance + 0.15)
    if player.crystal_ball:
        chance = f32(chance + 0.15)
    if SAUSAGE in player.collectibles:
        chance = f32(chance + 0.069)
    if lens:
        # The lens is worth a flat 0.15 like the two balls, and then 0.09 / 0.18 / 0.33 for plain / golden or
        # Mom's Box / both (exe 0x34DDC1..0x34DDF5). The flat part was missing, which is why KAFC FF9T's Ashpit II
        # lost its Planetarium: chance 0.10 against a roll of 0.174, where the game had 0.25. The step is the one
        # thing the executable REPENTOGON ships does differently here (``lens_planetarium_step``).
        chance = f32(chance + 0.15)
        chance = f32(chance + lens_planetarium_step(lens))
    return min(max(chance, 0.01), 1.0)
# Chapter variants: the RoomConfig stage is the chapter's base stage + stage type (1 WotL, 2 Afterbirth),
# with its own boss pool. Inside the special rooms the stage type matters only on stage 10 (exe 0x33A059),
# so a variant changes the .stb and the boss pool and nothing else.
_VARIANT_POOLS = {
    (1, 1): "cellar", (1, 2): "burning basement",
    (4, 1): "catacombs", (4, 2): "flooded caves",
    (7, 1): "necropolis", (7, 2): "dank depths",
    (10, 1): "utero", (10, 2): "scarred womb",
}
# The same variants as the game names them on screen: a seed whose Caves II is the Catacombs says "Catacombs II",
# not "Caves II". The floor is still chosen by its chapter (the seed decides the variant), so only what is shown
# changes -- ``display_name``.
_VARIANT_NAMES = {
    (1, 1): "Cellar", (1, 2): "Burning Basement",
    (4, 1): "Catacombs", (4, 2): "Flooded Caves",
    (7, 1): "Necropolis", (7, 2): "Dank Depths",
    (10, 1): "Utero", (10, 2): "Scarred Womb",
}
# Depths II keeps the cell above the start room free for the Strange Door wall
# (Level generate 0x0034185D..0x00341921; unlock assumed, matches in-game dumps).
STRANGE_DOOR_CELL = 5 * 13 + 6  # Basement I stage type -> (room stage, pool)


@dataclass(frozen=True)
class GeneratedFloor:
    seed_text: str
    run_seed: int
    difficulty: str
    profile: GenerationProfile
    floor: FloorDefinition
    stage_type: int  # the floor's visual variant (Cellar, Burning Basement, Dross, ...)
    result: FloorResult
    catalog: RoomCatalog
    ascent: bool = False  # the floor on the way back up (generation.ascent); ``floor`` is the floor it revisits
    strange_door: bool = False  # Mausoleum / Gehenna II entered through Depths II's Strange Door (the Ascent begun)
    # What the run had entered before this floor: the Planetarium chance of the floor after it is built from these.
    visits_before: FloorVisits = FloorVisits()

    @property
    def is_xl(self) -> bool:
        return self.result.start.is_xl

    @property
    def room_stage(self) -> int:
        """The .stb number the floor's rooms really come from: the chapter's base plus the stage type, so a Burning
        Basement is 3 and not 1. ``self.floor.room_stage`` is only the chapter's own."""

        return self.result.rules.room_stage

    @property
    def display_name(self) -> str:
        """The floor as the game names it: the chapter's variant ("Necropolis II", "Burning Basement I"), "XL" for a
        floor that is both halves of its chapter, and the Ascent's prefix on the way back up.

        The Ascent keeps the plain look whatever the floor was on the way down, so it keeps the plain name too."""

        chapter, numeral = self.floor.name.rsplit(" ", 1) if " " in self.floor.name else (self.floor.name, "")
        if not self.ascent:
            chapter = _VARIANT_NAMES.get((self.floor.room_stage, self.stage_type), chapter)
        name = f"{chapter} XL" if self.is_xl else " ".join(part for part in (chapter, numeral) if part)
        return f"{ASCENT_PREFIX}{name}" if self.ascent else name


@dataclass
class _Catalogs:
    resources: GameResources
    catalog: RoomCatalog | None = None

    def get(self) -> RoomCatalog:
        if self.catalog is None:
            from ..game_data.resources import ROOM_FILES

            self.catalog = RoomCatalog()
            for stage in ROOM_FILES:
                if self.resources.has_rooms(stage):
                    self.catalog.add(room_entries(self.resources.rooms(stage), stage))
        return self.catalog


_CATALOG_CACHE: dict[str, RoomCatalog] = {}
_CATALOG_LOCK = threading.Lock()  # the app loads the rooms in the background while the user picks a seed


def _catalog(resources: GameResources) -> RoomCatalog:
    key = str(resources.root.resolve())
    with _CATALOG_LOCK:
        if key not in _CATALOG_CACHE:
            _CATALOG_CACHE[key] = _Catalogs(resources).get()
        return _CATALOG_CACHE[key]


_GREED_CATALOG_CACHE: dict[str, RoomCatalog] = {}


def _greed_catalog(resources: GameResources) -> RoomCatalog:
    from ..game_data.resources import GREED_ROOM_FILES

    key = str(resources.root.resolve())
    with _CATALOG_LOCK:
        if key not in _GREED_CATALOG_CACHE:
            catalog = RoomCatalog()
            for stage in GREED_ROOM_FILES:
                if resources.has_greed_rooms(stage):
                    catalog.add(room_entries(resources.greed_rooms(stage), stage))
            _GREED_CATALOG_CACHE[key] = catalog
        return _GREED_CATALOG_CACHE[key]


def _greed_stage_type(run_seed: int, level_stage: int, progress: SaveProgress) -> int:
    """Greed chapters 1..4 pick Cellar / Burning Basement and so on like the chapter's first floor (exe 0x347121),
    from their own stage seed. Not checked against the game."""

    if level_stage > 4:
        return 0
    seed = stage_seeds(run_seed)[level_stage]
    chapter_level = 2 * level_stage - 1
    stage_type = 0
    if seed % 2 == 0 and progress.stage_type_unlocked(chapter_level, 1):
        stage_type = 1
    if seed % 3 == 0 and progress.stage_type_unlocked(chapter_level, 2):
        stage_type = 2
    return stage_type


def _generate_greed(seed_text: str, run_seed: int, difficulty: str, floor: FloorDefinition, profile: GenerationProfile,
                    progress: SaveProgress, resources: GameResources, player: PlayerState) -> GeneratedFloor:
    stage_type = _greed_stage_type(run_seed, floor.level_stage, progress)
    room_stage = floor.room_stage + stage_type if floor.level_stage <= 4 else floor.room_stage
    catalog = _greed_catalog(resources)
    if not catalog.stage_entries(room_stage):
        room_stage = floor.room_stage
    start = derive_floor_start(run_seed, floor.level_stage, stage_type, "NORMAL", profile, greed=True,
                               black_candle=BLACK_CANDLE in player.collectibles)
    run = RunState(run_seed)
    run.weights.reset(catalog.stage_entries(0))
    run.weights.reset(catalog.stage_entries(room_stage))
    rules = FloorRules(level_stage=floor.level_stage, stage_type=stage_type, difficulty=difficulty, room_stage=room_stage,
                       is_xl=False, planetarium_chance=0.0, player=player)
    result = generate_greed(run, start, rules, catalog)
    return GeneratedFloor(seed_text, run_seed, difficulty, profile, floor, stage_type, result, catalog)


def warm_up(resources: GameResources | None = None, pause: float = 0.01) -> None:
    """Read every room file now, so the first Generate does not wait for it (about 1.6 s of parsing).

    It runs in a thread while the window is still loading its page, and parsing is pure Python, so it holds the GIL
    and starves the app's own server. ``pause`` is a sleep between room files, which hands the GIL over: without it
    the page's requests waited up to 400 ms each and its 50-request load took 2 s.
    """

    try:
        from ..game_data.resources import ROOM_FILES

        resources = resources or GameResources()
        for stage in ROOM_FILES:
            if resources.has_rooms(stage):
                resources.rooms(stage)  # cached per stage; the catalog below only groups what is already parsed
                time.sleep(pause)
        _catalog(resources)
    except Exception:  # missing game files are reported by the first real Generate
        pass


def _xl_first_half(run_seed: int, difficulty: str, floor: FloorDefinition, profile: GenerationProfile,
                   played: Sequence[str] = (), progress: SaveProgress = FULL_PROGRESS,
                   players: Mapping[str, PlayerState] | None = None) -> FloorDefinition | None:
    """For the second floor of a chapter: the first floor when that one is XL (Curse of the Labyrinth) on this seed.

    An XL floor is both halves of its chapter, so the second floor never exists then. An alt second floor is still
    reachable from the main path (Basement XL's secret exit leads to Dross II), so it only counts as skipped when the
    route really went through the XL alt first floor (``played``).

    ``players``: who the run was on each floor. A Black Candle player draws no curse at all, so that floor is never
    XL and its second half does exist -- without this the generator refused Womb II on Black Candle runs."""

    if floor.level_stage % 2 == 1:
        return None
    first = next((other for other in FLOORS.values() if other.level_stage == floor.level_stage - 1
                  and other.alt_path == floor.alt_path
                  and (not other.alt_path or alt_floor_for(run_seed, other.name, progress) == other.name)), None)
    if first is None or (first.alt_path and first.name not in played):
        return None
    stage_type = first.alt_path_type or 0
    on_first = (players or {}).get(first.name) or PlayerState()
    start = derive_floor_start(run_seed, first.level_stage, stage_type, difficulty, profile,
                               black_candle=BLACK_CANDLE in on_first.collectibles)
    return first if start.is_xl else None


def _check_labyrinth(run_seed: int, difficulty: str, floor: FloorDefinition, profile: GenerationProfile,
                     played: Sequence[str] = (), progress: SaveProgress = FULL_PROGRESS,
                     players: Mapping[str, PlayerState] | None = None) -> None:
    first = _xl_first_half(run_seed, difficulty, floor, profile, played, progress, players)
    if first is not None:
        raise LabyrinthNotSupported(first.name, floor.name)


def _route(run_seed: int, floor: FloorDefinition, history: Mapping[str, "FloorVisits"],
           progress: SaveProgress = FULL_PROGRESS) -> list[FloorDefinition]:
    """Floors generated before ``floor``: the played ones from the history when it has any, else the main path below.

    Alt floors the seed does not have (Mines I on an Ashpit I seed) cannot have been played and are left out."""

    played = [FLOORS[FLOOR_ALIASES.get(name, name)] for name in history if FLOOR_ALIASES.get(name, name) in FLOORS]
    played = [earlier for earlier in played if earlier.level_stage <= floor.level_stage and earlier.name != floor.name
              and (not earlier.alt_path or alt_floor_for(run_seed, earlier.name, progress) == earlier.name)]
    if not played:
        return [FLOORS[name] for name in floor.chain]
    # Within a level the main floor comes first: a secret exit leads from Basement I to Downpour I, not back.
    return sorted(played, key=lambda earlier: (earlier.level_stage, earlier.alt_path))


def _floor_rules(floor: FloorDefinition, stage_type: int, room_stage: int, difficulty: str, is_xl: bool, player: PlayerState,
                 before: FloorVisits, progress: SaveProgress = FULL_PROGRESS) -> FloorRules:
    # Depths II (or Depths XL) keeps the cell above the start room free for the Strange Door (exe 0x341892..0x34191C).
    strange_door_floor = not floor.alt_path and (floor.level_stage == 6 or (floor.level_stage == 5 and is_xl))
    return FloorRules(
        level_stage=floor.level_stage,
        stage_type=stage_type,
        difficulty=difficulty,
        room_stage=room_stage,
        is_xl=is_xl,
        # The alt path counts one stage further for the built-up chance (exe 0x34DBD0), but not for the lens gates.
        planetarium_chance=planetarium_chance(floor.level_stage, before.treasure_rooms, before.planetariums,
                                              player, alt_path=floor.alt_path),
        player=player,
        donations=player.donations,
        # Alt-path floors look the Ultra Secret layout up in the special rooms directly.
        ultra_stage=None if floor.alt_path else room_stage,
        blocked_cells=(STRANGE_DOOR_CELL,) if strange_door_floor and progress.strange_door else (),
        shop_levels=progress.shop_levels(),
        super_miniboss_odds=progress.super_miniboss_odds(),
        library_choices=progress.library_choices(),
        planetariums_unlocked=progress.planetariums,
        strange_door=progress.strange_door,
        boss_unlocks=BossUnlocks(horsemen=progress.horsemen, conquest=progress.conquest, it_lives=progress.it_lives,
                                 devil_room_visited=player.devil_room_visited),
        double_trouble_locked=progress.double_trouble_locked(),
        forgotten_graves=progress.forgotten_graves,
    )


def _generate_one(run: RunState, floor: FloorDefinition, difficulty: str, profile: GenerationProfile,
                  catalog: RoomCatalog, resources: GameResources, *, player: PlayerState, variant_stage_type: int,
                  before: FloorVisits = FloorVisits(), progress: SaveProgress = FULL_PROGRESS) -> FloorResult:
    stage_type = floor.alt_path_type or variant_stage_type
    if floor.fixed_stage_type is not None:
        stage_type = floor.fixed_stage_type
    room_stage, pool_name = floor.room_stage, floor.boss_pool
    if not floor.alt_path and floor.level_stage <= 8 and (floor.room_stage, stage_type) in _VARIANT_POOLS:
        variant_stage, variant_pool = floor.room_stage + stage_type, _VARIANT_POOLS[floor.room_stage, stage_type]
        if resources.has_rooms(variant_stage) and resources.boss_pool(variant_pool):
            room_stage, pool_name = variant_stage, variant_pool
        else:
            stage_type = 0
    start = derive_floor_start(run.run_seed, floor.level_stage, stage_type, difficulty, profile,
                               black_candle=BLACK_CANDLE in player.collectibles,
                               voodoo_head=VOODOO_HEAD in player.collectibles)
    if run.bosses.entries.get(room_stage) is None:
        run.bosses.load_pool(room_stage, resources.boss_pool(pool_name), resources.double_trouble(pool_name))
    # Every floor starts from the initial weights, special rooms included: only picks within a floor lower them.
    # (Resetting the special rooms once per run left Basement II shops/curse rooms off against the dumps.)
    run.weights.reset(catalog.stage_entries(0))
    for stage in (VOID_STAGES if room_stage == VOID_ROOM_STAGE else (room_stage,)):
        run.weights.reset(catalog.stage_entries(stage))
    rules = _floor_rules(floor, stage_type, room_stage, difficulty, start.is_xl, player, before, progress)
    if floor.level_stage == 9:
        return generate_blue_womb(run, start, rules, catalog)
    if floor.level_stage == HOME_LEVEL:
        return generate_home(run, start, rules, catalog)
    return generate_floor(run, start, rules, catalog)


def generate(
    seed: str | int,
    difficulty: str,
    floor_name: str,
    *,
    player: PlayerState | None = None,
    profile: GenerationProfile | str | None = None,
    resources: GameResources | None = None,
    history: Mapping[str, FloorVisits] | None = None,
    progress: SaveProgress | None = None,
    visits_before: FloorVisits | None = None,
    route_players: Mapping[str, PlayerState] | None = None,
    used_bits: Iterable[int] | None = None,
    reseeds: int = 0,
    rerolls: int = 0,
    slot_steps: Mapping[int, int] | None = None,
) -> GeneratedFloor:
    """``history``: floor name -> what the player entered there; floors left out count as nothing entered.

    ``progress``: the player's save (achievements, counters); None assumes everything unlocked. Without an explicit
    ``profile`` the curse chances come from it too.

    ``visits_before``: run totals of Treasure Rooms / Planetariums entered before this floor (the game's run save knows
    them); they replace the sum of ``history``.

    ``route_players``: the player on earlier floors (by name) when known; they decide which special rooms those floors
    had, and so which sins were already used. ``used_bits``: the game state flags generation reads (``SAVED_RUN_BITS``)
    as the run save has them on this floor; they replace what the route implies.

    ``reseeds``: R Key uses so far; each steps every stage seed (``core.seeds.reseeded``). History and route then
    describe the floors since the last one.

    ``rerolls``: how often this floor was built again where it stands -- Forget Me Now, a Dice Room's five pips. Each
    makes the floor again from its stage seed stepped once more (``core.seeds.stepped_slot``), with the bosses the
    earlier versions took already gone.

    ``slot_steps``: the same thing for the floors this generation replays, by stage-seed slot
    (``core.seeds.floor_seed_slot``), because a floor rebuilt earlier in the run changes everything after it: BTAG RLWJ
    rebuilt its Depths II, and the Ascent climbs the rebuilt floor, not the first one. The requested floor takes its own
    count from here when ``rerolls`` is not given."""

    if reseeds:
        with reseeded(reseeds):
            return generate(seed, difficulty, floor_name, player=player, profile=profile, resources=resources,
                            history=history, progress=progress, visits_before=visits_before,
                            route_players=route_players, used_bits=used_bits, rerolls=rerolls, slot_steps=slot_steps)
    return _generate(seed, difficulty, floor_name, player=player, profile=profile, resources=resources, history=history,
                     progress=progress, visits_before=visits_before, route_players=route_players, used_bits=used_bits,
                     rerolls=rerolls, slot_steps=slot_steps)


def _generate(seed, difficulty, floor_name, *, player, profile, resources, history, progress, visits_before,
              route_players, used_bits, rerolls=0, slot_steps=None) -> GeneratedFloor:
    """``generate`` with the stage seeds already set up."""

    name = str(floor_name).strip()
    difficulty = str(difficulty).strip().upper()
    if difficulty not in DIFFICULTIES + GREED_DIFFICULTIES:
        raise ValueError("difficulty must be NORMAL, HARD, GREED or GREEDIER")
    run_seed = decode_seed(seed) if isinstance(seed, str) else seed
    seed_text = seed if isinstance(seed, str) else encode_seed(seed)
    profile = progress.profile() if progress is not None and profile is None else resolve_profile(profile)
    progress = progress or FULL_PROGRESS
    resources = resources or GameResources()
    player = player or PlayerState()
    if difficulty in GREED_DIFFICULTIES:
        greed_name = greed_floor_for(name)
        if greed_name is None:
            raise UnsupportedFloor(f"{floor_name!r} is not a Greed floor")
        return _generate_greed(seed_text, run_seed, difficulty, GREED_FLOORS[greed_name], profile, progress, resources,
                               player)
    ascent = name.startswith(ASCENT_PREFIX)
    if ascent:
        name = name[len(ASCENT_PREFIX):]
    floor = FLOORS.get(FLOOR_ALIASES.get(name, name))
    # The way back up starts on Mausoleum / Gehenna II (Dad's Note), then climbs the main chapters.
    if floor is None or (ascent and (floor.level_stage > 6 or (floor.alt_path and floor.level_stage != 6))):
        raise UnsupportedFloor(f"{floor_name!r} is not a supported floor")

    if floor.alt_path:
        if stage_type_for(run_seed, floor.level_stage, alt_path=True, progress=progress) != floor.alt_path_type:
            raise UnsupportedFloor(f"this seed has {alt_floor_for(run_seed, floor.name, progress)}, not {floor.name}")
        look = floor.alt_path_type
    elif floor.fixed_stage_type is not None:
        look = floor.fixed_stage_type
    else:
        look = stage_type_for(run_seed, floor.level_stage, progress=progress)
    history = history or {}
    played = [FLOOR_ALIASES.get(name, name) for name in history]
    _check_labyrinth(run_seed, difficulty, floor, profile, played, progress, route_players)
    route = [earlier for earlier in _route(run_seed, floor, history, progress)  # skipped halves were never played
             if _xl_first_half(run_seed, difficulty, earlier, profile, played, progress, route_players) is None]

    catalog = _catalog(resources)
    run = RunState(run_seed)
    before = FloorVisits()
    steps = {int(slot): int(count) for slot, count in (slot_steps or {}).items() if count}
    for earlier_floor in route:
        earlier_player = (route_players or {}).get(earlier_floor.name, PlayerState())
        # A floor rebuilt on the spot was made once more, taking another boss and lowering the weights again, so the
        # replay makes it as often as the run did -- each time from its own stepped seed.
        for step in range(steps.get(floor_seed_slot(earlier_floor.level_stage, earlier_floor.alt_path_type or 0), 0) + 1):
            with stepped_slot(floor_seed_slot(earlier_floor.level_stage, earlier_floor.alt_path_type or 0), step):
                _generate_one(run, earlier_floor, difficulty, profile, catalog, resources, player=earlier_player,
                              variant_stage_type=stage_type_for(run_seed, earlier_floor.level_stage, progress=progress),
                              before=before, progress=progress)
        visits = next((v for k, v in history.items() if FLOOR_ALIASES.get(k, k) == earlier_floor.name), FloorVisits())
        before = FloorVisits(before.treasure_rooms + visits.treasure_rooms, before.planetariums + visits.planetariums)
    if visits_before is not None:
        before = visits_before
    variant = 0 if floor.alt_path else look
    if floor.alt_path and floor.level_stage == 6 and (ascent or any(
            name in FLOORS and FLOORS[name].level_stage == 6 and not FLOORS[name].alt_path for name in played)):
        run.used_bits.add(BACKWARDS_PATH_BIT)  # came through Depths II's Strange Door: the way back up is begun
    make = lambda state: _generate_one(state, floor, difficulty, profile, catalog, resources,  # noqa: E731
                                       player=player, variant_stage_type=variant, before=before, progress=progress)
    if used_bits is None:
        result = make(run)
    else:
        run, result = _generate_with_saved_bits(run, set(used_bits), make)
    # The Ascent revisits the floor as it last stood, so a floor rebuilt on the way down is rebuilt here too before
    # the way back up is made from it (BTAG RLWJ: its Depths II was rebuilt, and both Ascent Depths floors are exact
    # only this way).
    own_rerolls = rerolls or steps.get(floor_seed_slot(floor.level_stage, floor.alt_path_type or 0), 0)
    for count in range(1, own_rerolls + 1):
        with stepped_slot(floor_seed_slot(floor.level_stage, floor.alt_path_type), count):
            result = make(run)
    if ascent:
        # The way back up keeps the floor's stage seed and its boss and Treasure Room layouts (generation.ascent).
        # The backwards list's weights carry over between Ascent floors: the chapter's second floor, climbed first,
        # has already lowered them when its first floor is made (13 dumped Ascent floors).
        upper = None
        if floor.level_stage % 2 == 1 and not result.start.is_xl and not floor.alt_path:
            upper_floor = FLOORS[_CHAPTER[floor.level_stage][0]]
            # Climbed first, and rebuilt on the spot as often as the run rebuilt it: BTAG RLWJ's Ascent Depths I picks
            # four of its rooms from the weights its Depths II left behind, and only the rebuilt one leaves the right
            # ones.
            for step in range(steps.get(floor_seed_slot(upper_floor.level_stage, upper_floor.alt_path_type or 0), 0) + 1):
                with stepped_slot(floor_seed_slot(upper_floor.level_stage, upper_floor.alt_path_type or 0), step):
                    upper = _generate_one(run, upper_floor, difficulty, profile, catalog, resources, player=player,
                                          variant_stage_type=stage_type_for(run_seed, upper_floor.level_stage, progress=progress),
                                          before=before, progress=progress)
        run.weights.reset(catalog.stage_entries(ASCENT_STAGE))
        if upper is not None:
            generate_ascent(run, upper.start, upper.rules, catalog, upper)
        result = generate_ascent(run, result.start, result.rules, catalog, result, alt_path=floor.alt_path)
        # The Ascent's floors take the chapter's base variant whatever the floor looked like on the way down: a
        # Catacombs II comes back as Caves II, and its first floor (Mausoleum / Gehenna II, where Dad's Note was
        # found) comes back as Mausoleum II even on a Gehenna run (GetStageType 4 in NB62 TFYZ and 1AKV H9VS).
        look = STAGE_TYPE_REPENTANCE if floor.alt_path else 0
    strange_door = floor.alt_path and floor.level_stage == 6 and BACKWARDS_PATH_BIT in run.used_bits
    return GeneratedFloor(seed_text, run_seed, difficulty, profile, floor, look, result, catalog, ascent, strange_door,
                          before)


def _generate_with_saved_bits(run: RunState, saved: set[int], make):
    """The run save is written after the floor was made, so its flags already hold the sin (or Krampus) this floor
    placed. The floor was made without that one bit: take the set whose generation ends with exactly the saved flags.

    Several sets can end with them -- "this floor placed sin A" and "this floor placed sin B" both leave the same
    flags when both bits are in there already -- so the one nearest what the route itself implies wins. PGE9 THC8's
    Depths II is the case: flags {9, 10, 11} afterwards, and the floor is exact only from {9, 11}, which is what the
    run's own floors say; the first set that merely reproduces the flags puts another sin in the room."""

    implied = set(run.used_bits) & _GENERATION_BITS
    # A floor that needed many layout attempts marked a sin on each one that placed its MiniBoss, so the flags
    # written after it can hold several bits the floor itself set: HXHR MJ9Y's Downpour II took 71 attempts and
    # left all six sins and Krampus behind, where the route into it had only one. Dropping one bit at a time can
    # never undo that, so the route's own set -- the flags without any of this floor's doing -- leads the list.
    candidates = [set(run.used_bits), saved] + [saved - {bit} for bit in sorted(saved & _GENERATION_BITS)]
    candidates.sort(key=lambda bits: len((bits & _GENERATION_BITS) ^ implied))  # stable: the saved set still leads ties
    first = None
    for bits in candidates:
        state = copy.deepcopy(run)
        state.used_bits.clear()
        state.used_bits.update(bits)
        result = make(state)
        if first is None:
            first = state, result
        if state.used_bits & _GENERATION_BITS == saved & _GENERATION_BITS:
            return state, result
    return first
