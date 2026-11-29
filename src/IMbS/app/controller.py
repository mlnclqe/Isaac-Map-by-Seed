"""Everything the app window does, without the window: the web page (app/web) asks, this answers with plain data.

The page calls these methods through the local server (app/server.py). Every public method returns something JSON can
carry; most return the whole ``state()``, so the page simply redraws from it.
"""

from __future__ import annotations

import io
import json
import os
import struct
import threading
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path
from typing import Callable

from PIL import Image

from ..contents.room_contents import room_contents
from ..contents.pocket import CARD, HORSE_PILL, PILL, RANDOM_RUNE, card_names
from ..contents.room_swap import MORE_OPTIONS, more_options_entry
from ..contents.spawns import DICE_ROOM, dice_floor_face
from ..core.progress import FULL_PROGRESS, SaveProgress
from ..core.seeds import CATALOG_SEED_TEXT, InvalidSeedError, decode_seed, floor_seed_slot
from ..describe import room_tooltip
from ..export import floor_to_dict
from ..game_data.game_state import find_run_snapshot, parse_game_state
from ..game_data.game_version import REFERENCE_VERSION, compare_with_reference, read_game_version, version_text
from ..game_data.install import find_game_dir, forget_game_dir, game_dir_from_selection, remember_game_dir, saved_game_dir
from ..game_data.item_data import ENGLISH, RUSSIAN
from ..game_data.resources import GameResources, MissingResources, forget_game_files, game_files_ready, game_files_root
from ..game_data.save_file import find_progress, has_saves, remember_save_dir, save_dirs, saved_save_dir
from ..generation.floor import FloorNotGenerated
from ..generation.run import (ASCENT_FLOORS, ASCENT_PREFIX, FLOORS, FloorVisits, GeneratedFloor, LabyrinthNotSupported,
                              UnsupportedFloor, alt_floor_for, generate, greed_floor_for, planetarium_chance,
                              room_look, variant_floor_name, warm_up)
from ..generation.special_rooms import (BLACK_CANDLE, BROKEN_GLASSES, GOLDEN_HORSE_SHOE, KNIFE_PIECE_1, LUNA, PlayerState,
                                        trinket_multiplier)
from ..items.pills import pill_effect_names, pill_effects, pill_table
from ..items.pools import ROSARY_BEAD
from ..items.predict import DAMOCLES, predict_floor
from ..items.run_pools import item_descriptions, item_names, item_prices, run_pools
from ..items.trinkets import TrinketPool, trinket_descriptions, trinket_names, trinket_table, trinket_unlocked
from ..render import backdrops as bd
from ..render.map_image import (MapGeometry, corner_mark_center, corner_mark_size, door_links, draw_map, floor_markers,
                                icon_key, map_bounds, room_art_aspect, room_art_box, room_art_rects, room_badges,
                                room_center)
from ..render.minimap_icons import load_minimap_icons
from ..paths import FROZEN
from ..render.room_image import door_openings, draw_room
from . import run_import
from . import theme as t, theme_en
from .sprite_catalog import CatalogPage, build_pages, catalog_rooms
from .settings import load_settings, save_settings

ICON_DIR = t.PROJECT_DIR / "cache" / "minimap_icons"
# The map as the page draws it: a cell is a whole room, so it has the shape of one (map_image.ROOM_ASPECT) instead of
# being square, and it is big enough to read what is in the room without opening it -- the map is panned, not folded
# out room by room. MAP_TILE is what the room is drawn at for it, with room to spare for zooming in.
MAP_CELL_W, MAP_CELL_H, MAP_GAP, MAP_MARGIN = 536, 344, 24, 80
MAP_TILE = (MAP_CELL_W * 2, MAP_CELL_H * 2)  # about what a room is drawn at natively (1070x686), so nothing is lost
# The type icon in a room's corner, sized and placed exactly as the PNG does it for a cell this tall.
MAP_CORNER_ICON = corner_mark_size(MAP_CELL_H)
_UNIT = 4
HIDDEN_ROOM_TYPES = (7, 8, 29)  # Secret, Super Secret, Ultra Secret: drawn as dashed outlines
ROOM_IMAGE_SIZE = (2400, 1600)  # px the room picture may take at most; the page scales it down and zooms into it
BACKUP_DIR, BACKUP_INDEX = t.OUTPUT_DIR / "auto_backup", "run.json"
_READ_SAVE = object()  # _generate: read the game's run save now
WARM_UP_DELAY = 1.5  # seconds after the page's first call before the room files are read in the background
DICE_REROLL_FACE = 5  # the Dice Room face that makes the floor again (generation.run.generate ``rerolls``)
SETUP_ITEMS = (
    (194, "magic_8_ball", "ITEM_MAGIC_8_BALL"),
    (626, "knife_piece", "ITEM_KNIFE_PIECE"),
    (260, "black_candle", "ITEM_BLACK_CANDLE"),
    (589, "luna", "ITEM_LUNA"),
    (577, "damocles", "ITEM_DAMOCLES"),
    (636, "r_key", "ITEM_R_KEY"),
    (158, "crystal_ball", "ITEM_CRYSTAL_BALL"),
)
_CATALOG_FLOOR = "Basement I"  # the floor the sprite catalogue borrows its rules and room files from


def _last_restart(route: list[str]) -> int:
    """Where the route last went back down in level (an R Key restart): the floors since then."""

    levels = [FLOORS[name].level_stage if name in FLOORS else 0 for name in route]
    return max((index for index in range(1, len(levels)) if levels[index] < levels[index - 1]), default=0)


def _played_name(floor: GeneratedFloor) -> str:
    """The floor's name in the list: "Ascent Depths II" for the way back up."""

    return ASCENT_PREFIX + floor.floor.name if floor.ascent else floor.floor.name


def label_of(floor_name: str) -> str:
    return next((label for label in t.FLOOR_CHOICES if floor_name in label.split(" / ")), floor_name)


@dataclass
class ShownFloor:
    """A generated floor with what the map and the room panel need about it."""

    floor: GeneratedFloor
    contents: dict[int, list[dict]]
    items: dict[int, list]
    items_exact: bool
    notes: list[str] = field(default_factory=list)
    from_game: bool = False
    trinket: int | None = None  # the next trinket the game hands out (items.trinkets); None: not known
    rerolls: int = 0  # Dice Room five-pip uses: the floor was made again that often
    more_options: dict[int, list[int]] = field(default_factory=dict)  # Treasure Room -> its items with More Options
    # The sprite catalogue (seed TEST MOBS): the page each room shows instead of a generated room.
    pages: dict[int, CatalogPage] = field(default_factory=dict)

    def random_trinket_cells(self, room_index: int) -> list[tuple[int, int]]:
        """Cells of the room where the layout asks for a random trinket (5.350.0)."""

        return [(point["grid_x"], point["grid_y"]) for point in self.contents.get(room_index, [])
                if (found := point.get("resolved")) and (found["entity_type"], found["variant"]) == (5, 350)
                and not found["subtype"]]

    @property
    def key(self) -> str:
        return f"{self.floor.seed_text}|{self.floor.difficulty}|{_played_name(self.floor)}"


@dataclass
class RouteEntry:
    """A floor in the rail: generated this session (``shown``), or known from the auto-mode backup of this run
    (``save``: the copy of the run save it was generated from; it is generated again when clicked)."""

    key: str
    name: str
    floor_name: str  # the name generation takes ("Ascent Depths II")
    shown: ShownFloor | None = None
    save: Path | None = None


@dataclass
class Player:
    """What the setup card asks: keys, coins, health, character, items and trinkets."""

    keys: str = t.KEYS_CHOICES[0]
    coins: str = t.COINS_CHOICES[0]
    health: str = t.HEALTH_FULL
    character: str = t.CHARACTER_OTHER
    crystal_ball: bool = False
    magic_8_ball: bool = False
    telescope_lens: int = 0  # 0 none, 1 plain, 2 golden or with Mom's Box
    trinkets: frozenset[int] = frozenset()
    knife_piece: bool = False
    black_candle: bool = False
    luna: bool = False
    damocles: bool = False
    r_key: bool = False

    def state(self) -> PlayerState:
        group = self.character
        return PlayerState(keys=2 if self.keys == t.KEYS_CHOICES[1] else 0,
                           coins=20 if self.coins == t.COINS_CHOICES[2]
                           else 5 if self.coins == t.COINS_CHOICES[1] else 0,
                           full_health=self.health == t.HEALTH_FULL or group == t.CHARACTER_NO_RED_HEARTS,
                           # Not `== t.HEALTH_LOW`: a settings file written before the label changed still holds the
                           # old text, and the choice is stored as the text itself.
                           low_health=self.health not in (t.HEALTH_FULL, t.HEALTH_CHOICES[1]),
                           character=t.CHARACTER_TYPES.get(group, 0),
                           birthright=group == "cain_birthright",
                           crystal_ball=self.crystal_ball, magic_8_ball=self.magic_8_ball,
                           telescope_lens=self.telescope_lens, trinkets=self.trinkets,
                           horse_shoe=1 if GOLDEN_HORSE_SHOE in self.trinkets else 0,
                           # The card asks for a trinket, not for its golden copy, so one copy is what it gets.
                           broken_glasses=1 if BROKEN_GLASSES in self.trinkets else 0,
                           rosary_bead=1 if ROSARY_BEAD in self.trinkets else 0,
                           collectibles=frozenset({KNIFE_PIECE_1} if self.knife_piece else ())
                           | frozenset({BLACK_CANDLE} if self.black_candle else ())
                           | frozenset({LUNA} if self.luna else ())
                           | frozenset({DAMOCLES[0]} if self.damocles else ()))

    def answer(self) -> dict:
        return {"keys": self.keys, "coins": self.coins, "health": self.health, "character": self.character,
                "crystal_ball": self.crystal_ball, "magic_8_ball": self.magic_8_ball,
                "telescope_lens": self.telescope_lens, "trinkets": sorted(self.trinkets),
                "knife_piece": self.knife_piece, "black_candle": self.black_candle, "luna": self.luna,
                "damocles": self.damocles, "r_key": self.r_key}


class MapController:
    """``pick_file`` / ``pick_folder`` open the system's file dialogs (the window provides them)."""

    def __init__(self, *, pick_file: Callable[[str, tuple[str, ...]], str | None] | None = None,
                 pick_folder: Callable[[str], str | None] | None = None) -> None:
        self._lock = threading.RLock()
        # Drawing a room picture takes tens of milliseconds, so it is kept off ``_lock`` (a press in the window
        # would queue behind every picture of the map). Its own lock keeps the drawing one at a time: the page asks
        # for every room at once, and letting them run side by side only made them fight over the interpreter --
        # measured 17 tiles in 303 ms one after another against 560 ms all at once.
        self._draw_lock = threading.Lock()
        self._pick_file, self._pick_folder = pick_file, pick_folder
        saved = load_settings()
        self.seed = saved.get("seed", "B911 99AC")
        self.difficulty = saved.get("difficulty", "HARD")
        self.show_version_warning = saved.get("show_version_warning") != "0"
        self.language = "ru" if saved.get("language") == "ru" else "en"
        self.mode = saved.get("mode") if saved.get("mode") in (t.MODE_AUTO, t.MODE_MANUAL) else t.MODE_AUTO
        self.floor_label = t.FLOOR_CHOICES[0]
        self.player = Player(character=saved.get("character", t.CHARACTER_OTHER))
        self.shown: ShownFloor | None = None
        self.route: list[RouteEntry] = []  # floors of the current seed, in play order (the rail)
        self._auto_route: list[str] = []  # floors generated in auto mode for the current seed, in play order
        # (seed, difficulty, floor) -> {room index: room type} ticked there; feeds the history of later floors.
        self._ticked: dict[tuple[str, str, str], dict[int, int]] = {}
        # (seed, difficulty, floor) -> Dice Room five-pip uses the player told about ("Перестроить этаж").
        self._rerolls: dict[tuple[str, str, str], int] = {}
        self.run_info: dict | None = None
        self._status: tuple[str, str] = ("", "good")
        self._status_id = 0
        self._icons: dict | None = None
        self._names: dict[int, str] | None = None
        self._room_images: dict[tuple, bytes] = {}
        self._floor_id = 0  # bumped whenever another floor is shown, so a picture drawn for the old one is dropped
        self._pending_setup: dict | None = None
        self._warm_up_started = False

    # --- the whole state ---------------------------------------------------------

    @property
    def ui(self):
        return theme_en if self.language == "en" else t

    def _say(self, text: str, level: str = "good") -> None:
        self._status = (text, level)
        self._status_id += 1

    def state(self) -> dict:
        with self._lock:
            shown = self.shown
            run = self.run_info
            if run and run.get("mid_run"):
                run = {**run, "mid_run": self.ui.AUTO_MID_RUN}
            return {
                "mode": self.mode, "seed": self.seed, "difficulty": self.difficulty, "floor_label": self.floor_label,
                "floor_problem": self._floor_problem(self._resolved_floor(self.floor_label)),
                "status": {"id": self._status_id, "text": self._status[0], "level": self._status[1]},
                "run": run,
                "floor": None if shown is None else self._floor_data(shown),
                "route": [{"key": item.key, "name": item.name, "current": shown is not None and item.key == shown.key}
                          for item in self.route],
                "ahead": self._ahead(),
            }

    def constants(self) -> dict:
        """Texts and choices the page needs once (theme.py stays the one place to edit them)."""

        return {
            "title": t.TITLE, "floors": list(t.FLOOR_CHOICES), "difficulties": [list(c) for c in t.DIFFICULTY_CHOICES],
            # The floor picker: cards of chapters. "short" drops what the card title already says ("Ascent Depths II"
            # under "Восхождение"), "alt" marks the other way down the chapter.
            "floor_groups": [{"name": name, "floors": [{"label": label, "short": label.replace(ASCENT_PREFIX, ""),
                                                        "alt": label in t.ALT_PATH_FLOORS,
                                                        "note": self.ui.OPTIONAL_FLOORS.get(label)} for label in labels]}
                             for name, labels in self.ui.FLOOR_GROUPS],
            "modes": [list(c) for c in self.ui.MODE_CHOICES], "keys": list(t.KEYS_CHOICES), "coins": list(t.COINS_CHOICES),
            "health": list(t.HEALTH_CHOICES), "health_full": t.HEALTH_FULL, "health_low": t.HEALTH_LOW,
            "characters": [{"value": value, "name": name, "faces": list(faces)} for value, name, faces in t.CHARACTER_GROUPS],
            "no_red": t.CHARACTER_NO_RED_HEARTS, "no_red_title": t.NO_RED_HEARTS_TITLE,
            "no_red_names": list(t.NO_RED_HEARTS_NAMES),
            "items": [{"id": item, "key": key, "text": getattr(self.ui, name)} for item, key, name in SETUP_ITEMS],
            "lens": {"id": 152, "text": self.ui.ITEM_TELESCOPE_LENS_CYCLE},
            "trinkets": [{"id": trinket, "text": text} for trinket, text in self.ui.TRINKET_CHOICES],
            "player_help": {"title": t.PLAYER_HELP_TITLE, "paragraphs": list(self.ui.PLAYER_HELP),
                            "backgrounds": list(t.PLAYER_HELP_BACKGROUNDS)},
            "visited_help": {"title": self.ui.VISITED_HELP_TITLE, "paragraphs": list(self.ui.VISITED_HELP)},
            "character_help": {"title": self.ui.CHARACTER_HELP_TITLE, "paragraphs": list(self.ui.CHARACTER_HELP)},
            "saves_not_found": list(self.ui.SAVES_NOT_FOUND),
            "greed_characters": list(t.GREED_CHARACTERS), "greed_items": list(t.GREED_ITEMS),
            "language": self.language, "text": self.ui.WEB_TEXT,
        }

    # --- settings of the run -------------------------------------------------------

    def _save_settings(self) -> None:
        save_settings({**load_settings(), "seed": self.seed, "difficulty": self.difficulty,
                       "character": self.player.character, "mode": self.mode,
                       "show_version_warning": "1" if self.show_version_warning else "0", "language": self.language})

    def set_language(self, language: str) -> dict:
        with self._lock:
            if language in ("ru", "en") and language != self.language:
                self.language = language
                self._say("")
                self._save_settings()
            return {"language": self.language}

    def set_show_version_warning(self, enabled: bool) -> dict:
        with self._lock:
            if isinstance(enabled, bool) and enabled != self.show_version_warning:
                self.show_version_warning = enabled
                self._save_settings()
            return {"show_version_warning": self.show_version_warning, "version_warning": self._version_warning()}

    def set_mode(self, mode: str) -> dict:
        with self._lock:
            if mode in (t.MODE_AUTO, t.MODE_MANUAL) and mode != self.mode:
                self.mode = mode
                self._say("")
                self._save_settings()
            return self.state()

    def set_seed(self, seed: str) -> dict:
        with self._lock:
            compact = "".join(str(seed).split()).upper()[:8]
            seed = compact[:4] + (" " + compact[4:] if len(compact) > 4 else "")
            if seed != self.seed:
                self.seed = seed
                self._save_settings()
            return self.state()

    def set_difficulty(self, difficulty: str) -> dict:
        with self._lock:
            if difficulty in (value for value, _ in t.DIFFICULTY_CHOICES):
                self.difficulty = difficulty
                self._save_settings()
            return self.state()

    def set_floor(self, label: str) -> dict:
        with self._lock:
            if label in t.FLOOR_CHOICES:
                self.floor_label = label
            return self.state()

    def _shown_floor_name(self, label: str, progress: SaveProgress | None = None) -> str:
        """What this seed's floor is called on screen: the alt path resolved and the chapter's variant named, so a
        Catacombs seed says "Catacombs II" the way the game does, not "Caves II".

        ``progress``: the player's save when the caller has it already. The rail resolves several names in a row,
        and reading the save was the most expensive thing in answering the page.
        """

        progress = progress or find_progress() or FULL_PROGRESS
        name = self._resolved_floor(label, progress)
        try:
            return variant_floor_name(decode_seed(self.seed), name, progress)
        except (InvalidSeedError, TypeError, ValueError):
            return name

    def _resolved_floor(self, label: str, progress: SaveProgress | None = None) -> str:
        """The floor a list choice means on the current seed: "Downpour I / Dross I" -> "Dross I" on a Dross seed."""

        progress = progress or find_progress() or FULL_PROGRESS
        name = t.ALT_FLOOR_LABELS.get(label, label)
        prefix = ASCENT_PREFIX if name.startswith(ASCENT_PREFIX) else ""  # the way back up starts on Mausoleum II
        try:
            # A locked Dross / Ashpit / Gehenna leaves the seed on Downpour / Mines / Mausoleum.
            return prefix + alt_floor_for(decode_seed(self.seed), name.removeprefix(prefix), progress)
        except (InvalidSeedError, TypeError, ValueError):
            return name

    def _greed(self) -> bool:
        return self.difficulty in t.GREED_DIFFICULTIES

    def _floor_problem(self, floor_name: str) -> str | None:
        """Why this floor cannot be generated with the chosen difficulty, None when it can."""

        if self._greed():
            return None if greed_floor_for(floor_name) is not None else self.ui.GREED_FLOOR_UNSUPPORTED
        if floor_name in t.GREED_ONLY_FLOORS:
            return self.ui.NOT_IN_GREED
        return None if floor_name in FLOORS or floor_name in ASCENT_FLOORS else self.ui.WEB_TEXT["floor_unsupported"]

    def _first_floor(self, floor_label: str) -> bool:
        """The first floor of a run: nothing can be collected before it, so only the character is asked.

        Downpour I / Dross I is level 1 too, but it is reached from Basement I through a secret exit."""

        floor = FLOORS.get(self._resolved_floor(floor_label))
        return floor is not None and floor.level_stage == 1 and not floor.alt_path

    # --- the setup card and generation ---------------------------------------------

    def setup(self, next_floor: bool = False) -> dict:
        """The setup card for the chosen floor (manual Generate) or the floor after the shown one (Next Floor).

        Returns {"setup": card data} or {"state": ...} with a status saying why there is no card."""

        with self._lock:
            played = None
            if next_floor:
                if self.shown is None:
                    return {"state": self.state()}
                played = self.shown.floor
                following = self._following(played)
                if following is None:
                    self._say(self.ui.WEB_TEXT["last_floor"], "warn")
                    return {"state": self.state()}
                floor_label = following
            else:
                floor_label = self.floor_label
            try:
                decode_seed(self.seed)
            except (InvalidSeedError, TypeError):
                self._say(self.ui.WEB_TEXT["invalid_seed"], "error")
                return {"state": self.state()}
            if self.seed == CATALOG_SEED_TEXT:  # the catalogue has no player to ask about: build it at once
                self._generate()
                return {"state": self.state()}
            problem = self._floor_problem(self._resolved_floor(floor_label))
            if problem is not None:
                self._say(problem, "warn")
                return {"state": self.state()}
            return {"setup": self._setup_card(floor_label, played)}

    def _setup_card(self, floor_label: str, played: GeneratedFloor | None) -> dict:
        rooms, ticked, visited_title, key = [], [], "", None
        greed = self._greed()
        if played is not None and not greed:  # Greed has no Planetariums: visits there change nothing
            order = list(t.VISIT_TRACKED_ROOMS)
            tracked = sorted((room for room in played.result.rooms if room.room_type in t.VISIT_TRACKED_ROOMS),
                             key=lambda room: (order.index(room.room_type), room.index))
            rooms = [{"index": room.index, "type": room.room_type, "name": self.ui.ROOM_TYPE_TITLES[room.room_type],
                      "icon": icon_key(room)} for room in tracked]
            key = (played.seed_text, played.difficulty, played.floor.name)
            ticked = list(self._ticked.get(key, {}))
            visited_title = self.ui.SETUP_VISITED.format(floor=played.floor.name)
        resolved = self._resolved_floor(floor_label)
        title = t.SETUP_TITLE.format(floor=self._shown_floor_name(floor_label))
        snapshot = find_run_snapshot()
        from_game = run_import.snapshot_matches(snapshot, self.seed, resolved)
        if from_game:
            self._fill_from_snapshot(snapshot)  # the card opens with what the game saved on entering this floor
        self._pending_setup = {"floor_label": floor_label, "key": key}
        return {"title": title, "from_game": from_game, "first_floor": self._first_floor(floor_label), "greed": greed,
                "hint": self.ui.SETUP_HINT_GREED if greed else self.ui.SETUP_HINT_FIRST if self._first_floor(floor_label) else self.ui.SETUP_HINT,
                "player": self.player.answer(), "rooms": rooms, "ticked": ticked, "visited_title": visited_title}

    def _fill_from_snapshot(self, snapshot) -> None:
        saved = run_import.player_state(snapshot)
        self.player = Player(
            keys=t.KEYS_CHOICES[1] if snapshot.keys >= 2 else t.KEYS_CHOICES[0],
            coins=(t.COINS_CHOICES[2] if snapshot.coins >= 20
                   else t.COINS_CHOICES[1] if snapshot.coins >= 5 else t.COINS_CHOICES[0]),
            health=t.HEALTH_LOW if saved.low_health else t.HEALTH_FULL if saved.full_health else t.HEALTH_CHOICES[1],
            character=run_import.character_group(snapshot),
            crystal_ball=run_import.CRYSTAL_BALL in snapshot.collectibles,
            magic_8_ball=run_import.MAGIC_8_BALL in snapshot.collectibles,
            telescope_lens=run_import.telescope_lens(snapshot),
            trinkets=frozenset(trinket & 0x7FFF for trinket in snapshot.trinkets),
            knife_piece=KNIFE_PIECE_1 in snapshot.collectibles,
            black_candle=BLACK_CANDLE in snapshot.collectibles,
            luna=LUNA in snapshot.collectibles,
            damocles=any(item in snapshot.collectibles for item in DAMOCLES),
            r_key=snapshot.reseeds > 0)

    def accept_setup(self, answer: dict) -> dict:
        """The card's Generate: remember the answer, then generate the card's floor."""

        with self._lock:
            pending = self._pending_setup or {"floor_label": self.floor_label, "key": None}
            self._pending_setup = None
            floor_label, key = pending["floor_label"], pending["key"]
            first = self._first_floor(floor_label)
            known = {trinket for trinket, _text in t.TRINKET_CHOICES}
            self.player = Player(
                keys=t.KEYS_CHOICES[0] if first else answer.get("keys", t.KEYS_CHOICES[0]),
                coins=t.COINS_CHOICES[0] if first else answer.get("coins", t.COINS_CHOICES[0]),
                health=t.HEALTH_FULL if first else answer.get("health", t.HEALTH_FULL),
                character=answer.get("character", t.CHARACTER_OTHER),
                crystal_ball=bool(answer.get("crystal_ball")), magic_8_ball=bool(answer.get("magic_8_ball")),
                telescope_lens=min(2, max(0, int(answer.get("telescope_lens") or 0))),
                # A first floor starts a new run: nothing is carried yet.
                trinkets=frozenset() if first else frozenset(int(x) for x in answer.get("trinkets", ()) if int(x) in known),
                knife_piece=False if first else bool(answer.get("knife_piece")),
                black_candle=False if first else bool(answer.get("black_candle")),
                luna=False if first else bool(answer.get("luna")),
                damocles=False if first else bool(answer.get("damocles")),
                r_key=bool(answer.get("r_key")))
            if key is not None:
                rooms = {room.index: room.room_type for room in self._played_rooms(key)}
                self._ticked[key] = {int(index): rooms[int(index)] for index in answer.get("visited", ()) if int(index) in rooms}
            self.floor_label = floor_label
            self._generate()
            return self.state()

    def _played_rooms(self, key: tuple[str, str, str]):
        for item in self.route:
            if item.shown is None:
                continue
            floor = item.shown.floor
            if (floor.seed_text, floor.difficulty, floor.floor.name) == key:
                return floor.result.rooms
        return self.shown.floor.result.rooms if self.shown is not None else ()

    def _slot_steps(self, seed: str, difficulty: str) -> dict[int, int]:
        """Stage-seed slot -> how often the floor using it was built again where it stood ("Этаж перестроен").

        Every floor of the run, not just the one being made: a rebuilt floor took another boss from the pool, and the
        Ascent climbs the floor as it last stood (BTAG RLWJ rebuilt its Depths II and both Ascent Depths floors
        follow the rebuilt one)."""

        steps: dict[int, int] = {}
        for (key_seed, key_difficulty, name), count in self._rerolls.items():
            floor = FLOORS.get(name)
            if (key_seed, key_difficulty) != (seed, difficulty) or not count or floor is None:
                continue
            steps[floor_seed_slot(floor.level_stage, floor.alt_path_type or 0)] = count
        return steps

    def _history(self, seed: str, difficulty: str) -> dict[str, FloorVisits]:
        """Rooms ticked in "Visited rooms" on the floors of this seed, counted per floor."""

        history = {}
        for (ticked_seed, ticked_difficulty, floor_name), rooms in self._ticked.items():
            if (ticked_seed, ticked_difficulty) == (seed, difficulty):
                types = list(rooms.values())
                history[floor_name] = FloorVisits(treasure_rooms=types.count(4), planetariums=types.count(24))
        return history

    def _generate(self, snapshot=_READ_SAVE, route: list[str] | None = None) -> bool:
        """Generate the chosen floor. ``snapshot``: the run save to use (default: read the game's one now);
        ``route``: the floors played before it in auto mode (default: this session's)."""

        seed = self.seed
        try:
            decode_seed(seed)
        except (InvalidSeedError, TypeError):
            self._say(self.ui.WEB_TEXT["invalid_seed"], "error")
            return False
        if seed == CATALOG_SEED_TEXT:
            return self._show_catalog()
        floor_name = self._resolved_floor(self.floor_label)
        problem = self._floor_problem(floor_name)
        if problem is not None:
            self._say(problem, "warn")
            return False
        try:
            # The run save (written on entering the floor) knows the exact keys, coins, health and items: use them.
            if snapshot is _READ_SAVE:
                snapshot = find_run_snapshot()
            from_game = run_import.snapshot_matches(snapshot, seed, floor_name)
            player = run_import.player_state(snapshot) if from_game else self.player.state()
            difficulty = self.difficulty
            visits = None
            if from_game:
                visits = FloorVisits(snapshot.treasure_rooms, snapshot.planetariums)
                if snapshot.difficulty in t.GENERATED_DIFFICULTIES and snapshot.difficulty != difficulty:
                    difficulty = self.difficulty = snapshot.difficulty
            reseeds = snapshot.reseeds if from_game else int(self.player.r_key)  # two R Keys: only from the save
            # Dice Room rerolls: the save knows them once the game rewrote it; the button counts them too.
            reroll_key = (seed, difficulty, floor_name)
            rerolls = max(snapshot.rerolls if from_game else 0, self._rerolls.get(reroll_key, 0))
            self._rerolls[reroll_key] = rerolls
            history = {} if reseeds else self._history(seed, difficulty)  # after an R Key the old floors do not count
            played = self._auto_route if route is None else route
            if from_game and self.mode == t.MODE_AUTO and played:
                # The floors this session followed from the first one tell the route (alt path, skipped halves).
                route = played[_last_restart(played):] if reseeds else played
                first = FLOORS.get(route[0])
                if first is not None and first.level_stage == 1:
                    history = {name: FloorVisits() for name in route if name != floor_name}
            # The player's save decides unlocks (curse chances, shop levels, Planetariums, ...); none: all unlocked.
            floor = generate(seed, difficulty, floor_name, player=player, history=history, progress=find_progress(),
                             visits_before=visits, used_bits=run_import.used_bits(snapshot) if from_game else None,
                             reseeds=reseeds, rerolls=rerolls, slot_steps=self._slot_steps(seed, difficulty))
        except LabyrinthNotSupported as error:
            self._say(self.ui.WEB_TEXT["labyrinth"].format(floor=error.floor, skipped=error.skipped), "warn")
            return False
        except UnsupportedFloor:
            self._say(self.ui.WEB_TEXT["floor_unsupported"], "warn")
            return False
        except MissingResources:
            self._say(self.ui.WEB_TEXT["game_missing"], "error")
            return False
        except (FloorNotGenerated, OSError, ValueError) as error:
            self._say(self.ui.WEB_TEXT["generation_failed"].format(error=error), "error")
            return False
        except Exception as error:  # never leave the page waiting after an unexpected error
            self._say(self.ui.WEB_TEXT["generation_failed"].format(error=f"{type(error).__name__}: {error}"), "error")
            return False

        if MORE_OPTIONS in player.collectibles:  # its Treasure Rooms turn into two-item layouts on the first visit
            for room in floor.result.rooms:
                swapped = more_options_entry(floor.catalog, room)
                if swapped is not None:
                    room.assign(swapped)
        # Machines and pickups the save has not unlocked spawn as something else (Confessional -> Soul Heart, ...).
        unlocked = (find_progress() or FULL_PROGRESS).unlocked
        # Trinkets and the character change the rolled pickup subtypes (Daemon's Tail, Mom's Locket, bone hearts).
        # A golden copy counts twice, and only the run save says which are golden: ``player.trinkets`` has the bit
        # stripped, so asking it for the multiplier would call every golden trinket a plain one.
        raw_trinkets = list(snapshot.trinkets) if from_game else list(player.trinkets)
        held_trinkets = {trinket & 0x7FFF: trinket_multiplier(raw_trinkets, player.collectibles, trinket & 0x7FFF)
                         for trinket in raw_trinkets}
        contents = {room.index: room_contents(room.contents_entry.layout if room.contents_entry else None, room.placement_seed,
                                              floor.difficulty, unlocked, player.collectibles,
                                              devil_deals=snapshot.devil_deals if from_game else 0,
                                              room_stage=floor.room_stage, room=room, trinkets=held_trinkets,
                                              characters=frozenset({player.character}))
                    for room in floor.result.rooms}
        items, exact = self._predict_items(floor, player, snapshot if from_game else None)
        # An alt-path choice names two chapters, and an XL floor is a whole chapter: say what the seed really has.
        notes = [floor.display_name] if floor.floor.alt_path or floor.is_xl else []
        if from_game and self.mode == t.MODE_MANUAL:  # auto mode shows the run in its card instead
            notes.append(self.ui.RUN_IMPORT_USED.format(coins=snapshot.coins, keys=snapshot.keys))
        if rerolls:
            notes.append(self.ui.REROLLED_NOTE.format(count=rerolls))
        shown = ShownFloor(floor, contents, items, exact, notes, from_game,
                           self._next_trinket(floor, snapshot if from_game else None, reseeds), rerolls,
                           self._more_options_items(floor, player, snapshot if from_game else None))
        self._show(shown, floor_name)
        self._save_settings()
        self._say(" · ".join(line.replace("\n", " ") for line in notes) or self.ui.WEB_TEXT["generated"])
        return True

    def _show_catalog(self) -> bool:
        """The sprite catalogue instead of a floor (seed TEST MOBS, ``app.sprite_catalog``).

        A real floor is generated first and its rooms are then replaced by the catalogue's pages: everything the map
        and the room panel ask of a floor (its rules, its room files, the Planetarium chance) stays answerable."""

        try:
            floor = generate(CATALOG_SEED_TEXT, "NORMAL", _CATALOG_FLOOR)
        except (MissingResources, UnsupportedFloor, FloorNotGenerated, OSError, ValueError) as error:
            self._say(self.ui.WEB_TEXT["generation_failed"].format(error=error), "error")
            return False
        pages = build_pages()
        rooms = catalog_rooms(pages)
        plan = floor.result.plan
        plan.rooms[:] = rooms
        plan.ghosts.clear()
        # No room map: the pages have no doors, so nothing looks a neighbour up -- and they are laid out on a
        # wider grid than the game's, where a grid index would not fit anyway.
        plan.room_map[:] = [-1] * len(plan.room_map)
        by_index = {room.index: pages[room.index] for room in rooms}
        contents = {index: page.contents() for index, page in by_index.items()}
        self._show(ShownFloor(floor, contents, {}, True, [self.ui.CATALOG_NOTE], pages=by_index), _CATALOG_FLOOR)
        self._save_settings()
        self._say(self.ui.CATALOG_NOTE)
        return True

    def _show(self, shown: ShownFloor, floor_name: str) -> None:
        """Show the floor and put it in the rail: in its old place when it is there already, else last."""

        if self.route and not self.route[0].key.startswith(shown.floor.seed_text + "|"):
            self.route = []
        entry = next((item for item in self.route if item.key == shown.key), None)
        if entry is None:
            self.route.append(RouteEntry(shown.key, shown.floor.display_name, floor_name, shown))
        else:
            entry.shown, entry.name = shown, shown.floor.display_name
        self.shown = shown
        self._room_images.clear()
        self._floor_id += 1

    # --- the auto-mode backup: a run's floors survive closing the app ---------------------------

    def _write_backup(self, snapshot, floor_name: str) -> None:
        """After an auto floor: keep a copy of the run save it came from and the route so far (output/auto_backup).
        A backup of another run is replaced; "Новый забег" deletes it."""

        try:
            backup = self._read_backup()
            if backup is None or backup["seed"] != snapshot.seed_text or backup["difficulty"] != snapshot.difficulty:
                self._clear_backup()
                backup = {"seed": snapshot.seed_text, "difficulty": snapshot.difficulty, "floors": []}
            BACKUP_DIR.mkdir(parents=True, exist_ok=True)
            floors = [item for item in backup["floors"] if item["floor"] != floor_name]
            file_name = "".join(c if c.isalnum() else "_" for c in floor_name) + ".dat"
            (BACKUP_DIR / file_name).write_bytes(snapshot.data)
            entry = next((item for item in self.route if item.floor_name == floor_name), None)
            floors.append({"floor": floor_name, "key": entry.key if entry else "", "name": entry.name if entry else floor_name,
                           "save": file_name})
            order = {name: position for position, name in enumerate(self._auto_route)}
            floors.sort(key=lambda item: order.get(item["floor"], len(order)))
            backup["floors"] = floors
            (BACKUP_DIR / BACKUP_INDEX).write_text(json.dumps(backup, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass  # a convenience only

    @staticmethod
    def _read_backup() -> dict | None:
        try:
            backup = json.loads((BACKUP_DIR / BACKUP_INDEX).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return backup if isinstance(backup, dict) and isinstance(backup.get("floors"), list) else None

    @staticmethod
    def _clear_backup() -> None:
        if not BACKUP_DIR.is_dir():
            return
        for path in BACKUP_DIR.iterdir():
            if path.is_file() and (path.suffix == ".dat" or path.name == BACKUP_INDEX):
                path.unlink(missing_ok=True)

    def _restore_backup(self, snapshot) -> None:
        """A fresh session (or another run shown): take the floors played before from this run's backup."""

        backup = self._read_backup()
        if backup is None or backup.get("seed") != snapshot.seed_text or backup.get("difficulty") != snapshot.difficulty:
            return
        self._auto_route = [item["floor"] for item in backup["floors"]]
        self.route = [RouteEntry(item["key"], item["name"], item["floor"], save=BACKUP_DIR / item["save"])
                      for item in backup["floors"] if item.get("key")]

    def _more_options_items(self, floor: GeneratedFloor, player, snapshot) -> dict[int, list[int]]:
        """Treasure Room index -> the items it would hold if a player picked up More Options before entering it
        (the room then takes a two-item layout, ``contents.room_swap``)."""

        if MORE_OPTIONS in player.collectibles or floor.ascent or floor.difficulty in t.GREED_DIFFICULTIES:
            return {}
        try:
            pools = run_pools(floor.run_seed, level_stage=floor.floor.level_stage, progress=find_progress(),
                              saved=snapshot.item_pools if snapshot is not None else None,
                              character=player.character, collectibles=player.collectibles)
            if pools is None:
                return {}
            found = {}
            for room in floor.result.rooms:
                swapped = more_options_entry(floor.catalog, room)
                if swapped is None:
                    continue
                copy = replace(room, neighbors=set(room.neighbors))
                copy.assign(swapped)
                items = predict_floor([copy], pools.pools, collectibles=player.collectibles | {MORE_OPTIONS},
                                      trinkets=player.trinkets, character=player.character,
                                      item_facts=item_prices())
                found[room.index] = [item.item_id for item in items if item.source == "pedestal"]
            return found
        except Exception:  # a prediction must never break the map
            return {}

    def _predict_items(self, floor: GeneratedFloor, player, snapshot) -> tuple[dict, bool]:
        """Room index -> predicted items, and whether the pool state is known (run save or the first floor)."""

        greed = floor.difficulty in t.GREED_DIFFICULTIES
        if floor.ascent:
            return {}, False  # the way back up: its Treasure and boss rooms were emptied on the way down
        try:
            pools = run_pools(floor.run_seed, level_stage=floor.floor.level_stage, progress=find_progress(),
                              saved=snapshot.item_pools if snapshot is not None else None,
                              character=player.character, greed=greed, collectibles=player.collectibles)
            if pools is None:
                return {}, False
            by_room: dict[int, list] = {}
            for item in predict_floor(floor.result.rooms, pools.pools, collectibles=player.collectibles,
                                      trinkets=player.trinkets, rosary_bead=player.rosary_bead,
                                      character=player.character, greed=greed,
                                      first_boss_room=floor.result.specials.boss_room if floor.is_xl else None,
                                      strange_door=floor.strange_door, item_facts=item_prices()):
                by_room.setdefault(item.room_index, []).append(item)
            return by_room, pools.exact
        except Exception:  # a prediction must never break the map
            return {}, False

    @staticmethod
    def _next_trinket(floor: GeneratedFloor, snapshot, reseeds: int) -> int | None:
        """The trinket the game gives next on this floor: from the run save's trinket pool, or on a run's first floor
        from the run seed; None when neither is known."""

        try:
            table = trinket_table(str(GameResources().root))
            if not table:
                return None
            if snapshot is not None and snapshot.item_pools is not None:
                pool = TrinketPool.from_save(snapshot.item_pools)
            elif floor.floor.level_stage == 1 and not floor.floor.alt_path and not floor.ascent and not reseeds:
                pool = TrinketPool.new_run(floor.run_seed, table)
            else:
                return None
            if pool is None:
                return None
            return pool.next(trinket_unlocked(table, find_progress()), table) or None
        except Exception:  # a prediction must never break the map
            return None

    # --- the next floor ---------------------------------------------------------------

    def _after(self, label: str | None, greed: bool) -> str | None:
        floors = list(t.GREED_FLOOR_ORDER if greed else t.FLOOR_CHOICES)
        if not greed and label in t.FLOOR_AFTER:
            return t.FLOOR_AFTER[label]
        position = floors.index(label) + 1 if label in floors else len(floors)
        return floors[position] if position < len(floors) else None

    def _following(self, floor: GeneratedFloor) -> str | None:
        greed = floor.difficulty in t.GREED_DIFFICULTIES
        following = self._after(label_of(_played_name(floor)), greed)
        if floor.is_xl:
            following = self._after(following, greed)  # an XL floor was both floors of its chapter
        return following

    def _ahead(self) -> list[dict]:
        """The next few floors down the list after the shown one, shown greyed in the rail.

        Auto mode follows the game, and a floor with a door of its own (Blue Womb) is not on the way down at all
        unless the run opened it -- it is left out there, and shows up in the rail once it is really played. Manual
        mode lists it, because "Следующий этаж" does offer it; the note says what it takes to get in."""

        if self.shown is None:
            return []
        ahead, label = [], self._following(self.shown.floor)
        greed = self.shown.floor.difficulty in t.GREED_DIFFICULTIES
        progress = find_progress() or FULL_PROGRESS
        while label is not None and len(ahead) < 3:
            optional = self.ui.OPTIONAL_FLOORS.get(label)
            if not (optional and self.mode == t.MODE_AUTO):
                ahead.append({"name": self._shown_floor_name(label, progress), "optional": optional})
            label = self._after(label, greed)
        return ahead

    def show_floor(self, key: str) -> dict:
        """Show a floor generated earlier in this run again (a click on it in the rail)."""

        with self._lock:
            entry = next((item for item in self.route if item.key == key), None)
            if entry is None:
                return self.state()
            if entry.shown is None and entry.save is not None:  # from the backup: generate it again from its save
                try:
                    snapshot = parse_game_state(entry.save.read_bytes(), str(entry.save))
                except (OSError, ValueError, struct.error):
                    self._say(self.ui.WEB_TEXT["backup_broken"], "warn")
                    return self.state()
                played = self._auto_route[:self._auto_route.index(entry.floor_name)] \
                    if entry.floor_name in self._auto_route else []
                self.floor_label = label_of(entry.floor_name)
                self._generate(snapshot, played)
                return self.state()
            if entry.shown is not None:
                self.shown = entry.shown
                self._room_images.clear()
                self._floor_id += 1
                self.floor_label = label_of(_played_name(entry.shown.floor))
            return self.state()

    # --- auto mode ----------------------------------------------------------------------

    def auto_start(self, snapshot=None) -> dict:
        """Generate the floor the game saved last (seed, difficulty, floor and player all from the save)."""

        with self._lock:
            self._auto_start(snapshot)
            return self.state()

    def _auto_start(self, snapshot=None) -> bool:
        snapshot = snapshot or find_run_snapshot()
        if snapshot is None:
            self._say(self.ui.RUN_IMPORT_NONE, "warn")
            return False
        floor_name = run_import.snapshot_floor(snapshot)
        if floor_name is None:
            self._say(self.ui.RUN_IMPORT_UNKNOWN_FLOOR, "warn")
            return False
        if snapshot.difficulty not in t.GENERATED_DIFFICULTIES:
            self._say(self.ui.AUTO_GREED, "warn")
            return False
        if snapshot.seed_text != self.seed.strip().upper() or (self.route and not self._auto_route):
            self._auto_route, self.route = [], []  # a new run (or floors of manual mode)
        if not self._auto_route:
            self._restore_backup(snapshot)
        self.seed = snapshot.seed_text
        self.difficulty = snapshot.difficulty
        self.floor_label = label_of(floor_name)
        # The run save does not list the floors already played: only a session that saw the first floor knows the route.
        first = FLOORS.get(self._auto_route[0]) if self._auto_route else None
        route_known = snapshot.level_stage == 1 or (first is not None and first.level_stage == 1)
        self.run_info = {
            "seed": snapshot.seed_text, "difficulty": snapshot.difficulty.title(), "floor": floor_name,
            "coins": snapshot.coins, "keys": snapshot.keys, "bombs": snapshot.bombs,
            "treasures": snapshot.treasure_rooms, "player_type": snapshot.player_type,
            "health": self._health_text(snapshot), "mid_run": None if route_known else self.ui.AUTO_MID_RUN,
        }
        if not self._generate(snapshot):
            return False
        if self.shown is not None:  # the card says the floor the way the game does ("Burning Basement II")
            self.run_info["floor"] = self.shown.floor.display_name
        if floor_name not in self._auto_route:
            self._auto_route.append(floor_name)
        self._write_backup(snapshot, floor_name)
        return True

    @staticmethod
    def _health_text(snapshot) -> str:
        saved = run_import.player_state(snapshot)
        return t.HEALTH_LOW if saved.low_health else t.HEALTH_FULL if saved.full_health else t.HEALTH_CHOICES[1]

    def auto_next(self) -> dict:
        with self._lock:
            if self.shown is None:
                self._auto_start()
                return self.state()
            snapshot = find_run_snapshot()
            if snapshot is None:
                self._say(self.ui.RUN_IMPORT_NONE, "warn")
                return self.state()
            current = self.shown.floor
            same_floor = snapshot.seed_text == current.seed_text and run_import.snapshot_floor(snapshot) == _played_name(current)
            # The game can build a floor again without leaving it (Forget Me Now, the Dice Room's five pips), and the
            # save says so only once it has been written. Making the floor again from the save is right either way --
            # it is the same map when nothing changed -- so the warning is said afterwards instead of blocking, which
            # used to leave "Новый забег" as the only way on.
            rerolls_before = self.shown.rerolls
            built = self._auto_start(snapshot)
            if built and same_floor and self.shown is not None and self.shown.rerolls <= rerolls_before:
                self._say(self.ui.AUTO_NOT_DESCENDED, "warn")
            return self.state()

    def reroll_floor(self, step: int = 1) -> dict:
        """The Dice Room's five pips were used (``step`` 1), or that was a mistake (-1): make the shown floor again
        from its stage seed stepped once more, with everything else as it was."""

        with self._lock:
            shown = self.shown
            if shown is None or shown.floor.ascent or shown.floor.difficulty in t.GREED_DIFFICULTIES:
                return self.state()
            floor = shown.floor
            key = (floor.seed_text, floor.difficulty, floor.floor.name)
            self._rerolls[key] = max(0, shown.rerolls + (-1 if int(step or 1) < 0 else 1))
            self.seed, self.difficulty, self.floor_label = floor.seed_text, floor.difficulty, label_of(floor.floor.name)
            if self._generate():
                self._say(self.ui.REROLLED.format(count=self._rerolls[key]) if self._rerolls[key] else self.ui.REROLL_UNDONE)
            return self.state()

    def new_run(self) -> dict:
        """Forget the floors of this run; the next "Начать" reads whatever run the game has saved then."""

        with self._lock:
            self.shown = None
            self.route = []
            self._auto_route = []
            self.run_info = None
            self._room_images.clear()
            self._floor_id += 1
            self._clear_backup()
            self._say("")
            return self.state()

    # --- the map --------------------------------------------------------------------------

    def icons(self) -> dict:
        if self._icons is None:
            self._icons = load_minimap_icons(ICON_DIR) if (ICON_DIR / "icons.json").is_file() else {}
        return self._icons

    def _names_of_items(self) -> dict[int, str]:
        if self._names is None:
            try:
                self._names = item_names(str(GameResources().root))
            except Exception:
                self._names = {}
        return self._names

    def _descriptions(self) -> tuple[dict[int, str], dict[int, str]]:
        """Localized pickup text, with the same generation notes as the setup panel."""
        column = ENGLISH if self.language == "en" else RUSSIAN
        try:
            root = str(GameResources().root)
            items = item_descriptions(root, column).copy()
            trinkets = trinket_descriptions(root, column).copy()
        except Exception:
            items, trinkets = {}, {}
        for item, _, name in SETUP_ITEMS:
            items[item] = getattr(self.ui, name).split(" — ", 1)[1]
        trinkets[152] = self.ui.ITEM_TELESCOPE_LENS_CYCLE.split(" — ", 1)[1]
        for trinket, label in self.ui.TRINKET_CHOICES:
            if trinket in (7, 102, 187):
                trinkets[trinket] = label.split(" — ", 1)[1]
        return items, trinkets

    def _pill_table(self, run_seed: int) -> list[dict]:
        """Colour -> effect for this run's pills; empty when the game files cannot be read."""

        column = ENGLISH if self.language == "en" else RUSSIAN
        return list(_pill_rows(run_seed, find_progress(), column))

    @staticmethod
    def _trinket_name(trinket_id: int) -> str:
        try:
            return trinket_names(str(GameResources().root)).get(trinket_id, f"#{trinket_id}")
        except Exception:
            return f"#{trinket_id}"

    def _pocket_rows(self, contents: list[dict], run_seed: int, pills: list[dict] | None = None) -> list[dict]:
        """The cards and pills of the room by name: the subtype is predicted (``contents.pocket``), the pill's
        effect comes from the run's own colour table, and a card with no face of its own shows none.

        ``pills``: the run's colour table when the caller has it already (the map asks room by room)."""

        names = card_names()
        effects = {row["colour"]: row["name"] for row in
                   (self._pill_table(run_seed) if pills is None else pills)}
        rows = []
        for point in contents:
            found = point.get("resolved")
            if found is None or found["entity_type"] != 5 or not found["subtype"]:
                continue
            subtype = found["subtype"]
            if found["variant"] in (CARD, RANDOM_RUNE):
                rows.append({"icon": f"/assets/cards/{subtype}.png", "name": names.get(subtype, f"#{subtype}"),
                             "text": ""})
            elif found["variant"] == PILL:
                colour = subtype & ~HORSE_PILL
                rows.append({"icon": f"/assets/pills/{colour}.png",
                             "name": effects.get(colour, f"#{colour}"),
                             "text": self.ui.HORSE_PILL_NOTE if subtype & HORSE_PILL else ""})
        return rows

    def _floor_data(self, shown: ShownFloor) -> dict:
        floor = shown.floor
        rooms = floor.result.rooms
        markers = floor_markers(floor.floor.level_stage, rooms)
        first_column, last_column, first_row, last_row = map_bounds(rooms, markers)
        columns, rows = last_column - first_column + 1, last_row - first_row + 1
        width = columns * (MAP_CELL_W + MAP_GAP) - MAP_GAP + 2 * MAP_MARGIN
        height = rows * (MAP_CELL_H + MAP_GAP) - MAP_GAP + 2 * MAP_MARGIN
        geometry = MapGeometry(width, height, first_column, last_column, first_row, last_row, MAP_CELL_W, MAP_CELL_H,
                               MAP_GAP, MAP_MARGIN, MAP_MARGIN)
        badges = room_badges(rooms)
        occupied = {cell for room in rooms for cell in room.cells}
        pills = self._pill_table(floor.run_seed)
        room_data = []
        for room in rooms:
            center = room_center(room, geometry)
            predicted = shown.items.get(room.index, [])
            page = shown.pages.get(room.index)
            page_title = None if page is None else (page.english_title or page.title if self.language == "en" else page.title)
            key = icon_key(room, start_room=page is None)
            # The box the room's own picture fills, including the internal gaps of a multi-cell room.
            left, top, right, bottom = room_art_box(room, geometry)
            room_data.append({
                # The type is told by the icon in the corner and by the room itself, so the map carries the grid
                # number instead of the type's name: it is what the user points at when something looks wrong.
                "index": room.index, "type": room.room_type, "grid": room.grid_index,
                # A catalogue page is named in the tooltip instead of being numbered (app.sprite_catalog).
                "title": page_title,
                "start": room.index == 0 and page is None, "hidden": room.room_type in HIDDEN_ROOM_TYPES,
                # The shape of the room's own drawing, walls and all -- not just its cells, see room_art_rects.
                "path": _outline_path(tuple(room_art_rects(room, geometry, occupied))),
                "box": [left, top, right - left, bottom - top],
                "cx": round(center[0], 1), "cy": round(center[1], 1),
                # Where its type icon goes, worked out the same way the PNG does it (corner_mark_center).
                "mark_at": [round(value) for value in corner_mark_center(room, geometry, occupied)],
                "icon": key if key in self.icons() else None,
                "mark": None if key in self.icons() or key is None else key,
                "badge": badges.get(room.index),
                # Whether the panel has anything to say about this room: everything else it could show is on the
                # map already, so a room without items does not open at all.
                "panel": False if page is not None else bool(predicted) or bool(shown.more_options.get(room.index))
                or bool(shown.random_trinket_cells(room.index)) or room.room_type == DICE_ROOM
                # A card or a pill is drawn on the map, but only the panel can name it.
                or bool(self._pocket_rows(shown.contents.get(room.index, []), floor.run_seed, pills)),
            })
        links = []
        for own, other in door_links(rooms, floor.result.room_map):
            (x1, y1), (x2, y2) = geometry.cell_box(*own).center, geometry.cell_box(*other).center
            links.append([x1, y1, x2, y2])
        marker_data = []
        for marker in markers:
            box = geometry.cell_box(*marker.cell)
            if marker.link_from is not None:
                (x1, y1), (x2, y2) = geometry.cell_box(*marker.link_from).center, box.center
                links.append([x1, y1, x2, y2])
            # Centred on its cell, like the PNG draws it (map_image._draw_marker): it is wider than a cell, so the
            # page used to shift it left by a share of its own size -- which stopped being right when the cell
            # stopped being square.
            mark_width = round(MAP_CELL_H * 1.25)
            centre_x, centre_y = box.center
            marker_data.append({"x": round(centre_x - mark_width / 2), "y": round(centre_y - MAP_CELL_H / 2),
                                "w": mark_width, "h": MAP_CELL_H, "image": marker.image})
        return {"key": shown.key, "name": self.ui.CATALOG_TITLE if shown.pages else floor.display_name,
                "seed": floor.seed_text, "difficulty": floor.difficulty.title(),
                "width": width, "height": height, "rooms": room_data, "links": links, "markers": marker_data,
                "corner_icon": MAP_CORNER_ICON,
                "notes": shown.notes, "from_game": shown.from_game, "room_count": len(rooms), "rerolls": shown.rerolls,
                # Whether "Этаж перестроен" applies here (``reroll_floor`` refuses the Ascent and Greed).
                "can_rebuild": not floor.ascent and floor.difficulty not in t.GREED_DIFFICULTIES,
                "planetarium": self._next_planetarium(shown),
                "pills": pills}

    def _next_planetarium(self, shown: ShownFloor) -> int | None:
        """The Planetarium chance of the floor after this one, in whole percent; None where there is no such floor.

        It counts what the run had entered before this floor, so it answers the question the player actually has on
        the floor: go down without this Treasure Room and the next floor has this much chance. Entering it here
        lowers the number, and the app sees that when the next floor is made."""

        if shown.floor.difficulty in t.GREED_DIFFICULTIES:
            # Greed has no Planetariums at all, and its floor order runs through names that ARE chapter floors
            # (Caves I, Depths I, Womb I, Sheol), so without this the rail showed a chance for a room the mode
            # never builds: 0 rooms of type 24 in all 123 dumped Greed floors, and the generator places none.
            return None
        label = self._following(shown.floor)
        if label is None:
            return None
        following = FLOORS.get(self._resolved_floor(label))
        if following is None:  # the Ascent has no Planetariums to roll, and neither do the Greed-only floors
            return None
        before, rules = shown.floor.visits_before, shown.floor.result.rules
        return round(planetarium_chance(following.level_stage, before.treasure_rooms, before.planetariums,
                                        rules.player, alt_path=following.alt_path) * 100)

    def room(self, index: int) -> dict:
        """The room panel: its name, what the game gives there and the view variants to switch between."""

        with self._lock:
            shown = self.shown
            room = self._room_by_index(index)
            if shown is None or room is None:
                return {}
            items = shown.items.get(room.index, [])
            names = self._names_of_items()
            item_texts, trinket_texts = self._descriptions()
            lines = []
            for source, title in (("pedestal", self.ui.ITEMS_PEDESTAL), ("shop", self.ui.ITEMS_SHOP),
                                  ("crane", self.ui.ITEMS_CRANE), ("boss reward", self.ui.ITEMS_BOSS)):
                chosen = [{"id": item.item_id, "name": names.get(item.item_id, f"#{item.item_id}"),
                           "text": item_texts.get(item.item_id, ""),
                           "price": self.ui.coins(item.price)}
                          for item in items if item.source == source]
                if chosen:
                    lines.append({"title": title, "items": chosen})
            more_options = [{"id": item, "name": names.get(item, f"#{item}"), "text": item_texts.get(item, "")}
                            for item in shown.more_options.get(room.index, [])]
            trinket = None
            if shown.random_trinket_cells(room.index):
                trinket = {"note": self.ui.WEB_TEXT["trinket_next_note"] if shown.trinket else self.ui.WEB_TEXT["trinket_unknown"]}
                if shown.trinket:
                    trinket.update(id=shown.trinket, name=self._trinket_name(shown.trinket),
                                   text=trinket_texts.get(shown.trinket, ""))
            dice = (dice_floor_face(room.placement_seed)
                    if room.room_type == DICE_ROOM and room.placement_seed is not None else None)
            contents = shown.contents.get(room.index, [])
            pocket = self._pocket_rows(contents, shown.floor.run_seed)
            has_layout = room.contents_entry is not None and room.contents_entry.layout is not None
            return {
                "index": room.index, "grid_index": room.grid_index, "type": room.room_type,
                "name": self.ui.ROOM_TYPE_TITLES.get(room.room_type, str(room.room_type)), "icon": icon_key(room),
                "variant": room.variant, "items": lines, "items_exact": shown.items_exact, "trinket": trinket,
                "more_options": None if not more_options else {"title": self.ui.MORE_OPTIONS_TITLE, "note": self.ui.MORE_OPTIONS_NOTE,
                                                               "items": more_options},
                "approximate": self.ui.ITEMS_APPROXIMATE if items and not shown.items_exact else None,
                "sale_note": self.ui.SHOP_SALE_NOTE if any(item.price for item in items) else None,
                "shop_note": self.ui.SHOP_GREED_NOTE if room.room_type == 2 and room.subtype < 100
                and shown.floor.floor.level_stage >= t.SHOP_GREED_LEVEL and shown.floor.floor.level_stage <= 8
                and shown.floor.difficulty not in t.GREED_DIFFICULTIES else None,
                "dice": None if dice is None else {"title": self.ui.DICE_FACE_TITLE.format(pips=dice), "text": self.ui.DICE_FACE_EFFECTS[dice],
                                                   "reroll": dice == DICE_REROLL_FACE, "rerolls": shown.rerolls},
                "pocket": None if not pocket else {"title": self.ui.POCKET_TITLE, "items": pocket},
                "has_layout": has_layout,
                "details": room_tooltip(room, contents),
            }

    def _room_by_index(self, index: int):
        if self.shown is None:
            return None
        return next((room for room in self.shown.floor.result.rooms if room.index == int(index)), None)

    def room_image(self, index: int, view: int | None = None, tile: bool = False) -> bytes | None:
        """The room drawn as PNG (``view``: a sampled variant of its random spawns, None: the most likely).

        ``tile``: the small copy the map is built out of, a quarter of the size of the one the room panel opens."""

        with self._lock:
            shown = self.shown
            room = self._room_by_index(index)
            if shown is None or room is None or room.contents_entry is None or room.contents_entry.layout is None:
                return None
            cache_key = (shown.key, room.index, view, tile)
            found = self._room_images.get(cache_key)
            if found is not None:
                return found
            floor_id = self._floor_id
            floor = shown.floor
            layout = room.contents_entry.layout
            items = shown.items.get(room.index, [])
            doors = door_openings(room, layout, floor.result.room_map, floor.result.rooms,
                                  floor_markers(floor.floor.level_stage, floor.result.rooms))
            floor_name, stage_type = room_look(floor, room)
            page = shown.pages.get(room.index)
            if page is not None:  # a catalogue page draws itself: its own floor, its own doors, its own labels
                floor_name, stage_type, doors = page.floor_name, page.stage_type, page.doors
            width, height = MAP_TILE if tile else ROOM_IMAGE_SIZE
            # The game's walls are thicker than the grid cell draw_room sizes by: leave room for them.
            extra = 2 * max(0.0, bd.ART_WALL / bd.ART_CELL - 1)
            fit_w = int(width * layout.grid_width / (layout.grid_width + extra))
            fit_h = int(height * layout.grid_height / (layout.grid_height + extra))
            arguments = dict(
                contents=shown.contents.get(room.index, []), shape=room.shape, room_type=room.room_type,
                room_subtype=room.subtype, floor_name=floor_name, stage_type=stage_type, doors=doors,
                variant_seed=room.grid_index, view_seed=view, show_background=True, max_width=fit_w,
                placement_seed=room.placement_seed, room_stage=floor.room_stage,
                max_height=fit_h, min_cell=4 if tile else 16, max_cell=160,
                art_aspect=room_art_aspect(room, MAP_CELL_W, MAP_CELL_H, MAP_GAP) if tile else None,
                dice_face=page.dice_face if page is not None else
                dice_floor_face(room.placement_seed) if room.room_type == DICE_ROOM else None,
                labels=page.labels() if page is not None else None,
                items=page.items if page is not None else
                {item.cell: item.item_id for item in items if item.cell is not None and item.pickup is None},
                reward_items=tuple(item.item_id for item in items if item.source == "boss reward"),
                shop_pickups={item.cell: item.pickup for item in items if item.cell is not None and item.pickup},
                grid_lines=False,
                trinkets={cell: shown.trinket for cell in shown.random_trinket_cells(room.index)}
                if shown.trinket else None)
        with self._draw_lock:
            found = self._room_images.get(cache_key)  # another thread may have drawn this very room meanwhile
            if found is not None:
                return found
            image = draw_room(layout, **arguments)
            buffer = io.BytesIO()
            image.save(buffer, format="PNG", compress_level=1)
            data = buffer.getvalue()
            with self._lock:
                if self._floor_id == floor_id:  # another floor is shown now: its cache is not ours to fill
                    self._room_images[cache_key] = data
            return data

    # --- export -------------------------------------------------------------------------

    def _export_path(self, suffix: str) -> Path:
        floor = self.shown.floor
        path = t.OUTPUT_DIR / "maps" / f"{floor.seed_text.replace(' ', '')}_{floor.difficulty}_{floor.floor.slug}{suffix}"
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def open_output_folder(self) -> dict:
        t.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        os.startfile(str(t.OUTPUT_DIR))
        return {}

    def export_json(self) -> dict:
        with self._lock:
            if self.shown is not None:
                path = self._export_path(".json")
                path.write_text(json.dumps(floor_to_dict(self.shown.floor), indent=2, ensure_ascii=False), encoding="utf-8")
                self._say(self.ui.WEB_TEXT["exported"].format(path=path))
            return self.state()

    def export_png(self) -> dict:
        with self._lock:
            if self.shown is not None:
                floor = self.shown.floor
                path = self._export_path(".png")
                # Every room drawn as it is, the same picture the page's map is made of.
                pictures = {}
                for room in floor.result.rooms:
                    data = self.room_image(room.index, tile=True)
                    if data is not None:
                        pictures[room.index] = Image.open(io.BytesIO(data))
                # A room drawn as it is needs the room: let the cells grow until the floor fills the picture.
                image, _ = draw_map(floor.result.rooms, floor.result.room_map, 1400, 900, self.icons(),
                                    max_cell=MAP_TILE[1], markers=floor_markers(floor.floor.level_stage, floor.result.rooms),
                                    room_pictures=pictures, start_mark=self.ui.WEB_TEXT["start_mark"])
                image.save(path)
                self._say(self.ui.WEB_TEXT["exported"].format(path=path))
            return self.state()

    # --- start-up, the game folder and the saves -----------------------------------------

    def startup(self) -> dict:
        """What the page must do first: find the game (first run), warn about its version, ask for the saves."""

        with self._lock:
            ready = game_files_ready() and (ICON_DIR / "icons.json").is_file()
            if FROZEN and ready:
                from assets import packaged_assets_ready

                ready = packaged_assets_ready()
            answer = {"game_ready": ready, "version_warning": self._version_warning() if ready else None,
                      "ask_saves": ready and self._should_ask_saves()}
        self._start_warm_up()
        return answer

    def _start_warm_up(self) -> None:
        """Read the room files in the background, so the first Generate does not wait ~1.6 s for them.

        It starts only once the page has asked for its state, and a moment later still: the parsing holds the GIL,
        and doing it while the window loads its page made every one of the page's 50 requests wait (2 s to load,
        against 0.2 s now).
        """

        if self._warm_up_started or not game_files_ready():
            return
        self._warm_up_started = True
        timer = threading.Timer(WARM_UP_DELAY, warm_up)
        timer.daemon = True
        timer.start()

    def _version_warning(self) -> str | None:
        if not self.show_version_warning:
            return None
        version = read_game_version()
        order = 0 if version is None else compare_with_reference(version)
        if order == 0:
            return None
        text = self.ui.GAME_NEWER if order > 0 else self.ui.GAME_OLDER
        return text.format(game=version_text(version), reference=version_text(REFERENCE_VERSION))

    @staticmethod
    def _should_ask_saves() -> bool:
        """No saves found automatically: ask once (Settings can always change it)."""

        settings = load_settings()
        if save_dirs() or settings.get("save_folder_asked"):
            return False
        save_settings({**settings, "save_folder_asked": "1"})
        return True

    def prepare_game(self) -> dict:
        """Copy the needed game files into cache: {"ok": True, "message": [...]} or {"ok": False, "need_game": True}."""

        with self._lock:
            if find_game_dir() is None:
                return {"ok": False, "need_game": True, "message": list(self.ui.GAME_NOT_FOUND)}
            return self._copy_game_files(saved_game_dir() is None)

    def _copy_game_files(self, found_automatically: bool) -> dict:
        folder = find_game_dir()
        try:
            game_files_root()
            if FROZEN:
                from assets import prepare_packaged_assets

                prepare_packaged_assets()
            self._icons = None
            icons = self.icons() if (ICON_DIR / "icons.json").is_file() else load_minimap_icons(ICON_DIR)
            self._icons = icons
        except Exception as error:  # unreadable archives etc.: say what happened
            return {"ok": False, "message": [paragraph.format(folder=folder, error=error) for paragraph in self.ui.GAME_READ_FAILED]}
        message = [paragraph.format(folder=folder, how=self.ui.GAME_FOUND_HOW["auto" if found_automatically else "picked"])
                   for paragraph in self.ui.GAME_FOUND]
        if not icons:
            message.append(self.ui.GAME_FOUND_NO_ICONS)
        threading.Thread(target=warm_up, daemon=True).start()
        return {"ok": True, "message": message, "version_warning": self._version_warning(),
                "ask_saves": self._should_ask_saves()}

    def pick_game(self) -> dict:
        """Ask for isaac-ng.exe: {"ok": True, ...} once it is in a game folder, {"wrong": True} for another file,
        {"cancelled": True} when the dialog was closed."""

        if self._pick_file is None:
            return {"cancelled": True}
        picked = self._pick_file(self.ui.WEB_TEXT["pick_game"], ("Isaac (*.exe)", f"{self.ui.WEB_TEXT['all_files']} (*.*)"))
        if not picked:
            return {"cancelled": True}
        folder = game_dir_from_selection(picked)
        if folder is None:
            return {"wrong": True, "message": list(self.ui.GAME_WRONG_FOLDER)}
        with self._lock:
            before = find_game_dir()
            remember_game_dir(folder)
            if before != find_game_dir():
                forget_game_files()  # copy the room lists, boss pools and icons from the new folder
            result = self._copy_game_files(False)
            return {**result, "settings": self.settings_info()}

    def auto_game(self) -> dict:
        with self._lock:
            before = find_game_dir()
            forget_game_dir()
            if find_game_dir() is None:  # nothing found automatically: keep the picked folder
                if before is not None:
                    remember_game_dir(before)
                return {"settings": self.settings_info(), "note": self.ui.WEB_TEXT["game_auto_failed"]}
            if find_game_dir() != before:
                forget_game_files()
                result = self._copy_game_files(True)
                return {"settings": self.settings_info(), "message": result.get("message")}
            return {"settings": self.settings_info()}

    def pick_saves(self, force_path: str | None = None) -> dict:
        """Ask for the saves folder: {"empty": path} when it has no saves (the page asks whether to use it anyway)."""

        if force_path:
            picked = force_path
        else:
            if self._pick_folder is None:
                return {"cancelled": True}
            picked = self._pick_folder(self.ui.WEB_TEXT["pick_saves"])
            if not picked:
                return {"cancelled": True}
            if not has_saves(Path(picked)):
                return {"empty": picked, "message": list(self.ui.SAVES_EMPTY)}
        with self._lock:
            remember_save_dir(Path(picked))
            self._say(self.ui.SAVES_CHANGED)
            return {"settings": self.settings_info()}

    def auto_saves(self) -> dict:
        with self._lock:
            if saved_save_dir() is not None:
                remember_save_dir(None)
                self._say(self.ui.SAVES_CHANGED)
            return {"settings": self.settings_info()}

    def settings_info(self) -> dict:
        game = find_game_dir()
        folders = save_dirs()
        return {"game": str(game) if game else None,
                "game_mode": self.ui.WEB_TEXT["picked"] if saved_game_dir() else self.ui.WEB_TEXT["found_auto"] if game else "",
                "saves": [str(folder) for folder in folders],
                "saves_mode": self.ui.WEB_TEXT["picked"] if saved_save_dir() else self.ui.WEB_TEXT["found_auto"] if folders else "",
                "show_version_warning": self.show_version_warning, "language": self.language,
                "version_warning": self._version_warning()}


@lru_cache(maxsize=8)
def _pill_rows(run_seed: int, progress: SaveProgress | None, column: int) -> tuple[dict, ...]:
    """This run's pill colours and labels, cached per run, save file and language.

    The page asks for the table once for the panel and once for every room that holds a pill, and working it out
    means reading the save and shuffling the whole effect list. A changed save is a different ``progress``, hence a
    new entry: nothing has to be invalidated by hand.
    """

    try:
        root = str(GameResources().root)
        names = pill_effect_names(root, column)
        table = pill_effects(run_seed, pill_table(root), (progress or FULL_PROGRESS).unlocked)
    except Exception:
        return ()
    return tuple({"colour": colour, "effect": effect, "name": names.get(effect, f"#{effect}")}
                 for colour, effect in sorted(table.items()))


@lru_cache(maxsize=512)
def _outline_path(rects: tuple[tuple[int, int, int, int], ...], radius: float = 9, inner_radius: float = 5) -> str:
    """An SVG path around the union of the room's rectangles, corners rounded (concave ones a little less).

    Cached per set of rectangles (2026-10-23): a room's outline depends on nothing but its own shape and place, and
    rasterising it at ``_UNIT`` was by far the most expensive thing in the floor the page is sent -- which it is
    sent again on every call, since each one answers with the whole state. On the sprite catalogue, whose pages are
    rooms many cells wide, it was 1.6 s of the 2.1 s a single ``state()`` took (3.4 million cells filled), so every
    press in the window waited a second and a half for pictures that had not changed.
    """

    filled = set()
    for left, top, right, bottom in rects:  # right/bottom are the next cell's edge: the rectangles are half-open
        for x in range(left // _UNIT, right // _UNIT):
            for y in range(top // _UNIT, bottom // _UNIT):
                filled.add((x, y))
    edges: dict[tuple[int, int], tuple[int, int]] = {}
    for x, y in filled:  # clockwise on screen: the room is on the right of every edge
        if (x, y - 1) not in filled:
            edges[(x, y)] = (x + 1, y)
        if (x + 1, y) not in filled:
            edges[(x + 1, y)] = (x + 1, y + 1)
        if (x, y + 1) not in filled:
            edges[(x + 1, y + 1)] = (x, y + 1)
        if (x - 1, y) not in filled:
            edges[(x, y + 1)] = (x, y)
    paths = []
    while edges:
        start = min(edges)
        loop, point = [start], edges.pop(start)
        while point != start:
            loop.append(point)
            point = edges.pop(point)
        corners = [p for i, p in enumerate(loop)
                   if (p[0] - loop[i - 1][0], p[1] - loop[i - 1][1]) != (loop[(i + 1) % len(loop)][0] - p[0], loop[(i + 1) % len(loop)][1] - p[1])]
        points = [(x * _UNIT, y * _UNIT) for x, y in corners]
        parts = []
        count = len(points)
        for i, (x, y) in enumerate(points):
            (px, py), (nx, ny) = points[i - 1], points[(i + 1) % count]
            din, dout = (_sign(x - px), _sign(y - py)), (_sign(nx - x), _sign(ny - y))
            convex = din[0] * dout[1] - din[1] * dout[0] > 0
            r = min(radius if convex else inner_radius, abs(x - px + y - py) / 2, abs(nx - x + ny - y) / 2)
            a = (x - din[0] * r, y - din[1] * r)
            b = (x + dout[0] * r, y + dout[1] * r)
            parts.append(f"{'M' if i == 0 else 'L'}{a[0]:g} {a[1]:g}Q{x} {y} {b[0]:g} {b[1]:g}")
        paths.append("".join(parts) + "Z")
    return "".join(paths)


def _sign(value: float) -> int:
    return (value > 0) - (value < 0)
