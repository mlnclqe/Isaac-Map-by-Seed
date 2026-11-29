"""Persistent paths for the packaged application and the source checkout."""

import os
import sys
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))
DATA_DIR = (Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Isaac Map by Seed"
            if FROZEN else Path(__file__).resolve().parents[2])
ASSETS = DATA_DIR / "cache" / "assets" if FROZEN else Path(__file__).with_name("render") / "assets"
