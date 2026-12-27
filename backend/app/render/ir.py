"""Intermediate representation of a rendered advertisement (pure data, no FFmpeg syntax)."""

from dataclasses import dataclass, field
from typing import Literal

Anim = Literal["none", "fade", "slide_up", "slide_down", "from_left", "from_right", "pop"]


@dataclass(frozen=True)
class TextLayer:
    text: str
    font: str
    size: int
    color: str  # "#RRGGBB"
    y: int  # top of the font box (y_align=font)
    x: int | None = None  # None = horizontally centred
    anim: Anim = "fade"
    delay: float = 0.0  # seconds from the scene clip start
    duration: float = 0.45
    role: str = "body"  # headline | kicker | price | strike | cta | body
    strike: bool = False
    strike_color: str | None = None


@dataclass(frozen=True)
class BoxLayer:
    x: int
    y: int
    w: int
    h: int
    color: str
    opacity: float = 1.0
    anim: Literal["none", "grow_w", "grow_h", "appear"] = "none"
    delay: float = 0.0
    duration: float = 0.45


@dataclass(frozen=True)
class ImageLayer:
    path: str
    asset_id: str
    x: int
    y: int
    w: int
    h: int
    zoom: float = 1.12  # cover-scale factor before the slow pan crop
    pan: Literal["left", "right", "up", "down"] = "left"
    delay: float = 0.0
    duration: float = 0.5


@dataclass(frozen=True)
class Background:
    kind: Literal["solid", "gradient"]
    colors: tuple[str, ...]
    speed: float = 0.006


@dataclass
class Scene:
    index: int
    beat: str
    duration: float  # seconds this scene owns on the timeline (excluding outgoing overlap)
    background: Background
    texts: list[TextLayer] = field(default_factory=list)
    boxes: list[BoxLayer] = field(default_factory=list)  # drawn under texts
    images: list[ImageLayer] = field(default_factory=list)  # drawn under boxes
    overlay_boxes: list[BoxLayer] = field(default_factory=list)  # drawn above images
    underlay_boxes: list[BoxLayer] = field(default_factory=list)  # drawn below images
    transition_out: str = "fade"


@dataclass
class Storyboard:
    width: int
    height: int
    fps: int
    duration: float
    transition_seconds: float
    scenes: list[Scene]
    template_id: str
