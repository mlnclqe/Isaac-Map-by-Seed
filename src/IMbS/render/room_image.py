"""One room: backdrop, doors and its contents as sprites or coloured markers."""

from __future__ import annotations

import random
import re
from typing import Sequence

from PIL import Image, ImageChops, ImageDraw, ImageFont

from ..contents.names import entity_label
from ..contents.room_contents import FIREPLACE, MOVABLE_TNT, RED_FIREPLACE, TNT
from ..contents.spawns import room_seeds
from ..game_data.rooms import RoomLayout
from ..generation.grid import DIRECTION_OFFSETS, GRID_WIDTH, door_target, layout_floor_cells
from . import backdrops as bd
from . import sprites

ROCK_ID = 1000
_CONVERTED_ROCKS = {1001, 1002, 1003, 1004, 1005}  # bomb, alt, tinted, super tinted, Fool's Gold rock
_PICKUP, _COLLECTIBLE, _SHOP_ITEM, _TRINKET, _PILL = 5, 100, 150, 350, 70
_CARDS = (300, 301)

BACKGROUND = "#000000"
WALL_COLOR = "#380D0D"
FLOOR_COLOR = "#332e28"
GRID_LINE = "#453f36"
TEXT_COLOR = "#f4eadb"
ULTRA_SECRET_TINT = (255, 185, 185, 255)  # Ultra Secret rooms are lit red
SUPER_SECRET_SHADE = (196, 196, 204, 255)  # Super Secret rooms are a little darker (user's comparison with the game)
HIDDEN_PASSAGE_TYPES = {7, 8, 29}  # no passages are drawn to or from secret rooms

# --- markers ---------------------------------------------------------------------

_PICKUP_MARKS = {
    5: ("#D25283", "RPickup"), 10: ("#d4af37", "$"), 20: ("#c0392b", "Heart"), 30: ("#8e8e8e", "key"),
    40: ("#4a4a4a", "Bomb"), 41: ("#932939", "ThrwB"), 42: ("#643B31", "BPoopN"), 50: ("#4D3F3A", "Ch"),
    51: ("#554E4E", "BCh"), 52: ("#8E888B", "SCh"), 53: ("#D8D8D8", "ECh"), 54: ("#633333", "MCh"),
    55: ("#2C211B", "OCh"), 56: ("#765139", "WCh"), 57: ("#F4AB02", "MCh"), 58: ("#515151", "HCh"),
    60: ("#B38707", "LCh"), 69: ("#B38707", "GBag"), 70: (["#525CB9", "#B30000", "#DE912D", "#464646"], "Pill"),
    90: ("#C0C09A", "LBatt"), 100: ("#3fa796", "Item"), 110: ("#392B51", "BShov"), 150: ("#B38707", "SItem"),
    300: ("#7B5D2F", "TCard"), 301: ("#8A8A9A", "Rune"), 340: ("#4D3F3A", "BCh"), 350: ("#6a4fb0", "Tket"), 360: ("#521515", "RCh"),
    370: ("#3fa796", "CTrophy"), 380: ("#AA9C8E", "IBed"), 390: ("#704372", "MCh"),
}
_MACHINE_MARK = ("#4472c4", "M")
_ENEMY_MARK = ("#a3312f", "E")
_OTHER_COLOR, _BACKGROUND_COLOR = "#7f8fa6", "#3a3630"
_PIT_MARK = ("#000000", "")
# Grid entities that stay visible even though they are not loot or enemies.
_GRID_MARKS = {
    1000: ("#56413C", "Rock"), 1001: ("#535353", "RBomb"), 1002: ("#6b6259", "AltR"), 1003: ("#272120", "TainR"),
    1004: ("#8A857B", "STainR"), 1005: ("#C8A02A", "GoldR"), 1300: ("#4B2A24", "TNT"), 1400: ("#d9812f", "Fire"), 1410: ("#c2392b", "RedFire"), 1490: ("#862534", "RPoop"),
    1494: ("#CAC001", "RnbwP"), 1495: ("#4B341A", "CPoop"), 1496: ("#E8C043", "GPoop"), 1497: ("#3E3E3E", "BPoop"),
    1498: ("#CAF2F2", "WPoop"), 1500: ("#5C362D", "BPoop"), 1900: ("#403734", "Block"), 1930: ("#8a8a8a", "x"),
    1931: ("#8a8a8a", "x"), 1940: ("#c7c2b0", "*"), 3000: _PIT_MARK, 4000: ("#d4af37", "Lock"),
    5000: ("#714243", "DevilS"), 5001: ("#b1a77f", "AngelS"), 9000: ("#4a4a4a", "TrapD"), 9100: ("#4a4a4a", "StairC"),
    10000: ("#627f89", "Gravity"),
}
_PLATE_MARKS = {0: ("#9aa6a4", "Plate"), 1: ("#66827d", "RPlate"), 2: ("#d4af37", "GPlate"),
                3: ("#e8d44d", "Button"), 9: ("#c0392b", "Kill"),
                **{variant: ("#4a3f3a", "Event") for variant in range(10, 14)}}
# Gemini and its cousins are drawn as two joined halves on one cell; this pushes them apart, in art pixels.
GEMINI, GEMINI_BABY_VARIANT, _GEMINI_APART = 79, 10, 11
_LABEL_LIMIT = 7  # a longer name is shortened to its initials
_UNKNOWN_LABEL = re.compile(r"\d+\.\d+")


def short_label(entity_type: int, variant: int) -> str:
    """A short mark for an entity with no icon: its name, its initials, or the raw id."""

    name = entity_label(entity_type, variant)
    if name.startswith("Unknown entity"):
        return f"{entity_type}.{variant}"
    if len(name) <= _LABEL_LIMIT:
        return name
    first = name.split()[0].strip(",'")
    return first if len(first) <= _LABEL_LIMIT else name[:_LABEL_LIMIT]
_HAZARD_TYPES = {33}  # Fire Place: named, but not an enemy


def _is_grid_mark(option: dict) -> bool:
    return option["entity_type"] in _GRID_MARKS or option["entity_type"] == 4500


def _mark(option: dict):
    kind, variant = option["entity_type"], option.get("variant", 0)
    other = (_OTHER_COLOR, short_label(kind, variant))
    if kind == 4500:
        return _PLATE_MARKS.get(variant, other)
    if kind in _GRID_MARKS:
        return _GRID_MARKS[kind]
    if not option.get("notable", True):
        return _BACKGROUND_COLOR, short_label(kind, variant)
    if kind == 5:
        if variant == 0 and option.get("subtype") == 0:
            return _PICKUP_MARKS[5][0], "RPickup"
        return _PICKUP_MARKS.get(variant, other)
    if kind == 6:
        return _MACHINE_MARK
    if kind in _HAZARD_TYPES or kind >= 999:
        return other
    return _ENEMY_MARK


def visible_markers(contents: list[dict], view_seed: int | None, rng: random.Random, *, show_background: bool = False) -> tuple:
    """(grid_x, grid_y, color, label, entity_type, variant, subtype) for each drawn spawn point.

    With ``view_seed`` None an unresolved choice shows its most likely option; with a
    seed it shows one weighted sample (an illustration, not the game's pick).
    """

    marks = []
    for point in contents:
        options = point["options"]
        visible = [o for o in options if o.get("notable", True)] or [o for o in options if _is_grid_mark(o)]
        if not visible and not show_background:
            continue
        resolved = point.get("resolved")
        if resolved is not None:
            base = next((o for o in options if o["entity_type"] == resolved["entity_type"] and o.get("variant", 0) == resolved["stb_variant"]), None)
            if base is None and resolved["entity_type"] in _CONVERTED_ROCKS:
                # A plain rock the game turned into a bomb / alt / tinted rock on entry: not an option in the file.
                base = next((o for o in options if o["entity_type"] == ROCK_ID and o.get("variant", 0) == resolved["stb_variant"]), None)
                if base is not None:
                    base = {**base, "entity_type": resolved["entity_type"], "label": entity_label(resolved["entity_type"], 0),
                            "id": f"{resolved['entity_type']}.0.0"}
            if base is None and resolved["entity_type"] == RED_FIREPLACE:
                # A fireplace the game lit red on entry (room_contents.RED_FIREPLACE): the room file only has 1400,
                # so without this the whole spawn point was dropped and the red fire went missing from the picture.
                base = next((o for o in options if o["entity_type"] == FIREPLACE), None)
                if base is not None:
                    base = {**base, "entity_type": RED_FIREPLACE, "label": entity_label(RED_FIREPLACE, 0),
                            "id": f"{RED_FIREPLACE}.0.0", "notable": True}
            if base is None and resolved["entity_type"] == MOVABLE_TNT:
                # A TNT barrel the game made pushable on entry (room_contents.MOVABLE_TNT).
                base = next((o for o in options if o["entity_type"] == TNT), None)
                if base is not None:
                    base = {**base, "entity_type": MOVABLE_TNT, "label": entity_label(MOVABLE_TNT, 0),
                            "id": f"{MOVABLE_TNT}.0.0", "notable": True}
            if base is None:
                continue
            picked = {**base, "variant": resolved["variant"], "subtype": resolved["subtype"]}
        elif len(options) == 1:
            picked = options[0]
        elif view_seed is not None:
            pool = visible or options
            picked = rng.choices(pool, weights=[max(0.0001, o["weight"]) for o in pool], k=1)[0]
        else:
            picked = max(visible or options, key=lambda o: o["weight"])
        color, label = _mark(picked)
        if len(options) > 1 and view_seed is None and resolved is None and not _is_grid_mark(picked):
            label = f"{label}?" if label else "?"
        if not visible and show_background:
            color, label = _BACKGROUND_COLOR, short_label(picked["entity_type"], picked.get("variant", 0))
        if isinstance(color, list):
            color = rng.choice(color)
        marks.append((point["grid_x"], point["grid_y"], color, label, picked["entity_type"], picked.get("variant", 0), picked.get("subtype", 0)))
    return tuple(marks)


def distinct_view_seeds(contents: list[dict], *, limit: int = 3, tries: int = 24, show_background: bool = False) -> list[int]:
    """Seeds whose sampled room looks different from the default view and from each other."""

    if not any(len(point["options"]) > 1 for point in contents):
        return []
    seen = {visible_markers(contents, None, random.Random(), show_background=show_background)}
    seeds = []
    for seed in range(tries):
        marks = visible_markers(contents, seed, random.Random(seed), show_background=show_background)
        if marks not in seen:
            seen.add(marks)
            seeds.append(seed)
            if len(seeds) >= limit:
                break
    return seeds


# --- room geometry ---------------------------------------------------------------

SECTION_W, SECTION_H = bd.SECTION_W, bd.SECTION_H


floor_cells = layout_floor_cells  # the room file's walkable cells, shared with the generator's door geometry


MARKER_DOOR, MARKER_DOOR_VARIANT = 970, 2
MIRROR_ROOM_SUBTYPE = 34


def _way_out_doors(layout: RoomLayout) -> dict[tuple[int, int], int]:
    """Door slots the room file keeps shut and marks with 970.2: the way out is not a neighbouring room.

    The editor marker sits on the slot the game fills with a door of its own -- the mirror in a Downpour/Dross Mirror
    Room, the mineshaft entrance in a Mines/Ashpit Secret Entrance or Mineshaft Lobby. Both dumped Mirror Rooms
    (X0JQ PRA4 and WXCE HHXY, Dross II) have a grid door exactly there, apart from the room's own entrance."""

    shut = {(door.grid_x, door.grid_y) for door in layout.doors if not door.exists}
    kind = bd.MIRROR_DOOR if layout.subtype == MIRROR_ROOM_SUBTYPE else bd.MINESHAFT_DOOR
    return {(point.grid_x, point.grid_y): kind for point in layout.spawns
            if (point.grid_x, point.grid_y) in shut
            and any((option.entity_type, option.variant) == (MARKER_DOOR, MARKER_DOOR_VARIANT)
                    for option in point.options)}


def door_openings(room, layout: RoomLayout, room_map: Sequence[int], rooms: Sequence,
                  markers: Sequence = ()) -> list[tuple[int, int, int, int]]:
    """Layout doors that lead to a real neighbour: (grid_x, grid_y, direction, door kind).

    ``markers`` (map_image.MapMarker): a door towards a marker linked to this room is Mega Satan's golden door."""

    marked = {marker.cell for marker in markers if marker.link_from in set(room.cells)}

    if room.room_type in HIDDEN_PASSAGE_TYPES:
        return []
    floor = floor_cells(layout.grid_width, layout.grid_height, room.shape)
    by_index = {other.index: other for other in rooms}
    ways_out = _way_out_doors(layout)
    openings = []
    for door in layout.doors:
        if not door.exists and (door.grid_x, door.grid_y) not in ways_out:
            continue
        for direction, (dx, dy) in enumerate(DIRECTION_OFFSETS):
            inside = (door.grid_x - dx, door.grid_y - dy)
            if inside in floor:
                break
        else:
            continue
        if not door.exists:
            openings.append((door.grid_x, door.grid_y, direction, ways_out[(door.grid_x, door.grid_y)]))
            continue
        target = (room.column + (inside[0] - 1) // SECTION_W + dx, room.line + (inside[1] - 1) // SECTION_H + dy)
        if target in marked:
            openings.append((door.grid_x, door.grid_y, direction, bd.MEGA_SATAN_DOOR))
            continue
        for slot in range(8):
            if not room.doors & (1 << slot) or door_target(room.column, room.line, room.shape, slot) != target:
                continue
            neighbour = by_index.get(room_map[target[1] * GRID_WIDTH + target[0]]) if 0 <= target[0] < 13 and 0 <= target[1] < 13 else None
            if neighbour is not None and neighbour.room_type not in HIDDEN_PASSAGE_TYPES:
                openings.append((door.grid_x, door.grid_y, direction, bd.door_kind(room.room_type, neighbour.room_type)))
            break
    return openings


# --- drawing ---------------------------------------------------------------------


def _pit_cells(contents: list[dict]) -> set[tuple[int, int]]:
    cells = set()
    for point in contents:
        resolved = point.get("resolved")
        if resolved is not None:
            if resolved["entity_type"] in sprites.PIT_TYPES:
                cells.add((point["grid_x"], point["grid_y"]))
        elif len(point["options"]) == 1 and point["options"][0]["entity_type"] in sprites.PIT_TYPES:
            cells.add((point["grid_x"], point["grid_y"]))
    return cells


_NEIGHBOUR_LETTERS = (("L", -1, 0), ("R", 1, 0), ("U", 0, -1), ("D", 0, 1), ("u", -1, -1), ("l", -1, 1), ("r", 1, -1), ("d", 1, 1))


def _segment_chains(markers) -> dict[tuple[int, int], int]:
    """Cell -> how far it stands behind its head, for every segmented boss in the room (``sprites.SEGMENTED_BOSSES``).

    A room file holds a cell per segment -- eight to thirteen for a Larry Jr., three for a Chub -- and the game
    grows one head with the rest behind it. The chain is a run of joined cells, so each run keeps a head of its own
    (0 here) and a Double Trouble room with two worms in it gets two heads.

    The head takes the run's **right-hand end**, because the art faces right: at the other end it would be looking
    into its own body. The distance then says what order to draw them in -- the tail first, so each segment lies
    over the one behind it and nothing covers the head.
    """

    chains: dict[tuple[int, int], int] = {}
    by_boss: dict[tuple[int, int], set[tuple[int, int]]] = {}
    for marker in markers:
        key = (marker[4], marker[5])
        if key in sprites.SEGMENTED_BOSSES:
            by_boss.setdefault(key, set()).add((marker[0], marker[1]))
    for cells in by_boss.values():
        waiting = set(cells)
        while waiting:
            run, reached = set(), [next(iter(waiting))]
            waiting.discard(reached[0])
            while reached:
                gx, gy = reached.pop()
                run.add((gx, gy))
                for dx, dy in DIRECTION_OFFSETS:
                    neighbour = (gx + dx, gy + dy)
                    if neighbour in waiting:
                        waiting.discard(neighbour)
                        reached.append(neighbour)
            ends = [cell for cell in run if sum((cell[0] + dx, cell[1] + dy) in run for dx, dy in DIRECTION_OFFSETS) == 1]
            head = max(ends or run)  # the rightmost end, or the lowest cell of a ring, which has no end
            chains[head] = 0
            step = [head]
            while step:  # walk the run from its head, counting the segments behind it
                gx, gy = step.pop()
                for dx, dy in DIRECTION_OFFSETS:
                    neighbour = (gx + dx, gy + dy)
                    if neighbour in run and neighbour not in chains:
                        chains[neighbour] = chains[gx, gy] + 1
                        step.append(neighbour)
    return chains


def draw_room(layout: RoomLayout, contents: list[dict], *, shape: int | None, room_type: int | None, room_subtype: int = 0,
              floor_name: str | None = None, stage_type: int = 0, doors=None, variant_seed: int = 0, view_seed: int | None = None,
              show_background: bool = False, max_width: int = 620, max_height: int = 460, min_cell: int = 12, max_cell: int = 64,
              dice_face: int | None = None, items: dict[tuple[int, int], int] | None = None,
              reward_items: tuple[int, ...] = (),
              shop_pickups: dict[tuple[int, int], tuple[int, int]] | None = None, grid_lines: bool = True,
              trinkets: dict[tuple[int, int], int] | None = None, placement_seed: int | None = None,
              room_stage: int = 0, labels: dict[tuple[int, int], str] | None = None,
              art_aspect: float | None = None) -> Image.Image:
    """``dice_face``: pips on a Dice Room's floor slab (contents.spawns.dice_floor_face), drawn under everything else.

    ``placement_seed``/``room_stage``: which pit sheet the room uses — half the Mines rooms stand in lava, Womb
    rooms in blood, every Flooded Caves room in water (``backdrops.has_water``).

    ``grid_lines``: outline every floor tile (off: only the game's own floor art shows). ``trinkets``: the trinket a
    random trinket spawn is expected to be, by grid cell.

    ``items``: predicted collectibles of the layout's pedestals and shop slots by grid cell; ``reward_items``: the boss reward(s),
    drawn in the middle of the room; ``shop_pickups``: the pickup (variant, subtype) a shop slot turns into.

    ``labels``: text written under the cell, used by the sprite catalogue to name what it draws.
    ``art_aspect``: a map tile's target width/height; its geometry fills the frame without distorting entity art."""

    grid_w, grid_h = layout.grid_width, layout.grid_height
    cell = max(min_cell, min(max_cell, max_width // grid_w, max_height // grid_h))
    backdrop = bd.room_backdrop(floor_name, stage_type, room_type, room_subtype)
    cell_x = cell
    if art_aspect is not None and art_aspect > 0:
        extra = 2 * max(0.0, bd.ART_WALL / bd.ART_CELL - 1) if backdrop is not None else 0
        cell_x = cell * art_aspect * (grid_h + extra) / (grid_w + extra)
    width, height = round(grid_w * cell_x), grid_h * cell
    decoration_seed = room_seeds(placement_seed).decoration if placement_seed is not None else None
    pit_sheet = bd.pit_sheet(backdrop, bd.has_water(backdrop, decoration_seed, room_stage))
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0)) if backdrop is not None else Image.new("RGB", (width, height), BACKGROUND)
    draw = ImageDraw.Draw(image)
    if backdrop is None:
        draw.rectangle((0, 0, width - 1, height - 1), fill=WALL_COLOR)
        draw.rectangle((cell_x, cell, width - cell_x - 1, height - cell - 1), fill=FLOOR_COLOR)

    floor = floor_cells(grid_w, grid_h, shape)
    line = (0, 0, 0, 60) if backdrop is not None else GRID_LINE
    # The game draws no grid over its floor, so a room with backdrop art does not either; a room without art keeps
    # the lines, because there the cells are all there is to read the room by.
    for gx, gy in floor if grid_lines and backdrop is None else ():
        draw.rectangle((gx * cell_x, gy * cell, gx * cell_x + cell_x, gy * cell + cell), outline=line)
    if backdrop is None:
        for gx in range(1, grid_w - 1):
            for gy in range(1, grid_h - 1):
                if (gx, gy) not in floor:
                    draw.rectangle((gx * cell_x, gy * cell, gx * cell_x + cell_x - 1, gy * cell + cell - 1), fill=BACKGROUND)

    carpet = sprites.carpet_sprite(room_type)
    if carpet is not None:  # centred on the room's middle cell (grid 7, 4), under everything else
        w = round(carpet.width * cell_x / bd.ART_CELL)
        h = round(carpet.height * cell / bd.ART_CELL)
        if image.mode != "RGBA":
            image = image.convert("RGBA")
            draw = ImageDraw.Draw(image)
        image.alpha_composite(carpet.resize((w, h), Image.Resampling.NEAREST), (round(width / 2 - w / 2), round(height / 2 - h / 2)))

    if dice_face is not None:
        slab = sprites.dice_floor_sprite(dice_face)
        if slab is not None:
            size = max(8, round(slab.width * cell / bd.ART_CELL))
            resized = slab.resize((size, size), Image.Resampling.NEAREST)
            if image.mode != "RGBA":
                image = image.convert("RGBA")
                draw = ImageDraw.Draw(image)
            image.alpha_composite(resized, (round(width / 2 - size / 2), round(height / 2 - size / 2)))

    font = ImageFont.load_default(size=max(9, cell // 3))
    radius = min(cell_x, cell) * 0.32
    rocks = bd.rock_sheet(backdrop)  # the room's own rock sheet (a Curse Room has Sheol's, an Arcade the Basement's)
    rng = random.Random(view_seed)
    pits = _pit_cells(contents)
    markers = visible_markers(contents, view_seed, rng, show_background=show_background)
    chains = _segment_chains(markers)
    # Things lying on the floor (pits, rails, plates, trapdoors) go under everything standing on it, and the far
    # end of a boss's chain under the rest of it, so that its head is drawn over its own body and not under it.
    markers = sorted(markers, key=lambda marker: (marker[4] not in sprites.FLOOR_LEVEL_TYPES,
                                                  -chains.get((marker[0], marker[1]), 0)))
    for gx, gy, color, label, kind, variant, subtype in markers:
        cx, cy = gx * cell_x + cell_x / 2, gy * cell + cell / 2
        if kind == sprites.MOM and variant == 0:
            # Mom stands at the doors only when she attacks from them: before the fight the room shows her foot.
            if gx in (1, grid_w - 2) or gy in (1, grid_h - 2):
                continue
            foot = sprites.mom_foot_sprite()
            if foot is not None:
                scale = cell / bd.ART_CELL
                w, h = max(4, round(foot.width * scale)), max(4, round(foot.height * scale))
                if image.mode != "RGBA":
                    image = image.convert("RGBA")
                    draw = ImageDraw.Draw(image)
                resized = foot.resize((w, h), Image.Resampling.NEAREST)
                # The shadow around the shoe is the part of the picture below the cell (sprites.MOM_FOOT_BELOW).
                left, top = int(cx - w / 2), int(cy + sprites.MOM_FOOT_BELOW * scale - h)
                crop_y = max(0, -top)
                image.alpha_composite(resized.crop((0, crop_y, w, h)), (left, top + crop_y))
                continue
        sprite, shift_x, shift_y = None, 0, 0
        overlay = None
        if kind == GEMINI:
            # The two halves share a cell (contents.room_contents._gemini_partners), so drawing both on the cell's
            # centre would hide one inside the other. They stand side by side in the game: the baby to the right.
            shift_x = _GEMINI_APART if variant >= GEMINI_BABY_VARIANT else -_GEMINI_APART
        grid_sprite = kind in sprites.GRID_EXTRA_TYPES
        if kind in sprites.ROCK_LIKE_TYPES:
            sprite = sprites.rock_like_sprite(floor_name, stage_type, room_type, kind, variant, rocks)
        elif grid_sprite:
            sprite = sprites.grid_extra_sprite(kind, variant, floor_name, room_type, room_subtype)
        elif kind in sprites.SPECIAL_ROCK_TYPES:
            sprite = sprites.special_rock_sprite(kind, rocks, gx, gy)
        elif kind == sprites.ROCK:
            sprite = sprites.rock_sprite(floor_name, stage_type, room_type, gx, gy, subtype, rocks)
            if subtype is not None and subtype >= sprites.BIG_ROCK_BASE:
                shift_x, shift_y = sprites.BIG_ROCK_SHIFT.get(subtype - sprites.BIG_ROCK_BASE, (0, 0))
            elif subtype is not None and subtype in sprites.SINGLE_ROCK_LIFT:
                shift_y = sprites.SINGLE_ROCK_LIFT[subtype]
        elif kind in sprites.PIT_TYPES:
            around = {letter for letter, dx, dy in _NEIGHBOUR_LETTERS if (gx + dx, gy + dy) in pits}
            sprite = sprites.pit_sprite(floor_name, stage_type, sprites.pit_frame(around), pit_sheet)
            shift_x = shift_y = -1  # pit frames sit at -14 on a 26 px cell
            if kind == sprites.RAIL_PIT:
                overlay = sprites.grid_extra_sprite(kind, variant, floor_name)  # the rail crossing the pit
        elif kind == sprites.SHOPKEEPER:
            sprite = sprites.keeper_sprite(variant, subtype, gx, gy, view_seed)
        elif (kind, variant) == sprites.CRANE_GAME and items and (gx, gy) in items:
            sprite = sprites.crane_sprite(items[gx, gy])  # the machine with the item it holds
        elif kind == _PICKUP and variant == _COLLECTIBLE and items and (gx, gy) in items:
            sprite = sprites.pedestal_sprite(items[gx, gy])
        elif kind == _PICKUP and variant == _SHOP_ITEM and items and (gx, gy) in items:
            sprite = sprites.item_sprite(items[gx, gy])
        elif kind == _PICKUP and variant == _SHOP_ITEM and shop_pickups and (gx, gy) in shop_pickups:
            sprite = sprites.entity_icon(_PICKUP, shop_pickups[gx, gy][0], floor_name, room_type)
        elif kind == _PICKUP and variant == _TRINKET and trinkets and (gx, gy) in trinkets:
            sprite = sprites.trinket_sprite(trinkets[gx, gy])
        elif kind == _PICKUP and variant == _TRINKET and subtype:  # the layout names the trinket itself
            sprite = sprites.trinket_sprite(subtype & 0x7FFF)
        elif kind == _PICKUP and variant == _PILL and subtype:  # the colour we rolled (contents.pocket)
            sprite = sprites.pill_sprite(subtype)
        elif kind == _PICKUP and variant in _CARDS and subtype:  # the card we rolled; runes keep their own picture
            sprite = sprites.card_sprite(subtype)
        if sprite is None and chains.get((gx, gy)):
            sprite = sprites.segment_icon(kind, variant)
        if sprite is None:
            sprite = sprites.entity_icon(kind, variant, floor_name, room_type)

        if sprite is not None:
            tiled = kind in (sprites.ROCK, *sprites.PIT_TYPES, *sprites.ROCK_LIKE_TYPES) or (
                kind in sprites.SPECIAL_ROCK_TYPES and rocks is not None)
            # Grid art covers its stretched cell; entities keep one scale on both axes even in a wide map tile.
            art_cell = sprites.ROCK_ART_CELL if tiled or grid_sprite else bd.ART_CELL
            sprite_scale = cell / bd.ART_CELL
            scale_x = cell_x / art_cell if tiled or grid_sprite else sprite_scale
            scale_y = cell / art_cell
            for layer, centred in ((sprite, not tiled and grid_sprite), (overlay, True)):
                if layer is None:
                    continue
                w = max(4, round(layer.width * scale_x) + tiled)  # +1 px hides seams between tiled sprites
                h = max(4, round(layer.height * scale_y) + tiled)
                resized = layer.resize((w, h), Image.Resampling.NEAREST)
                if centred or kind in sprites.CENTRED_ON_CELL:
                    top = cy - h / 2  # grid art is centred on its cell's origin
                else:
                    top = cy - h / 2 if h <= cell * 1.4 else cy + cell * 0.45 - h  # tall sprites stand on their cell
                dx, dy = (0, 0) if layer is overlay else (shift_x, shift_y)
                left, top = int(cx - w / 2 + dx * scale_x), int(top + dy * scale_y)
                if image.mode == "RGBA":
                    crop_x, crop_y = max(0, -left), max(0, -top)
                    image.alpha_composite(resized.crop((crop_x, crop_y, w, h)), (left + crop_x, top + crop_y))
                else:
                    image.paste(resized, (left, top), resized)
            continue

        if color == _BACKGROUND_COLOR and _UNKNOWN_LABEL.fullmatch(label or ""):
            continue  # an editor-only marker with no name and no art (969, 1999, ...): nothing to see in the game
        if (color, label) == _PIT_MARK:
            half = min(cell_x, cell) * 0.42
            draw.rectangle((cx - half, cy - half, cx + half, cy + half), fill="#050505", outline=GRID_LINE)
            continue
        draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=color, outline=BACKGROUND)
        if label:
            box = draw.textbbox((0, 0), label, font=font)
            draw.text((cx - (box[2] - box[0]) / 2 - box[0], cy - (box[3] - box[1]) / 2 - box[1]), label, font=font, fill=TEXT_COLOR)

    if labels:
        # The sprite catalogue writes what each cell is under it (app.sprite_catalog); the map is zoomed into to read
        # it. Drawn last, so no sprite covers the text, and outlined, because the floors are light and dark both.
        label_draw = ImageDraw.Draw(image)
        for (gx, gy), text in labels.items():
            # Long ids (1000.0.107) are written smaller rather than over the next cell.
            label_font = ImageFont.load_default(size=max(7, min(round(cell * 0.34), round(cell * 2.0 / len(text)))))
            box = label_draw.textbbox((0, 0), text, font=label_font)
            left = gx * cell_x + (cell_x - (box[2] - box[0])) / 2 - box[0]
            label_draw.text((left, gy * cell + cell * 0.72), text, font=label_font, fill="#ffffff",
                            stroke_width=max(1, round(cell * 0.02)), stroke_fill="#000000")

    for number, item_id in enumerate(reward_items):
        sprite = sprites.pedestal_sprite(item_id)
        if sprite is None:
            continue
        scale = cell / bd.ART_CELL
        w, h = max(4, round(sprite.width * scale)), max(4, round(sprite.height * scale))
        resized = sprite.resize((w, h), Image.Resampling.NEAREST)
        offset = (number - (len(reward_items) - 1) / 2) * cell * 2
        # One row under the middle, where the boss's own sprite does not cover it.
        left, top = int(width / 2 + offset - w / 2), int(height / 2 + cell * 2.45 - h)
        if image.mode != "RGBA":
            image = image.convert("RGBA")
        image.alpha_composite(resized, (max(0, left), max(0, top)))

    walls = bd.compose_backdrop(backdrop, grid_w, grid_h, floor, shape, variant_seed, room_type, room_subtype) if backdrop is not None else None
    if walls is None:
        return image.convert("RGB")
    scale_x, scale_y = cell_x / bd.ART_CELL, cell / bd.ART_CELL
    # Game walls are thicker than one grid cell; each axis gets its own margin, while entity art above stays square.
    margin_x = max(0, round(bd.ART_WALL * scale_x) - cell_x)
    margin_y = max(0, round(bd.ART_WALL * scale_y) - cell)
    if room_type == bd.ULTRA_SECRET:
        walls = ImageChops.multiply(walls, Image.new("RGBA", walls.size, ULTRA_SECRET_TINT))
    else:
        bd.draw_doors(walls, doors or (), (backdrop, bd.floor_backdrop(floor_name, stage_type)), room_type)
    full = walls.resize((round(width + 2 * margin_x), round(height + 2 * margin_y)), Image.Resampling.NEAREST)
    full.alpha_composite(image, (round(margin_x), round(margin_y)))
    if room_type == bd.SUPER_SECRET:  # the game lights Super Secret Rooms a little darker
        full = ImageChops.multiply(full, Image.new("RGBA", full.size, SUPER_SECRET_SHADE))
    return full.convert("RGB")
