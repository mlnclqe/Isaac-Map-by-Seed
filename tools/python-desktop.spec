import json
from pathlib import Path

from PIL import Image

root = Path(SPECPATH).parent
project = root / "src" / "IMbS"
exe_icon = Path(workpath) / "isaac.ico"
with Image.open(project / "render" / "assets" / "characters" / "faces" / "0.png") as source:
    face = source.convert("RGBA")
sizes = (16, 24, 32, 48, 64, 128, 256)
frames = [face.resize((size, size), Image.Resampling.NEAREST) for size in sizes]
frames[-1].save(exe_icon, sizes=[frame.size for frame in frames], append_images=frames[:-1])
icons = project / "render" / "assets" / "entity_icons"
sources = icons / "_wiki_sources.json"
wiki_files = [sources]
for name in json.loads(sources.read_text(encoding="utf-8")):
    file = icons / name
    if file.parent != icons or file.suffix != ".png" or not file.is_file():
        raise SystemExit(f"Missing or invalid bundled wiki icon: {file}")
    wiki_files.append(file)
a = Analysis(
    [str(root / "tools" / "python-desktop.py")],
    pathex=[str(root / "src"), str(root / "tools")],
    datas=[(str(root / "LICENSE"), "."),
           (str(project / "app" / "web"), "IMbS/app/web"),
           (str(project / "contents" / "entity_names.json"), "IMbS/contents"),
           *((str(file), "wiki-icons") for file in wiki_files)],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="Isaac-Map-by-Seed", console=False, upx=False, icon=str(exe_icon))
