"""The last seed, difficulty and character, remembered between launches."""

from __future__ import annotations

import json

from .theme import CHARACTER_GROUPS, DIFFICULTY_CHOICES, OUTPUT_DIR

SETTINGS_FILE = OUTPUT_DIR / "app_settings.json"


def load_settings() -> dict[str, str]:
    try:
        data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    settings = {key: value for key, value in data.items() if isinstance(value, str)}
    if settings.get("difficulty") not in (None, *(value for value, _ in DIFFICULTY_CHOICES)):
        settings.pop("difficulty")
    if settings.get("character") not in (None, *(value for value, _name, _icon in CHARACTER_GROUPS)):
        settings.pop("character")
    return settings


def save_settings(settings: dict[str, str]) -> None:
    try:
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS_FILE.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    except OSError:
        pass  # a convenience only
