"""Human-readable names and the room tooltip shown when hovering the map."""

from __future__ import annotations

from .generation.grid import RoomShape
from .generation.plan import FloorRoom

ROOM_TYPE_NAMES = {
    0: "ROOM_NULL", 1: "ROOM_DEFAULT", 2: "ROOM_SHOP", 3: "ROOM_ERROR", 4: "ROOM_TREASURE", 5: "ROOM_BOSS",
    6: "ROOM_MINIBOSS", 7: "ROOM_SECRET", 8: "ROOM_SUPER_SECRET", 9: "ROOM_ARCADE", 10: "ROOM_CURSE",
    11: "ROOM_CHALLENGE", 12: "ROOM_LIBRARY", 13: "ROOM_SACRIFICE", 14: "ROOM_DEVIL", 15: "ROOM_ANGEL",
    16: "ROOM_DUNGEON", 17: "ROOM_BOSSRUSH", 18: "ROOM_ISAACS", 19: "ROOM_BARREN", 20: "ROOM_CHEST",
    21: "ROOM_DICE", 22: "ROOM_BLACK_MARKET", 23: "ROOM_GREED_EXIT", 24: "ROOM_PLANETARIUM",
    25: "ROOM_TELEPORTER", 26: "ROOM_TELEPORTER_EXIT", 27: "ROOM_SECRET_EXIT", 28: "ROOM_BLUE",
    29: "ROOM_ULTRASECRET", 30: "ROOM_DEATHMATCH",
}
SHOPKEEPER = 17


def room_type_name(room_type: int) -> str:
    return ROOM_TYPE_NAMES.get(room_type, f"ROOM_TYPE_{room_type}")


def _contents_lines(contents: list[dict]) -> list[str]:
    counts: dict[str, int] = {}
    choices: list[str] = []
    hidden = 0
    for point in contents:
        options, resolved = point["options"], point.get("resolved")
        if resolved is not None:
            option = next((o for o in options if o["entity_type"] == resolved["entity_type"] and o["variant"] == resolved["stb_variant"]), None)
            if option is None:
                continue
            if not option["notable"]:
                hidden += 1
                continue
            label = option["label"]
            if resolved["entity_type"] == SHOPKEEPER and resolved["variant"] != 2:
                coin_eyes = ", coin eyes" if resolved["variant"] in (3, 4) else ""
                label = f"{label} (skin {resolved['subtype']}{coin_eyes})"
            counts[label] = counts.get(label, 0) + 1
        elif len(options) == 1:
            if options[0]["notable"]:
                counts[options[0]["label"]] = counts.get(options[0]["label"], 0) + 1
            else:
                hidden += 1
        else:
            notable = [o for o in options if o["notable"]]
            if not notable:
                hidden += 1
            else:
                choices.append("  • one of: " + ", ".join(f"{o['label']} ({o['weight']:.2f})" for o in notable))
    lines = []
    if counts or choices:
        lines += ["", "Possible contents:"]
        lines += [f"  • {label}" + (f" ×{count}" if count > 1 else "") for label, count in counts.items()]
        lines += choices
    if hidden:
        lines.append(f"  ({hidden} decoration/obstacle spawns hidden)")
    return lines


def room_tooltip(room: FloorRoom, contents: list[dict] | None = None) -> str:
    lines = [f"GridIndex: {room.grid_index}", f"RoomType: {room_type_name(room.room_type)}", f"Shape: {RoomShape(room.shape).name}"]
    if room.variant >= 0:
        lines.append(f"Variant: {room.variant}")
    if room.subtype >= 0:
        lines.append(f"Subtype: {room.subtype}")
    if room.entry is not None:
        key = room.entry.key
        lines.append(f"Config: stage={key.stage} mode={key.mode} resource={key.index}")
    lines += [f"Generation order: {room.index}", f"Distance from start: {room.distance}"]
    if contents:
        lines += _contents_lines(contents)
    return "\n".join(lines)
