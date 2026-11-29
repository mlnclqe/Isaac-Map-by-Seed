"""Room-type icons cut from the game's own minimap sprite sheet, cached as PNG files."""

from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path

from PIL import Image

from ..game_data.anm2 import parse_anm2
from ..game_data.archive import Archive, ArchiveError
from ..game_data.install import packed_dir

ARCHIVE = "afterbirthp.a"
ANM2_PATH = "resources/gfx/ui/minimap_icons.anm2"
SHEET_PATH = "resources/gfx/ui/minimap_icons.png"

# Room type -> (icon key, animation in minimap_icons.anm2). Teleporter rooms share one picture.
ICON_BY_ROOM_TYPE = {
    2: ("shop", "IconShop"), 4: ("treasure", "IconTreasureRoom"), 5: ("boss", "IconBoss"),
    6: ("miniboss", "IconMiniboss"), 7: ("secret", "IconSecretRoom"), 8: ("super_secret", "IconSuperSecretRoom"),
    9: ("arcade", "IconArcade"), 10: ("curse", "IconCurseRoom"), 11: ("challenge", "IconAmbushRoom"),
    12: ("library", "IconLibrary"), 13: ("sacrifice", "IconSacrificeRoom"), 14: ("devil", "IconDevilRoom"),
    15: ("angel", "IconAngelRoom"), 17: ("boss_rush", "IconBossAmbushRoom"), 18: ("isaacs", "IconIsaacsRoom"),
    19: ("barren", "IconBarrenRoom"), 20: ("chest", "IconChestRoom"), 21: ("dice", "IconDiceRoom"),
    24: ("planetarium", "IconPlanetarium"), 25: ("teleporter", "IconTeleporterRoom"),
    26: ("teleporter_exit", "IconTeleporterRoom"), 29: ("ultra_secret", "IconUltraSecretRoom"),
}
_MANIFEST = "icons.json"
# The game draws each icon against its own anm2 pivot, so inside the 16x16 frame the drawing sits up and to the left
# (the Treasure Room's crown fills 3..10 x 3..9). On the map, at its own size, that is invisible; the setup card draws
# the same icons several times over, where it is plain. These copies hold the same drawing centred, and nothing but
# that card uses them -- the map keeps the game's own framing.
_CENTRED = ".center"


def _centred(image: Image.Image) -> Image.Image:
    box = image.getbbox()
    if box is None:
        return image
    drawing = image.crop(box)
    out = Image.new("RGBA", image.size)
    out.alpha_composite(drawing, ((image.width - drawing.width) // 2, (image.height - drawing.height) // 2))
    return out


def _from_cache(cache_dir: Path) -> dict[str, Image.Image] | None:
    manifest = cache_dir / _MANIFEST
    wanted = {key for key, _ in ICON_BY_ROOM_TYPE.values()}
    try:
        keys = set(json.loads(manifest.read_text(encoding="utf-8"))["keys"])
        if keys != wanted or any(not (cache_dir / f"{key}{_CENTRED}.png").is_file() for key in keys):
            return None
        return {key: Image.open(cache_dir / f"{key}.png").convert("RGBA") for key in keys}
    except (OSError, ValueError, KeyError):
        return None


def load_minimap_icons(cache_dir: Path | str, game_packed_dir: Path | None = None) -> dict[str, Image.Image]:
    """Icon key -> RGBA image. Empty if the game files are not available (the map then shows text marks)."""

    cache_dir = Path(cache_dir)
    cached = _from_cache(cache_dir)
    if cached is not None:
        return cached
    source = game_packed_dir or packed_dir()
    if source is None or not (source / ARCHIVE).is_file():
        return {}
    try:
        archive = Archive(source / ARCHIVE)
        anm2, sheet_bytes = archive.read(ANM2_PATH), archive.read(SHEET_PATH)
        if anm2 is None or sheet_bytes is None:
            return {}
        animations = parse_anm2(anm2)
        sheet = Image.open(BytesIO(sheet_bytes)).convert("RGBA")
        icons = {}
        for key, animation in ICON_BY_ROOM_TYPE.values():
            frame = animations.frame(animation)
            if Path(frame.sheet).name.casefold() != Path(SHEET_PATH).name.casefold():
                raise ValueError(f"{animation} uses an unexpected sheet {frame.sheet}")
            icons[key] = sheet.crop(frame.crop)
        cache_dir.mkdir(parents=True, exist_ok=True)
        for key, image in icons.items():
            image.save(cache_dir / f"{key}.png")
            _centred(image).save(cache_dir / f"{key}{_CENTRED}.png")
        (cache_dir / _MANIFEST).write_text(json.dumps({"keys": sorted(icons)}), encoding="utf-8")
        return icons
    except (ArchiveError, OSError, ValueError, KeyError, IndexError):
        return {}
