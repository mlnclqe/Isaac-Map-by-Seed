"""``.anm2`` sprite animation files: which part of which sheet each frame shows."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath
from xml.etree import ElementTree


@dataclass(frozen=True)
class AnimationFrame:
    layer: str
    sheet: str  # sheet path as written in the file
    crop: tuple[int, int, int, int]  # left, top, right, bottom on the sheet
    offset: tuple[int, int]  # XPosition / YPosition
    pivot: tuple[int, int]
    visible: bool


@dataclass(frozen=True)
class Animations:
    frames: dict[str, tuple[AnimationFrame, ...]]  # animation name -> frames of all layers, in file order
    sheets: dict[int, str]

    def frame(self, animation: str, index: int = 0) -> AnimationFrame:
        frames = self.frames.get(animation)
        if frames is None:
            raise KeyError(f"no animation {animation!r}")
        if not 0 <= index < len(frames):
            raise IndexError(f"animation {animation!r} has {len(frames)} frames, not {index + 1}")
        return frames[index]


def _int(node: ElementTree.Element, name: str) -> int:
    return int(node.attrib.get(name, "0"))


def parse_anm2(data: bytes | str) -> Animations:
    root = ElementTree.fromstring(data)
    sheets = {int(s.attrib["Id"]): PurePosixPath(s.attrib["Path"]).as_posix() for s in root.iterfind("./Content/Spritesheets/Spritesheet")}
    layers = {}
    for layer in root.iterfind("./Content/Layers/Layer"):
        sheet_id = int(layer.attrib["SpritesheetId"])
        if sheet_id not in sheets:
            raise ValueError(f"layer {layer.attrib['Id']} uses a missing spritesheet {sheet_id}")
        layers[int(layer.attrib["Id"])] = (layer.attrib.get("Name", layer.attrib["Id"]), sheets[sheet_id])

    animations = {}
    for animation in root.iterfind("./Animations/Animation"):
        frames = []
        for track in animation.iterfind("./LayerAnimations/LayerAnimation"):
            layer_id = int(track.attrib.get("LayerId", "0"))
            if layer_id not in layers:
                raise ValueError(f"animation {animation.attrib['Name']!r} uses a missing layer {layer_id}")
            name, sheet = layers[layer_id]
            for node in track.iterfind("./Frame"):
                left, top = _int(node, "XCrop"), _int(node, "YCrop")
                frames.append(
                    AnimationFrame(
                        layer=name,
                        sheet=sheet,
                        crop=(left, top, left + _int(node, "Width"), top + _int(node, "Height")),
                        offset=(_int(node, "XPosition"), _int(node, "YPosition")),
                        pivot=(_int(node, "XPivot"), _int(node, "YPivot")),
                        visible=node.attrib.get("Visible", "true").lower() == "true",
                    )
                )
        animations[animation.attrib["Name"]] = tuple(frames)
    return Animations(animations, sheets)
