"""A generated floor as plain JSON-ready data (used by the app's export and the bot)."""

from __future__ import annotations

from .contents.room_contents import room_contents
from .describe import room_type_name
from .generation.grid import GRID_WIDTH, RoomShape
from .generation.run import GeneratedFloor

EXPORT_FORMAT = "isaac-map-floor/1"


def _grid(room) -> int:
    return room.line * GRID_WIDTH + room.column


def floor_to_dict(floor: GeneratedFloor) -> dict:
    result, specials = floor.result, floor.result.specials
    rooms = result.rooms
    return {
        "format": EXPORT_FORMAT,
        "seed": floor.seed_text,
        "run_seed": floor.run_seed,
        "difficulty": floor.difficulty,
        "generation_profile": floor.profile.name,
        "floor": floor.floor.name,
        "stage_type": floor.stage_type,
        "stage_seed": result.start.stage_seed,
        "curse_mask": result.start.curse_mask,
        "attempts": [
            {"outcome": a.outcome, "target_room_count": a.target_room_count} for a in result.attempts
        ],
        "boss": {"id": specials.boss.boss_id, "grid_index": _grid(rooms[specials.boss_room])},
        "rooms": [
            {
                "index": room.index,
                "grid_index": _grid(room),
                "column": room.column,
                "row": room.line,
                "room_type": room.room_type,
                "room_type_name": room_type_name(room.room_type),
                "shape": RoomShape(room.shape).name,
                "cells": [y * GRID_WIDTH + x for x, y in room.cells],
                "doors": room.doors,
                "neighbors": sorted(room.neighbors),
                "variant": None if room.variant < 0 else room.variant,
                "subtype": None if room.subtype < 0 else room.subtype,
                "distance_from_start": room.distance,
                "layout": None if room.entry is None else {
                    "stage": room.entry.key.stage, "index": room.entry.key.index, "name": room.entry.layout.name,
                },
                "contents": room_contents(room.contents_entry.layout if room.contents_entry else None, room.placement_seed,
                                          floor.difficulty, room_stage=floor.room_stage, room=room),
            }
            for room in rooms
        ],
    }
