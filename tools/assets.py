"""Rebuild the room-view sprites in ``src/IMbS/render/assets`` from the user's own game files.

The game is only read, never started. Optional wiki downloads fill icons the
game archives cannot provide.

    python tools/assets.py doors
    python tools/assets.py rocks
    python tools/assets.py pits
    python tools/assets.py keepers
    python tools/assets.py grid-icons
    python tools/assets.py entity-icons [--replace] [--limit N]
    python tools/assets.py segments                    # the bodies of Larry Jr., Chub and their kin
    python tools/assets.py wiki-icons [--limit N]      # downloads from bindingofisaacrebirth.wiki.gg
    python tools/assets.py fandom-icons                # downloads per tools/fandom_icon_map.tsv
    python tools/assets.py replace-icons               # OVERWRITES icons listed in tools/wiki_icon_replacements.tsv
    python tools/assets.py all [--with-downloads]      # every step above, which is what a fresh clone needs

``--help`` lists them all; ``all`` is the one to run after cloning.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from functools import lru_cache
from io import BytesIO
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree

V4 = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V4 / "src"))

from PIL import Image  # noqa: E402

from IMbS.game_data.anm2 import parse_anm2  # noqa: E402
from IMbS.game_data.archive import Archive, ArchiveError, ArchiveStack  # noqa: E402
from IMbS.game_data.install import packed_dir  # noqa: E402
from IMbS.game_data.resources import game_files_root  # noqa: E402
from IMbS.game_data.rooms import load_room_file  # noqa: E402
from IMbS.render.sprites import ASSETS  # noqa: E402
from IMbS.paths import FROZEN  # noqa: E402

NEWEST_FIRST = ("repentance.a", "afterbirthp.a", "afterbirth.a", "graphics.a")
WIKI_SOURCES = ASSETS / "entity_icons" / "_wiki_sources.json"
BROWSER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0 Safari/537.36"
ROOM_FILES = (
    "00.special rooms.stb", "01.basement.stb", "02.cellar.stb", "03.burning basement.stb", "04.caves.stb",
    "05.catacombs.stb", "06.flooded caves.stb", "07.depths.stb", "08.necropolis.stb", "09.dank depths.stb",
    "10.womb.stb", "11.utero.stb", "12.scarred womb.stb", "27.downpour.stb", "28.dross.stb", "29.mines.stb",
    "30.ashpit.stb", "31.mausoleum.stb", "32.gehenna.stb", "13.blue womb.stb", "14.sheol.stb", "15.cathedral.stb",
    "16.dark room.stb", "17.chest.stb", "33.corpse.stb",
)


# --- shared ----------------------------------------------------------------------


class GameFiles:
    def __init__(self, names: tuple[str, ...] = NEWEST_FIRST) -> None:
        folder = packed_dir()
        if folder is None:
            raise SystemExit("game installation not found (set ISAAC_GAME_ROOT)")
        self.folder = folder
        self.stack = _packed_stack(folder, names) if FROZEN else ArchiveStack.from_packed_dir(folder, names)

    def read(self, path: str) -> bytes | None:
        path = PurePosixPath(path.replace("\\", "/")).as_posix()
        for archive in self.stack.archives:
            for candidate in (path, path.lower()):
                if candidate in archive:
                    try:
                        return archive.read(candidate)
                    except ArchiveError:
                        break
        return None

    def image(self, path: str) -> Image.Image | None:
        data = self.read(path)
        return None if data is None else Image.open(BytesIO(data)).convert("RGBA")


@lru_cache(maxsize=1)
def _packed_stack(folder, names):
    return ArchiveStack.from_packed_dir(folder, names)


def trim(image: Image.Image) -> Image.Image:
    box = image.getbbox()
    return image.crop(box) if box else image


def centred(image: Image.Image) -> Image.Image:
    """The same drawing in the middle of the same frame: the game puts a sprite where its pivot wants it, which is
    not the middle -- half the trinkets sit up to 8 px low in their 32x32 frame."""

    box = image.getbbox()
    if box is None:
        return image
    drawing = image.crop(box)
    out = Image.new("RGBA", image.size)
    out.alpha_composite(drawing, ((image.width - drawing.width) // 2, (image.height - drawing.height) // 2))
    return out


def load_sources() -> dict[str, str]:
    return json.loads(WIKI_SOURCES.read_text(encoding="utf-8")) if WIKI_SOURCES.is_file() else {}


def save_sources(sources: dict[str, str]) -> None:
    WIKI_SOURCES.write_text(json.dumps(sources, indent=2, ensure_ascii=False), encoding="utf-8")


def used_entities() -> Counter:
    counts: Counter = Counter()
    for name in ROOM_FILES:
        path = game_files_root() / "rooms" / name
        if path.is_file():
            for room in load_room_file(path):
                for point in room.spawns:
                    for option in point.options:
                        if option.entity_type < 1000:
                            counts[(option.entity_type, option.variant)] += 1
    return counts


def download(url: str, headers: dict[str, str] | None = None) -> bytes | None:
    request = urllib.request.Request(url, headers={"User-Agent": BROWSER_AGENT, **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.read()
    except (urllib.error.URLError, TimeoutError, OSError):
        return None


# --- doors / rocks / pits / keepers ------------------------------------------------


def build_doors(_args) -> int:
    game = GameFiles() if FROZEN else GameFiles(("repentance.a", "afterbirthp.a", "afterbirth.a"))
    listing = game.folder.parent.parent / "tools" / "ResourceExtractor" / "filelist.txt"
    if FROZEN:
        from IMbS.render.backdrops import _SPECIAL_DOORS, backdrop_table

        door_names = set(_SPECIAL_DOORS.values()) | {"door_01_normaldoor", "door_08_holeinwall"}
        for backdrop in backdrop_table().values():
            door_names.update(name for name in (backdrop.door, backdrop.hole_in_wall) if name)
        names = [f"resources/gfx/grid/{name}.{suffix}" for name in sorted(door_names) for suffix in ("png", "anm2")]
    else:
        names = [line.strip() for line in listing.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip().startswith("resources/gfx/grid/door_")]
    out = ASSETS / "doors"
    out.mkdir(parents=True, exist_ok=True)
    missing = []
    for name in names:
        data = game.read(name)
        if data is None:
            missing.append(PurePosixPath(name).name)
        else:
            (out / PurePosixPath(name).name).write_bytes(data)
    print(f"doors: {len(names) - len(missing)} written, not readable: {missing}")
    return 0


ROCK_SHEETS = ("basement", "cellar", "burningbasement", "caves", "catacombs", "drownedcaves", "depths", "necropolis", "dankdepths",
               "womb", "utero", "scarredwomb", "downpour", "dross", "mines", "ashpit", "mausoleum", "gehenna", "secretroom",
               "bluewomb", "sheol", "cathedral", "corpse", "corpse2", "corpse3", "corpseentrance")
# "big": merged rock pieces 0-7; "bombrock", "tinted", "superspecial": bomb, tinted and super tinted rocks, which the
# game draws from the room's own rock sheet like any rock.
ROCK_ANIMATIONS = ("normal", "alt", "tinted", "black", "big", "spiked", "pillar", "alt2", "bombrock", "superspecial",
                   "foolsgold")


def build_rocks(_args) -> int:
    game = GameFiles()
    anm2 = game.read("resources/gfx/grid/grid_rock.anm2")
    if anm2 is None:
        raise SystemExit("grid_rock.anm2 not readable")
    animations = parse_anm2(anm2)
    out = ASSETS / "grid_rocks"
    out.mkdir(parents=True, exist_ok=True)
    written, missing = 0, []
    for sheet_name in ROCK_SHEETS:
        sheet = game.image(f"resources/gfx/grid/rocks_{sheet_name}.png")
        if sheet is None:
            missing.append(sheet_name)
            continue
        for animation in ROCK_ANIMATIONS:
            first_layer = [f for f in animations.frames.get(animation, ()) if f.layer == animations.frames[animation][0].layer]
            for index, frame in enumerate(first_layer):
                piece = sheet.crop(frame.crop)
                if piece.getbbox() is not None:
                    piece.save(out / f"{sheet_name}_{animation}{index}.png")
                    written += 1
    print(f"rocks: {written} frames, sheets not readable: {missing}")
    return 0


def pit_sheet_names() -> list[str]:
    """Every pit sheet the backdrops ask for (``pit`` and ``waterpit`` in backdrops.xml)."""

    xml = (ASSETS / "backdrops" / "backdrops.xml").read_text(encoding="utf-8", errors="replace")
    names = re.findall(r'\bpit\s*=\s*"([^"]+)"', xml) + re.findall(r'\bwaterpit\s*=\s*"([^"]+)"', xml)
    return sorted({PurePosixPath(name).stem.lower() for name in names})


def build_pits(_args) -> int:
    game = GameFiles()
    anm2 = game.read("resources/gfx/grid/grid_pit.anm2")
    if anm2 is None:
        raise SystemExit("grid_pit.anm2 not readable")
    frames = parse_anm2(anm2).frames["pit"]
    out = ASSETS / "grid_pits"
    out.mkdir(parents=True, exist_ok=True)
    missing = []
    for sheet_name in pit_sheet_names():
        sheet = game.image(f"resources/gfx/grid/{sheet_name}.png")
        if sheet is None:
            missing.append(sheet_name)
            continue
        for index, frame in enumerate(frames):
            sheet.crop(frame.crop).save(out / f"{sheet_name}_{index}.png")
    print(f"pits: {len(frames)} frames per sheet, sheets not readable: {missing}")
    return 0


KEEPER_SHEETS = {
    "shopkeeper": "017.001_Shopkeeper.anm2",
    "hanging": "017.002_Secret Room Keeper.anm2",
    "special_shopkeeper": "017.004_Special Shopkeeper.anm2",
    "special_hanging": "017.005_Special Secret Room Keeper.anm2",
    "error_keeper": "017.003_ErrorKeeper.anm2",
}


def build_keepers(_args) -> int:
    """Skin N is animation N of each keeper file (the game uses InitSeed % 9 + 1)."""

    game = GameFiles()
    out = ASSETS / "keepers"
    out.mkdir(parents=True, exist_ok=True)
    sources, problems = {}, []
    for prefix, anm2_name in KEEPER_SHEETS.items():
        anm2 = game.read(f"resources/gfx/{anm2_name}")
        if anm2 is None:
            problems.append(f"{anm2_name} not found")
            continue
        root = ElementTree.fromstring(anm2)
        sheet_path = root.find("./Content/Spritesheets/Spritesheet").attrib["Path"]
        sheet = game.image(f"resources/gfx/{sheet_path}")
        if sheet is None:
            problems.append(f"{sheet_path} not found")
            continue
        animations = root.findall("./Animations/Animation")
        targets = [("error_keeper.png", animations[0])] if prefix == "error_keeper" else [(f"{prefix}_{n}.png", a) for n, a in enumerate(animations, 1)]
        for file_name, animation in targets:
            frame = animation.find("./LayerAnimations/LayerAnimation/Frame[@Width]")
            if frame is None:
                problems.append(f"{file_name}: no frame")
                continue
            x, y, w, h = (int(frame.attrib[k]) for k in ("XCrop", "YCrop", "Width", "Height"))
            trim(sheet.crop((x, y, x + w, y + h))).save(out / file_name)
            sources[file_name] = f"game:gfx/{sheet_path}#{animation.attrib['Name']}"
    (out / "_sources.json").write_text(json.dumps(sources, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"keepers: {len(sources)} written; problems: {problems}")
    return 0 if not problems else 1


# --- icons -------------------------------------------------------------------------

# Output file -> (grid anm2, animation or None for the default, sprite sheet).
GRID_ICONS = {
    "1000.png": ("grid_rock", "normal", "rocks_basement.png"), "1001.png": ("grid_rock", "bombrock", "rocks_basement.png"),
    "1002.png": ("grid_rock", "alt", "rocks_basement.png"), "1002_urn.png": ("grid_rock", "alt", "rocks_basement.png"),
    "1002_mushroom.png": ("grid_rock", "alt", "rocks_caves.png"), "1002_skull.png": ("grid_rock", "alt", "rocks_depths.png"),
    "1002_polyp.png": ("grid_rock", "alt", "rocks_womb.png"), "1002_bucket.png": ("grid_rock", "alt", "rocks_downpour.png"),
    "1003.png": ("grid_rock", "tinted", "rocks_basement.png"), "1004.png": ("grid_rock", "superspecial", "rocks_basement.png"),
    "1900.png": ("grid_rock", "black", "rocks_basement.png"), "4000.png": ("grid_locks", "Idle", "grid_locks.png"),
    "1930.png": ("grid_spikes", "Spikes01", "grid_spikes.png"), "1931.png": ("grid_spikes", "Spikes01", "grid_spikes.png"),
    "1497.png": ("grid_poop", "State1", "grid_poop_black.png"), "1498.png": ("grid_poop", "State1", "grid_poop_white_1.png"),
    "MovableTNT.png": ("grid_tnt_pushable", "Idle", "grid_tnt_pushable.png"), "1500.png": ("grid_poop", "State1", "grid_poop.png"),
    "1490.png": ("grid_poop", "State1", "grid_poop_red_1.png"), "1494.png": ("grid_poop", "State1", "grid_poop_rainbow.png"),
    "1495.png": ("grid_poop", "State1", "grid_poop_corn.png"), "1496.png": ("grid_poop", "State1", "grid_poop_gold.png"),
    # The two the generator learned on 2026-10-16: a Charming Poop (the 1-in-100 of a plain one, achievement 605)
    # and a Giant Poop, which has a sheet and an anm2 of its own.
    "1501.png": ("grid_poop", "State1", "grid_poop_charming.png"),
    "1499.png": ("grid_poop_giant", "State1", "grid_poop_giant.png"),
    "1940.png": ("grid_web", None, "grid_web.png"), "1300.png": ("grid_tnt", None, "grid_tnt.png"),
}


def build_grid_icons(_args) -> int:
    game = GameFiles()
    sources, failed = load_sources(), []
    for file_name, (anm2_name, animation, sheet_name) in GRID_ICONS.items():
        anm2, sheet = game.read(f"resources/gfx/grid/{anm2_name}.anm2"), game.image(f"resources/gfx/grid/{sheet_name}")
        if anm2 is None or sheet is None:
            failed.append(file_name)
            continue
        node_root = ElementTree.fromstring(anm2).find("./Animations")
        wanted = animation or node_root.attrib.get("DefaultAnimation")
        node = next((a for a in node_root.findall("Animation") if a.attrib["Name"] == wanted), None)
        if node is None and animation is None:
            node = node_root.find("Animation")
        frame = node.find("./LayerAnimations/LayerAnimation/Frame[@Width]") if node is not None else None
        if frame is None:
            failed.append(file_name)
            continue
        x, y, w, h = (int(frame.attrib[k]) for k in ("XCrop", "YCrop", "Width", "Height"))
        trim(sheet.crop((x, y, x + w, y + h))).save(ASSETS / "entity_icons" / file_name)
        sources.pop(file_name, None)
    save_sources(sources)
    print(f"grid icons: {len(GRID_ICONS) - len(failed)} written, failed: {failed}")
    return 0 if not failed else 1


# Icons kept by --replace: user-drawn ones and entities whose first game frame makes a poor icon.
KEEP_ICONS = {
    "5.100.png", "5.150.png", "101.0.png", "101.1.png", "16.0.png", "16.1.png", "16.2.png", "219.0.png", "261.0.png", "285.0.png",
    "273.0.png", "30.0.png", "30.1.png", "30.2.png", "35.0.png", "35.2.png", "41.0.png", "41.2.png", "41.3.png",
    "42.1.png", "5.53.png", "78.0.png", "78.1.png",
}
# Animations showing an entity at rest, best first (fireplaces need "Flickering" for their flame).
REST_ANIMATIONS = ("Flickering", "Idle", "WalkVert", "Walk", "WalkDown", "Float", "Fly", "Move")


def _anm2_by_entity() -> dict[tuple[int, int], str]:
    root = ElementTree.parse(game_files_root() / "entities2.xml").getroot()
    base = root.attrib.get("anm2root", "gfx/")
    paths: dict[tuple[int, int], str] = {}
    for node in root.iter("entity"):
        if node.attrib.get("anm2path"):
            paths.setdefault((int(node.attrib["id"]), int(node.attrib.get("variant", "0"))), f"resources/{base}{node.attrib['anm2path']}")
    for (entity_id, variant), path in list(paths.items()):  # room files store effects as type 999, entities2.xml as 1000
        if entity_id == 1000:
            paths.setdefault((999, variant), path)
    return paths


_SQUASH = 0.2  # how far a layer's two scales may differ before it counts as a squashed pose, not the entity's shape


def _layer_pieces(animation, layers, game: GameFiles, skip: tuple[str, ...] = ()) -> list | None:
    pieces = []
    for track in animation.findall("./LayerAnimations/LayerAnimation"):
        frame = track.find("Frame")
        if track.attrib.get("Visible", "true").lower() != "true" or frame is None or frame.attrib.get("Visible", "true").lower() != "true":
            continue
        v = {k: float(x) for k, x in frame.attrib.items() if k in ("XPosition", "YPosition", "XPivot", "YPivot", "XCrop", "YCrop", "Width", "Height", "XScale", "YScale")}
        if v.get("Width", 0) <= 0 or v.get("Height", 0) <= 0:
            continue
        turn = float(frame.attrib.get("Rotation", 0) or 0) % 360
        if turn not in (0, 180):
            continue  # a turned layer is a rope or a beam (the Hanger's rope, 270°): drawn unturned it crossed the room
        layer_name, sheet_path = layers.get(track.attrib.get("LayerId", "0"), ("", ""))
        if "shadow" in layer_name.lower() or PurePosixPath(sheet_path).name.lower() == "shadow.png":
            continue
        if layer_name.lower() in skip:
            continue
        sheet = game.image(sheet_path) if sheet_path else None
        if sheet is None:
            return None  # a visible layer without art would give a partial icon
        crop = sheet.crop((int(v["XCrop"]), int(v["YCrop"]), int(v["XCrop"] + v["Width"]), int(v["YCrop"] + v["Height"])))
        sx, sy = v.get("XScale", 100) / 100, v.get("YScale", 100) / 100
        # A negative scale mirrors the layer about its pivot, and a half turn mirrors it on both axes: that is how
        # one wing sheet serves both wings (The Fallen, Uriel, Gabriel, Rag Mega) and how the Portal's rings are
        # laid over each other. Drawn unmirrored a wing landed its own width to the side of the body.
        flip_x, flip_y, sx, sy = (sx < 0) != (turn == 180), (sy < 0) != (turn == 180), abs(sx), abs(sy)
        if not sx or not sy:
            continue
        if flip_x:
            crop = crop.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        if flip_y:
            crop = crop.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        if abs(sx - sy) > _SQUASH:
            # Squash and stretch: the layer is pressed on one axis and pulled on the other, which is a moment of an
            # animation and not the entity's shape (Fred's only full pose is "Appear", at 80% wide and 120% tall).
            sx = sy = 1.0
        if (sx, sy) != (1, 1):
            crop = crop.resize((max(1, round(crop.width * sx)), max(1, round(crop.height * sy))), Image.Resampling.NEAREST)
        pivot_x = v["Width"] - v.get("XPivot", 0) if flip_x else v.get("XPivot", 0)
        pivot_y = v["Height"] - v.get("YPivot", 0) if flip_y else v.get("YPivot", 0)
        pieces.append((crop, v.get("XPosition", 0) - pivot_x * sx, v.get("YPosition", 0) - pivot_y * sy))
    return pieces


# Layers to leave out of an icon, by (type, variant): the Lil Portal's four rings are four frames of one spinning
# ring, drawn one over the other in the first frame, which smeared its picture.
# The Crane Game and the Hell Game hold an "Item" layer whose sheet is Collectibles_001_TheSadOnion.png: the game
# swaps that sheet for the prize it rolled, so the icon would otherwise promise a Sad Onion on every crane.
ICON_SKIP_LAYERS = {(306, 1): ("ring1", "ring2", "ring3"), (6, 15): ("item",), (6, 16): ("item",)}


def _entity_frame(anm2: bytes, anm2_path: str, game: GameFiles, skip: tuple[str, ...] = (),
                  animation: str | None = None) -> Image.Image | None:
    """``animation``: draw that pose instead of the entity's resting one (the segment bodies)."""

    root = ElementTree.fromstring(anm2)
    folder = PurePosixPath(anm2_path).parent
    sheets = {n.attrib["Id"]: (folder / n.attrib["Path"].replace("\\", "/")).as_posix() for n in root.findall("./Content/Spritesheets/Spritesheet")}
    layers = {n.attrib["Id"]: (n.attrib.get("Name", ""), sheets.get(n.attrib["SpritesheetId"], "")) for n in root.findall("./Content/Layers/Layer")}
    animations = root.find("./Animations")
    if animations is None:
        return None
    by_name = {a.attrib.get("Name"): a for a in animations.findall("Animation")}
    if animation is not None:
        body = by_name.get(animation)
    else:
        body = next((by_name[n] for n in REST_ANIMATIONS if n in by_name), None) or by_name.get(animations.attrib.get("DefaultAnimation"))
        if body is None:
            body = animations.find("Animation")
    if body is None:
        return None
    pieces = _layer_pieces(body, layers, game, skip)
    if pieces is None:
        return None
    head = by_name.get("Head")
    if head is None:  # an element's truth value is its child count, so this cannot be written as an `or`
        head = next((a for n, a in by_name.items() if n and n.startswith("Head")), None)
    if animation is None and head is not None and head is not body:
        pieces += _layer_pieces(head, layers, game, skip) or []
    if not pieces:
        return None
    left, top = min(p[1] for p in pieces), min(p[2] for p in pieces)
    canvas = Image.new("RGBA", (int(max(p[1] + p[0].width for p in pieces) - left) + 1, int(max(p[2] + p[0].height for p in pieces) - top) + 1))
    for image, x, y in pieces:
        canvas.alpha_composite(image, (int(x - left), int(y - top)))
    return trim(canvas) if canvas.getbbox() else None


# Room-file ids with no entities2.xml entry: the "random rune" pickup (5.301) looks like a rune stone.
EXTRA_ENTITY_ANM2 = {(5, 301): "resources/gfx/005.303_rune1.anm2"}
# Entities no room file places, but the game does and the app shows: a Minecart on a rail (contents.spawns).
# Entities no room file places, so `used_entities` never sees them: the Minecart the game puts on a rail, and the
# babies Gemini / Steven / The Blighted Ovum spawn joined to themselves (contents.room_contents._gemini_partners).
EXTRA_ENTITY_ICONS = ((965, 0), (79, 10), (79, 11), (79, 12))

# Pills are one pickup (5.70) whose subtype is the colour, so entities2.xml has no entry per colour; their art is
# one anm2 each, named after the colour (``pills/<colour>.png``, colour 14 = the golden pill).
PILL_ANM2 = {
    1: "005.071_pill blue-blue.anm2", 2: "005.072_pill white-blue.anm2", 3: "005.073_pill orange-orange.anm2",
    4: "005.074_pill white-white.anm2", 5: "005.075_pill dots-red.anm2", 6: "005.076_pill pink-red.anm2",
    7: "005.077_pill blue-cadetblue.anm2", 8: "005.078_pill yellow-orange.anm2", 9: "005.079_pill dots-white.anm2",
    10: "005.080_pill white-azure.anm2", 11: "005.081_pill black-yellow.anm2", 12: "005.082_pill white-black.anm2",
    13: "005.083_pill white-yellow.anm2", 14: "005.084_pill gold-gold.anm2",
}


def build_pills(_args) -> int:
    game = GameFiles()
    out = ASSETS / "pills"
    out.mkdir(parents=True, exist_ok=True)
    written, missing = 0, []
    for colour, name in PILL_ANM2.items():
        path = f"resources/gfx/{name}"
        data = game.read(path)
        image = _entity_frame(data, path, game) if data else None
        if image is None:
            missing.append(colour)
            continue
        image.save(out / f"{colour}.png")
        written += 1
    print(f"pills: {written} colours written, not readable: {missing}")
    return 0


def build_entity_icons(args) -> int:
    game = GameFiles()
    paths, sources = {**_anm2_by_entity(), **EXTRA_ENTITY_ANM2}, load_sources()
    wanted = [key for key, _ in used_entities().most_common()]
    wanted += [key for key in EXTRA_ENTITY_ICONS if key not in wanted]
    if args.limit:
        wanted = wanted[: args.limit]
    written = kept = failed = 0
    for entity_type, variant in wanted:
        target = ASSETS / "entity_icons" / f"{entity_type}.{variant}.png"
        # A downloaded picture was chosen deliberately (see replace_icons), so --replace must not undo it either.
        if target.exists() and (not args.replace or target.name in KEEP_ICONS or target.name in sources):
            kept += 1
            continue
        anm2_path = paths.get((entity_type, variant)) or paths.get((entity_type, 0))
        try:
            data = game.read(anm2_path) if anm2_path else None
            image = _entity_frame(data, anm2_path, game, ICON_SKIP_LAYERS.get((entity_type, variant), ())) if data else None
        except Exception:  # one broken asset must not stop the batch
            image = None
        if image is None:
            failed += 1
            continue
        image.save(target)
        sources.pop(target.name, None)
        written += 1
    save_sources(sources)
    print(f"entity icons: {written} written, {kept} kept, {failed} without game art (of {len(wanted)})")
    return 0


# Bosses a room file places as a chain of cells: the game draws one head and bodies behind it (the room files hold
# 8-13 cells for a Larry Jr. and 3 for a Chub). The body animation of each, written as ``<type>.<variant>_body.png``
# beside the head's own icon; ``render.sprites.segment_icon`` picks it for every cell of the chain but the first.
BOSS_SEGMENTS = {
    (19, 0): "WalkBodyHori", (19, 1): "WalkBodyHori", (19, 2): "Body1Hori", (19, 3): "BodyRotate",
    (28, 0): "WalkBody01", (28, 1): "WalkBody01", (28, 2): "WalkBody01",
}


def build_segments(_args) -> int:
    """The body pictures of the segmented bosses (their heads are ordinary icons, built by ``entity-icons``)."""

    game = GameFiles()
    paths = _anm2_by_entity()
    written, missing = 0, []
    for (entity_type, variant), animation in BOSS_SEGMENTS.items():
        anm2_path = paths.get((entity_type, variant))
        data = game.read(anm2_path) if anm2_path else None
        image = _entity_frame(data, anm2_path, game, ICON_SKIP_LAYERS.get((entity_type, variant), ()), animation) if data else None
        if image is None:
            missing.append(f"{entity_type}.{variant}")
            continue
        image.save(ASSETS / "entity_icons" / f"{entity_type}.{variant}_body.png")
        written += 1
    print(f"segments: {written} bodies written, not built: {missing}")
    return 0 if not missing else 1


NAMES_FILE = V4 / "src" / "IMbS" / "contents" / "entity_names.json"


def build_entity_names(_args) -> int:
    """Rebuild the enemy names in ``contents/entity_names.json``, one per (type, variant).

    The old table held one name per type, so every variant of an enemy was called after the first entry of its id --
    a Flaming Hopper read "Hopper", a Drowned Charger read "My Shadow" (another entity that reuses id 23). That was
    harmless while nothing predicted variants; the spawn-time swaps (``room_contents._MORPHS``) place them now.
    The other tables (pickups, slots, grid, pressure plates, effects) are kept as they are.
    """

    strings: dict[str, str] = {}
    table = game_files_root() / "stringtable.sta"
    if table.is_file():
        for key in ElementTree.parse(table).getroot().iter("key"):
            texts = key.findall("string")
            if texts and texts[0].text:
                strings.setdefault(key.attrib["name"], texts[0].text.strip())

    def label(node) -> str | None:
        raw = node.attrib.get("name", "")
        if raw.startswith("#"):
            return strings.get(raw[1:])
        return raw or None

    variants: dict[str, str] = {}
    per_type: dict[str, str] = {}
    for node in ElementTree.parse(game_files_root() / "entities2.xml").getroot().iter("entity"):
        entity_type, variant = int(node.attrib["id"]), int(node.attrib.get("variant", "0"))
        name = label(node)
        if not name:
            continue
        variants.setdefault(f"{entity_type}.{variant}", name)
        if variant == 0:  # the plain one names the type, which is what an unknown variant falls back to
            per_type.setdefault(str(entity_type), name)

    data = json.loads(NAMES_FILE.read_text(encoding="utf-8"))
    kept = {key: value for key, value in data.items() if key not in ("entities", "entity_variants")}
    before = len(data.get("entities", {}))
    data = {"entities": per_type, "entity_variants": variants, **kept}
    NAMES_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    print(f"entity names: {len(per_type)} types (was {before}), {len(variants)} type/variant pairs")
    return 0


WIKI_IMAGES = "https://bindingofisaacrebirth.wiki.gg/images/"
FANDOM_CDN = "https://static.wikia.nocookie.net/bindingofisaac/images/"


def download_wiki_icons(args) -> int:
    """Icons still missing: try wiki.gg file names built from the entity's names."""

    strings = {}
    game_dir = packed_dir()
    if game_dir is not None and (game_dir / "afterbirthp.a").is_file():
        data = Archive(game_dir / "afterbirthp.a").read("resources/stringtable.sta")
        for key in ElementTree.fromstring(data).iter("key") if data else ():
            texts = key.findall("string")
            if texts and texts[0].text:
                strings.setdefault(key.attrib["name"], texts[0].text.strip())
    names: dict[tuple[int, int], list[str]] = {}
    for node in ElementTree.parse(game_files_root() / "entities2.xml").getroot().iter("entity"):
        key = (int(node.attrib["id"]), int(node.attrib.get("variant", "0")))
        if key in names:
            continue
        raw, found = node.attrib.get("name", ""), []
        if raw.startswith("#") and raw[1:] in strings:
            found.append(strings[raw[1:]])
        elif raw and not raw.startswith("#"):
            found.append(raw)
        stem = re.sub(r"^\d+\.\d+_", "", Path(node.attrib.get("anm2path", "")).stem)
        if stem:
            found += [stem, re.sub(r"(?<=[a-z])(?=[A-Z])", " ", stem)]
        names[key] = found

    sources, not_found, fetched, checked = load_sources(), [], 0, 0
    for entity_type, variant in (key for key, _ in used_entities().most_common()):
        target = ASSETS / "entity_icons" / f"{entity_type}.{variant}.png"
        if target.exists() or (ASSETS / "entity_icons" / f"{entity_type}.png").exists():
            continue
        if args.limit and checked >= args.limit:
            break
        checked += 1
        tried = []
        for name in names.get((entity_type, variant), []):
            clean = re.sub(r"\s+", " ", name.replace("_", " ")).strip()
            for form in (clean, clean.title(), clean[:1].upper() + clean[1:]):
                file_name = form.replace(" ", "_") + ".png"
                if form and file_name not in tried:
                    tried.append(file_name)
        for file_name in tried:
            data = download(WIKI_IMAGES + urllib.parse.quote(file_name))
            time.sleep(0.3)
            if data and data.startswith(b"\x89PNG\r\n\x1a\n"):
                target.write_bytes(data)
                sources[target.name] = WIKI_IMAGES + file_name
                fetched += 1
                break
        else:
            not_found.append(f"{entity_type}.{variant}")
    save_sources(sources)
    print(f"wiki icons: {fetched} of {checked} downloaded; not found: {' '.join(not_found)}")
    return 0


def replace_icons(_args) -> int:
    """Overwrite named icons with wiki.gg pictures listed in ``wiki_icon_replacements.tsv``.

    The other two downloaders only fill icons that are missing, which is no use when an icon exists but is wrong (the
    user's 2026-09-26 list: squashed art, the wrong pose). The file names are in the table because the wiki spells boss
    variants out separately and several bosses have phase-specific pictures, so they cannot be derived from the entity
    name. Each one is recorded in ``_wiki_sources.json``, which ``entity-icons --replace`` leaves alone.
    """

    table = Path(__file__).with_name("wiki_icon_replacements.tsv")
    sources, written, failed = load_sources(), [], []
    for line in table.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#") or line.startswith("id\t"):
            continue
        entity_id, wiki_file = (line.split("\t") + ["", ""])[:2]
        target = ASSETS / "entity_icons" / f"{entity_id}.png"
        url = WIKI_IMAGES + urllib.parse.quote(wiki_file.replace(" ", "_"))
        data = download(url)
        try:
            image = Image.open(BytesIO(data)).convert("RGBA") if data else None
        except OSError:
            image = None
        if image is None:
            failed.append(f"{entity_id} ({wiki_file})")
            continue
        trim(image).save(target)
        sources[target.name] = url
        written.append(entity_id)
        time.sleep(0.3)
    save_sources(sources)
    print(f"replaced {len(written)} icons: {' '.join(written)}")
    if failed:
        print(f"failed: {', '.join(failed)}")
    return 0 if not failed else 1


def download_fandom_icons(_args) -> int:
    table = Path(__file__).with_name("fandom_icon_map.tsv")
    sources, fetched, failed = load_sources(), 0, []
    for line in table.read_text(encoding="utf-8").splitlines()[1:]:
        if not line.strip():
            continue
        entity_id, path, note = (line.split("\t") + [""])[:3]
        target = ASSETS / "entity_icons" / f"{entity_id}.png"
        if target.exists():
            continue
        url = f"{FANDOM_CDN}{path}/revision/latest?path-prefix=ru"
        data = download(url, {"Referer": "https://bindingofisaac.fandom.com/"})
        try:
            image = Image.open(BytesIO(data)).convert("RGBA") if data else None
        except OSError:
            image = None
        if image is None:
            failed.append(f"{entity_id} {note}")
            continue
        trim(image).save(target)
        sources[target.name] = url
        fetched += 1
        time.sleep(0.3)
    save_sources(sources)
    print(f"fandom icons: {fetched} downloaded; failed: {failed}")
    return 0 if not failed else 1


def _anm2_frame(game: GameFiles, anm2_path: str, animation_name: str, frame_index: int = 0,
                sheet_override: str | None = None) -> tuple[Image.Image, tuple[int, int]] | None:
    """One frame of an anm2 animation, all visible layers composed; returns the picture and the origin inside it."""

    data = game.read(anm2_path)
    if data is None:
        return None
    root = ElementTree.fromstring(data)
    folder = PurePosixPath(anm2_path).parent
    sheets = {n.attrib["Id"]: (folder / n.attrib["Path"].replace("\\", "/")).as_posix() for n in root.findall("./Content/Spritesheets/Spritesheet")}
    if sheet_override:
        sheets = {key: (folder / sheet_override).as_posix() for key in sheets}
    layers = {n.attrib["Id"]: sheets.get(n.attrib["SpritesheetId"], "") for n in root.findall("./Content/Layers/Layer")}
    animation = next((a for a in root.findall("./Animations/Animation") if a.attrib.get("Name") == animation_name), None)
    if animation is None:
        return None
    pieces = []
    for track in animation.findall("./LayerAnimations/LayerAnimation"):
        if track.attrib.get("Visible", "true").lower() != "true":
            continue
        elapsed, frame = 0, None
        for candidate in track.findall("Frame"):
            delay = int(candidate.attrib.get("Delay", "1"))
            if elapsed <= frame_index < elapsed + delay:
                frame = candidate
                break
            elapsed += delay
        if frame is None or frame.attrib.get("Visible", "true").lower() != "true":
            continue
        v = {k: float(x) for k, x in frame.attrib.items() if k in ("XPosition", "YPosition", "XPivot", "YPivot", "XCrop", "YCrop", "Width", "Height")}
        if v.get("Width", 0) <= 0 or v.get("Height", 0) <= 0:
            continue
        sheet = game.image(layers.get(track.attrib.get("LayerId", "0"), ""))
        if sheet is None:
            return None
        crop = sheet.crop((int(v["XCrop"]), int(v["YCrop"]), int(v["XCrop"] + v["Width"]), int(v["YCrop"] + v["Height"])))
        pieces.append((crop, int(v.get("XPosition", 0) - v.get("XPivot", 0)), int(v.get("YPosition", 0) - v.get("YPivot", 0))))
    if not pieces:
        return None
    left, top = min(p[1] for p in pieces), min(p[2] for p in pieces)
    right, bottom = max(p[1] + p[0].width for p in pieces), max(p[2] + p[0].height for p in pieces)
    half_w, half_h = max(-left, right), max(-top, bottom)  # centre the origin so the picture can be drawn on a cell centre
    canvas = Image.new("RGBA", (2 * half_w, 2 * half_h))
    for image, x, y in pieces:
        canvas.alpha_composite(image, (x + half_w, y + half_h))
    return canvas, (half_w, half_h)


# Grid objects the room view drew as circles: (file name, anm2, animation, frame, sheet override).
GRID_EXTRA = [
    # A plate's picture is its VARIANT, and the game picks it by swapping the sheet of grid_pressureplate.anm2
    # (exe 0x585FCB: switch over variants 0..13, byte table VA 0x986418 into the jumps at VA 0x986400). The plain
    # room-clear plate (0) is the SILVER one; the Reward Plate (1) keeps the anm2's own sheet, whose skull / red /
    # pentagram frames are that plate's own looks (chosen at 0x5837B0). Everything else is a Repentance button:
    # 3 is the Mines/Ashpit button that opens the mineshaft (yellow),
    # 9 the kill switch (red), 10..13 the event buttons (black). Variants 2 and 4..8 keep the anm2's own sheet
    # (Greed mode's timer is a SECOND sprite on the same plate, exe 0x586108, and not part of its picture).
    ("plate_0", "grid_pressureplate", "Off", 0, "grid_pressureplate_silver.png"),
    ("plate_1", "grid_pressureplate", "Off", 0, None),
    ("plate_skull", "grid_pressureplate", "OffSkull", 0, None), ("plate_red", "grid_pressureplate", "OffRed", 0, None),
    ("plate_pentagram", "grid_pressureplate", "OffPentagram", 0, None),
    ("plate_rail", "grid_pressureplate", "Off", 0, "grid_button_rail.png"),
    ("plate_kill", "grid_pressureplate", "Off", 0, "grid_button_kill.png"),
    ("plate_output", "grid_pressureplate", "Off", 0, "grid_button_output.png"),
    ("trapdoor", "door_11_trapdoor", "Opened", 0, None),
    # Corpse II's boss room: the way to Mother is a hole several cells wide, not the ordinary trapdoor sprite.
    ("trapdoor_corpse_big", "trapdoor_corpse_big", "Opened", 0, None),
    # A Secret Exit room's trapdoor goes down the alt path and has the art of the chapter it leads to.
    ("trapdoor_downpour", "trapdoor_downpour", "Opened", 0, None),
    ("trapdoor_mines", "trapdoor_mines", "Opened", 0, None),
    ("trapdoor_mausoleum", "trapdoor_mausoleum", "Opened", 0, None),
] + [(f"rail_{frame}", "grid_rail", "rail", frame, None) for frame in range(64)] \
  + [(f"rail_ashpit_{frame}", "grid_rail", "rail", frame, "grid_rails_ashpit.png") for frame in range(64)] \
  + [(f"rail_mineshaft_{frame}", "grid_rail", "rail", frame, "grid_rails_mineshaft.png") for frame in range(64)] \
  + [(f"pitrail_{frame}", "grid_rail", "pitrail", frame, None) for frame in range(11)] \
  + [(f"teleporter_{n}", "grid_teleporter" if n == 1 else f"grid_teleporter{n}", "IdleOff", 0, None) for n in range(1, 8)] \
  + [(f"teleporter_gehenna_{n}", "grid_teleporter_gehenna" if n == 1 else f"grid_teleporter{n}_gehenna", "IdleOff", 0, None)
     for n in range(1, 8)]


def build_grid_extra(_args) -> int:
    game = GameFiles()
    out = ASSETS / "grid_extra"
    out.mkdir(parents=True, exist_ok=True)
    written, missing = 0, []
    for name, anm2, animation, frame, sheet in GRID_EXTRA:
        path = f"resources/gfx/grid/{anm2}.anm2"
        result = _anm2_frame(game, path, animation, frame, sheet)
        if result is None or result[0].getbbox() is None:
            missing.append(name)
            continue
        result[0].save(out / f"{name}.png")
        written += 1
    # The statues are effects 1000.9 (Angel) and 1000.6 "Devil", which is Satan's sprite in its small idle pose.
    for name, anm2, animation in (("statue_angel", "1000.009_angelstatue", "Idle"), ("statue_devil", "084.000_satan", "SmallIdle")):
        statue = _anm2_frame(game, f"resources/gfx/{anm2}.anm2", animation)
        if statue is None or statue[0].getbbox() is None:
            missing.append(name)
            continue
        statue[0].save(out / f"{name}.png")
        written += 1
    # Mom's foot in her boss room: the Stomp animation with the foot on the floor, from the knee down (the whole leg
    # would cover half the room); the picture's bottom centre is the foot's shadow.
    stomp = _anm2_frame(game, "resources/gfx/045.010_mom stomp.anm2", "Stomp", MOM_FOOT_FRAME)
    if stomp is None or stomp[0].getbbox() is None:
        missing.append("mom_foot")
    else:
        picture, (_origin_x, origin_y) = stomp
        foot = trim(picture.crop((0, origin_y - MOM_FOOT_HEIGHT, picture.width, origin_y + MOM_FOOT_BELOW)))
        alpha = foot.getchannel("A")
        for y in range(min(MOM_FOOT_FADE, foot.height)):  # the cut leg fades out instead of ending in a hard line
            for x in range(foot.width):
                alpha.putpixel((x, y), alpha.getpixel((x, y)) * y // MOM_FOOT_FADE)
        foot.putalpha(alpha)
        foot.save(out / "mom_foot.png")
        written += 1
    # Isaac's carpet (effect 1000.74), laid in the middle of every bedroom; the Barren Room's is the worn sheet.
    for name, sheet in (("carpet", None), ("carpet_barren", "effects/isaaccarpet_barren.png")):
        carpet = _anm2_frame(game, "resources/gfx/1000.074_isaacs carpet.anm2", "Idle", 0, sheet)
        if carpet is None or carpet[0].getbbox() is None:
            missing.append(name)
            continue
        carpet[0].save(out / f"{name}.png")
        written += 1
    print(f"grid extra: {written} written, not built: {missing}")
    return 0


MOM_FOOT_FRAME, MOM_FOOT_HEIGHT, MOM_FOOT_BELOW, MOM_FOOT_FADE = 32, 88, 25, 24


DICE_FLOOR_ANM2 = "resources/gfx/1000.076_dice floor.anm2"
DICE_FLOOR_SIZE = 160  # the slab; its centre is the effect's position


def build_dice_floor(_args) -> int:
    """The Dice Room slab, one picture per face: dice_floor/1.png .. 6.png, centred on the effect position."""

    game = GameFiles()
    data = game.read(DICE_FLOOR_ANM2)
    if data is None:
        raise SystemExit("dice floor anm2 not readable")
    root = ElementTree.fromstring(data)
    folder = PurePosixPath(DICE_FLOOR_ANM2).parent
    sheets = {n.attrib["Id"]: (folder / n.attrib["Path"].replace("\\", "/")).as_posix() for n in root.findall("./Content/Spritesheets/Spritesheet")}
    layers = {n.attrib["Id"]: (n.attrib.get("Name", ""), sheets.get(n.attrib["SpritesheetId"], "")) for n in root.findall("./Content/Layers/Layer")}
    out = ASSETS / "dice_floor"
    out.mkdir(parents=True, exist_ok=True)
    written = 0
    for animation in root.findall("./Animations/Animation"):
        pieces = _layer_pieces(animation, layers, game)
        if not pieces:
            continue
        canvas = Image.new("RGBA", (DICE_FLOOR_SIZE, DICE_FLOOR_SIZE))
        for image, x, y in pieces:
            canvas.alpha_composite(image, (int(x + DICE_FLOOR_SIZE // 2), int(y + DICE_FLOOR_SIZE // 2)))
        canvas.save(out / f"{animation.attrib['Name']}.png")
        written += 1
    print(f"dice floor: {written} faces")
    return 0


ITEM_ALTAR = "resources/gfx/items/levelitem_001_itemaltar.png"


def build_items(_args) -> int:
    """Collectible pictures for predicted pedestals: items/<id>.png (32x32 from items.xml gfx) and items/_altar.png
    (the stone pedestal, top-left 32x32 of the altar sheet)."""

    game = GameFiles()
    text = (game.read("resources/items.xml") or b"").decode("utf-8", "replace")
    out = ASSETS / "items"
    out.mkdir(parents=True, exist_ok=True)
    altar = game.image(ITEM_ALTAR)
    if altar is None:
        raise SystemExit("item altar not readable")
    altar.crop((0, 0, 32, 32)).save(out / "_altar.png")
    written, missing = 0, []
    for _tag, attrs in re.findall(r"<(passive|active|familiar)\s([^>]*?)/?>", text):
        found = dict(re.findall(r'(\w+)="([^"]*)"', attrs))
        if "id" not in found or "gfx" not in found:
            continue
        image = game.image(f"resources/gfx/items/collectibles/{found['gfx']}")
        if image is None:
            missing.append(found["id"])
            continue
        image.crop((0, 0, min(32, image.width), min(32, image.height))).save(out / f"{found['id']}.png")
        written += 1
    print(f"items: {written} written, not readable: {missing}")
    return 0


# The HUD's card faces: ``ui/ui_cardfronts.anm2`` holds one animation per card, named after it (``00_TheFool``,
# 16x24 out of ui_CardFronts.png). The number in the name is the game's own HUD numbering, not the card id, so the
# cards are matched by NAME; these five spell theirs differently in pocketitems.xml.
CARD_FRONTS_ANM2 = "resources/gfx/ui/ui_cardfronts.anm2"
CARD_FRONT_ALIASES = {"justice": "thejustice", "joker": "thejoker", "acardagainsthumanity": "cardagainsthumanity",
                      "getoutofjailfreecard": "getoutofjail", "qcard": "mysterycard"}
REVERSED_CARDS, REVERSE_OFFSET = range(56, 78), 55  # a reversed tarot is its twin's face, turned upside down


def _named_frame(anm2: bytes, anm2_path: str, game: GameFiles, name: str) -> Image.Image | None:
    """The first frame of one named animation, drawn like ``_entity_frame`` draws an entity's resting one."""

    root = ElementTree.fromstring(anm2)
    folder = PurePosixPath(anm2_path).parent
    sheets = {n.attrib["Id"]: (folder / n.attrib["Path"].replace("\\", "/")).as_posix()
              for n in root.findall("./Content/Spritesheets/Spritesheet")}
    layers = {n.attrib["Id"]: (n.attrib.get("Name", ""), sheets.get(n.attrib["SpritesheetId"], ""))
              for n in root.findall("./Content/Layers/Layer")}
    animation = next((a for a in root.findall("./Animations/Animation") if a.attrib.get("Name") == name), None)
    if animation is None:
        return None
    pieces = _layer_pieces(animation, layers, game)
    if not pieces:
        return None
    left, top = min(p[1] for p in pieces), min(p[2] for p in pieces)
    canvas = Image.new("RGBA", (int(max(p[1] + p[0].width for p in pieces) - left) + 1,
                                int(max(p[2] + p[0].height for p in pieces) - top) + 1))
    for image, x, y in pieces:
        canvas.alpha_composite(image, (int(x - left), int(y - top)))
    return trim(canvas) if canvas.getbbox() else None


def build_cards(_args) -> int:
    """Card faces for the room picture: cards/<id>.png out of the HUD sheet.

    Runes and soul stones are left out on purpose -- their faces live on the pickups-and-pills sheet, where the
    crop is chosen in game rather than in the anm2, and the generic rune picture already says what they are.
    """

    game = GameFiles()
    anm2 = game.read(CARD_FRONTS_ANM2)
    text = (game.read("resources/pocketitems.xml") or b"").decode("utf-8", "replace")
    if not anm2 or not text:
        print("cards: the game files hold no card fronts")
        return 1
    root = ElementTree.fromstring(anm2)
    plain = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
    by_name = {plain(a.attrib["Name"].split("_", 1)[-1]): a.attrib["Name"]
               for a in root.findall("./Animations/Animation") if a.attrib.get("Name") != "Outline"}
    out = ASSETS / "cards"
    out.mkdir(parents=True, exist_ok=True)
    faces, written = {}, 0
    for attrs in re.findall(r"<(?:card|rune)\s([^>]*?)/?>", text):
        found = dict(re.findall(r'(\w+)="([^"]*)"', attrs))
        if "id" not in found or "name" not in found:
            continue
        key = plain(found["name"].lstrip("#").replace("_NAME", ""))
        animation = by_name.get(CARD_FRONT_ALIASES.get(key, key))
        image = _named_frame(anm2, CARD_FRONTS_ANM2, game, animation) if animation else None
        if image is None:
            continue
        faces[int(found["id"])] = image
        image.save(out / f"{found['id']}.png")
        written += 1
    for card_id in REVERSED_CARDS:
        face = faces.get(card_id - REVERSE_OFFSET)
        if face is not None:
            face.rotate(180).save(out / f"{card_id}.png")
            faces[card_id] = face  # so the pickup picture below does not overwrite the reversed face
            written += 1
    # The rest -- runes, soul stones, Cracked Key -- have no face on the HUD sheet: the game picks their frame as
    # it draws. They do have a picture of their own as a PICKUP, and pocketitems.xml says which one: "pickup" is
    # the art group, the same number entities2.xml gives that 5.300 entity as its subtype.
    groups = {}
    for attrs in re.findall(r"<entity\s([^>]*?)/?>", (game.read("resources/entities2.xml") or b"").decode("utf-8", "replace")):
        found = dict(re.findall(r'(\w+)="([^"]*)"', attrs))
        if found.get("id") == "5" and found.get("variant") == "300" and found.get("anm2path"):
            groups[found.get("subtype", "0")] = "resources/gfx/" + found["anm2path"]
    pickups = 0
    for attrs in re.findall(r"<(?:card|rune)\s([^>]*?)/?>", text):
        found = dict(re.findall(r'(\w+)="([^"]*)"', attrs))
        card_id = int(found.get("id", -1))
        path = groups.get(found.get("pickup"))
        if card_id <= 0 or card_id in faces or not path:
            continue
        anm2_data = game.read(path)
        image = _entity_frame(anm2_data, path, game) if anm2_data else None
        if image is None:
            continue
        image.save(out / f"{card_id}.png")
        pickups += 1
    print(f"cards: {written} faces from the HUD sheet, {pickups} pickup pictures for the rest")
    return 0


def build_trinkets(_args) -> int:
    """Trinket pictures for the setup card: trinkets/<id>.png from items.xml (gfx/items/trinkets)."""

    game = GameFiles()
    text = (game.read("resources/items.xml") or b"").decode("utf-8", "replace")
    out = ASSETS / "trinkets"
    out.mkdir(parents=True, exist_ok=True)
    written, missing = 0, []
    for attrs in re.findall(r"<trinket\s([^>]*?)/?>", text):
        found = dict(re.findall(r'(\w+)="([^"]*)"', attrs))
        if "id" not in found or "gfx" not in found:
            continue
        image = game.image(f"resources/gfx/items/trinkets/{found['gfx']}")
        if image is None:
            missing.append(found["id"])
            continue
        # The first 32x32 frame, as build_items does: Monkey Paw (20) ships as a 128x32 sheet of four frames, and
        # trimming the whole sheet put four paws in the setup card. Every other trinket's source is exactly 32x32,
        # so the crop changes nothing for them.
        # The frame is kept whole, not trimmed: trimmed to its drawing a trinket came out at 17..30 px against the
        # items' 32, so beside them in the setup card the small ones were blown up half again as large. Inside that
        # frame the drawing is centred, because the game hangs it off a pivot near the bottom.
        frame = image.convert("RGBA").crop((0, 0, min(32, image.width), min(32, image.height)))
        centred(frame).save(out / f"{found['id']}.png")
        written += 1
    print(f"trinkets: {written} written, not readable: {missing}")
    return 0


# The HUD heart sheet, 7x4 frames of 16px: the setup card's health buttons are drawn out of these instead of the words
# "Full" / "Not full" / "<=1/2", so they read as the hearts the game shows.
HEART_SHEET, HEART_CELL = "resources/gfx/ui/ui_hearts.png", 16
HEART_FRAMES = {"full": (0, 0), "half": (0, 1), "empty": (0, 2), "soul": (1, 0)}


def build_hearts(_args) -> int:
    """hearts/<name>.png: the HUD's own full, half, empty and soul heart."""

    sheet = GameFiles().image(HEART_SHEET)
    if sheet is None:
        print(f"hearts: {HEART_SHEET} not readable")
        return 1
    out = ASSETS / "hearts"
    out.mkdir(parents=True, exist_ok=True)
    for name, (row, column) in HEART_FRAMES.items():
        box = (column * HEART_CELL, row * HEART_CELL, (column + 1) * HEART_CELL, (row + 1) * HEART_CELL)
        sheet.crop(box).save(out / f"{name}.png")
    print(f"hearts: {len(HEART_FRAMES)} written")
    return 0


# Character faces from the co-op menu: frame 1 + n is PlayerType n up to Jacob (19), frame n is PlayerType n from
# Tainted Isaac (21) on; Esau (20) has none.
COOP_MENU = "resources/gfx/ui/coop menu"


def build_character_faces(_args) -> int:
    game = GameFiles()
    root = ElementTree.fromstring(game.read(f"{COOP_MENU}.anm2"))
    sheet = game.image(f"{COOP_MENU}.png")
    frames = root.find("./Animations/Animation/LayerAnimations/LayerAnimation").findall("Frame")
    out = ASSETS / "characters" / "faces"
    out.mkdir(parents=True, exist_ok=True)
    written = 0
    for index, frame in enumerate(frames):
        player_type = index - 1 if index <= 20 else index
        if index == 0:
            continue
        x, y, w, h = (int(frame.attrib[key]) for key in ("XCrop", "YCrop", "Width", "Height"))
        sheet.crop((x, y, x + w, y + h)).save(out / f"{player_type}.png")
        written += 1
    print(f"character faces: {written} written")
    return 0


# --- the pilot mod's resource overrides -------------------------------------------
# The game stops dead on some animations and nothing in Lua skips one (checked in the exe and in REPENTOGON's
# changelog, 2026-10-09). A mod's `resources/` folder overrides the game's files one by one, so the way to make
# them instant is to take the game's own .anm2 and cut `FrameNum` down. An autopilot batch of hundreds of floors
# pays for every one of these, and the alternative -- pressing a key from outside -- steals the keyboard focus.
#
# These are the game's own files with one number changed, i.e. game content, so they are not in the repository
# (.gitignore); this command rebuilds them on a machine that has the game.
MOD_RESOURCES = (
    # the splash with the boss's name, 100 frames at 30 fps before every boss fight
    "gfx/ui/boss/versusscreen.anm2",
    "gfx/ui/boss/versusscreen_mother.anm2",
    "gfx/ui/boss/versusscreen_dogma.anm2",
    # the screen between two floors: nightmare_bg's Intro is 60 frames and the scene the game picks on top of it
    # is 138, so about 6.5 s of a floor change at 30 fps -- measured as 8-12 s of a game that does not update
    *(f"gfx/ui/stage/nightmare{number}.anm2" for number in range(1, 18)),
    "gfx/ui/stage/nightmare_bg.anm2",
    "gfx/ui/stage/nightmare_dc.anm2",
    "gfx/ui/stage/nightmare_dogma.anm2",
)
MOD_RESOURCE_FRAMES = 2  # what every animation's FrameNum becomes


def build_mod_resources(_args) -> int:
    game = GameFiles()
    out = Path(__file__).resolve().parent / "game_mod" / "MapExactPilot" / "resources"
    written, missing = [], []
    for name in MOD_RESOURCES:
        data = game.read("resources/" + name)
        if data is None:
            missing.append(name)
            continue
        text = data.decode("utf-8", "replace")
        text, count = re.subn(r'(<Animation Name="[^"]*" FrameNum=")\d+(")',
                              rf"\g<1>{MOD_RESOURCE_FRAMES}\g<2>", text)
        target = out / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="")
        written.append(f"{name} ({count} animations)")
    for line in written:
        print(f"  {line}")
    print(f"mod resources: {len(written)} written to {out}" + (f", not in the game: {missing}" if missing else ""))
    return 0


# --- all -------------------------------------------------------------------------


# What a fresh clone needs, in the order it needs it: the names first (the icon steps look entities up by name), then
# the sprites, then the icons -- game art for every entity that has it, and the two downloaders for the rest.
# ``replace-icons`` goes last of all, because it overwrites icons the steps before it wrote.
GAME_COMMANDS = ("entity-names", "doors", "rocks", "pits", "pills", "keepers", "dice-floor", "grid-extra", "items",
                 "trinkets", "cards", "character-faces", "hearts", "grid-icons", "entity-icons", "segments",
                 "mod-resources")
DOWNLOAD_COMMANDS = ("wiki-icons", "fandom-icons", "replace-icons")

HANDLERS = {
    "entity-names": build_entity_names, "doors": build_doors, "rocks": build_rocks, "pits": build_pits,
    "pills": build_pills, "keepers": build_keepers, "dice-floor": build_dice_floor, "grid-extra": build_grid_extra,
    "items": build_items, "trinkets": build_trinkets, "cards": build_cards,
    "character-faces": build_character_faces,
    "hearts": build_hearts, "grid-icons": build_grid_icons, "entity-icons": build_entity_icons,
    "segments": build_segments,
    "mod-resources": build_mod_resources, "wiki-icons": download_wiki_icons,
    "fandom-icons": download_fandom_icons, "replace-icons": replace_icons,
}

def packaged_assets_ready() -> bool:
    return (ASSETS / ".game-art-v1").is_file()


def install_bundled_wiki_icons() -> None:
    bundle = Path(__file__).with_name("wiki-icons")
    manifest = bundle / "_wiki_sources.json"
    if not manifest.is_file():
        return
    sources = json.loads(manifest.read_text(encoding="utf-8"))
    WIKI_SOURCES.parent.mkdir(parents=True, exist_ok=True)
    for name in sources:
        source = bundle / name
        target = WIKI_SOURCES.parent / name
        data = source.read_bytes()
        if not target.is_file() or target.read_bytes() != data:
            target.write_bytes(data)
    old_sources = load_sources()
    merged = {**old_sources, **sources}
    if merged != old_sources:
        save_sources(merged)


def prepare_packaged_assets() -> None:
    if packaged_assets_ready():
        return
    game = GameFiles()
    xml = game.read("resources/backdrops.xml")
    if not xml:
        raise RuntimeError("backdrops.xml is missing from the installed game")
    out = ASSETS / "backdrops"
    out.mkdir(parents=True, exist_ok=True)
    (out / "backdrops.xml").write_bytes(xml)
    for node in ElementTree.fromstring(xml).iter("backdrop"):
        for key in ("gfx", "lfloorgfx", "nfloorgfx"):
            filename = node.attrib.get(key, "").lower()
            if not filename.endswith(".png") or PurePosixPath(filename).name != filename:
                continue
            data = game.read(f"resources/gfx/backdrop/{filename}")
            if data:
                (out / filename).write_bytes(data)
    (ASSETS / "entity_icons").mkdir(exist_ok=True)
    try:
        for name in GAME_COMMANDS:
            if name not in ("entity-names", "mod-resources"):
                HANDLERS[name](argparse.Namespace(replace=False, limit=0))
        install_bundled_wiki_icons()
        (ASSETS / ".game-art-v1").touch()
    finally:
        _packed_stack.cache_clear()


def build_all(args) -> int:
    """Every step in turn. One step that cannot build its sprites must not cost the clone the other sixteen, so a
    failure is only printed and counted; a missing game installation (``SystemExit``) still stops the batch, because
    nothing after it would work either."""

    names = list(GAME_COMMANDS) + (list(DOWNLOAD_COMMANDS) if args.with_downloads else [])
    failed = []
    for number, name in enumerate(names, 1):
        print(f"[{number}/{len(names)}] {name}")
        try:
            if HANDLERS[name](argparse.Namespace(replace=False, limit=0)) != 0:
                failed.append(name)
        except SystemExit:
            raise
        except Exception as error:  # noqa: BLE001
            print(f"  {type(error).__name__}: {error}")
            failed.append(name)
    skipped = "" if args.with_downloads else f"; not run (needs the internet): {', '.join(DOWNLOAD_COMMANDS)}"
    print("")
    print(f"all: {len(names) - len(failed)} of {len(names)} done" +
          (f"; failed: {', '.join(failed)}" if failed else "") + skipped)
    return 0 if not failed else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, handler in HANDLERS.items():
        if name not in ("entity-icons", "wiki-icons"):
            commands.add_parser(name).set_defaults(run=handler)
    icons = commands.add_parser("entity-icons")
    icons.add_argument("--replace", action="store_true", help="overwrite existing icons with game art (except KEEP_ICONS)")
    icons.add_argument("--limit", type=int, default=0)
    icons.set_defaults(run=build_entity_icons)
    wiki = commands.add_parser("wiki-icons")
    wiki.add_argument("--limit", type=int, default=0)
    wiki.set_defaults(run=download_wiki_icons)
    every = commands.add_parser("all")
    every.add_argument("--with-downloads", action="store_true",
                       help="also fetch the icons the game has no art for (wiki.gg and fandom)")
    every.set_defaults(run=build_all)
    args = parser.parse_args()
    return args.run(args)


if __name__ == "__main__":
    raise SystemExit(main())
