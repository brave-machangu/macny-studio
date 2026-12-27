"""Compile a Storyboard into an FFmpeg filter script and argument list (pure function).

User-visible text never appears in the filter script or the command line: each line is written
to its own UTF-8 text file and referenced with ``textfile=`` and ``expansion=none``, so
characters such as % : ' \\ { } need no escaping and cannot inject filter syntax.
"""

import re
from dataclasses import dataclass
from pathlib import Path

from app.render.fonts import font_path
from app.render.ir import BoxLayer, ImageLayer, Scene, Storyboard, TextLayer
from app.render.text import clean_line
from app.render.timeline import SceneTiming, compute

_SAFE_PATH = re.compile(r"^[A-Za-z0-9_./\-]+$")
XFADE_TRANSITIONS = {
    "fade",
    "fadeblack",
    "dissolve",
    "smoothleft",
    "smoothright",
    "smoothup",
    "smoothdown",
    "slideleft",
    "slideright",
    "slideup",
    "slidedown",
    "wipeleft",
    "wiperight",
    "wipeup",
    "wipedown",
    "circleopen",
    "radial",
}


class CompileError(ValueError):
    pass


@dataclass(frozen=True)
class EncodeSettings:
    preset: str = "medium"
    crf: int = 20
    threads: int = 4
    audio: bool = True  # silent AAC track for player compatibility


@dataclass(frozen=True)
class CompiledJob:
    args: list[str]  # argv without the ffmpeg binary
    filter_script: str
    text_files: dict[str, str]  # path -> content
    timings: list[SceneTiming]


def _safe(path: str) -> str:
    if not _SAFE_PATH.match(path):
        raise CompileError(f"unsafe path for filtergraph: {path!r}")
    return path


def _hex(color: str) -> str:
    if not re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
        raise CompileError(f"bad colour {color!r}")
    return "0x" + color[1:].upper()


def _ease(delay: float, dur: float) -> str:
    e = f"clip((t-{delay:.3f})/{max(dur, 0.01):.3f},0,1)"
    return f"(1-pow(1-{e},3))"


def _text_filter(t: TextLayer, path: str, w: int) -> str:
    ease = _ease(t.delay, t.duration)
    x0 = "(w-text_w)/2" if t.x is None else str(t.x)
    x, y, alpha = x0, str(t.y), ease
    off = round(0.06 * w)
    if t.anim == "none":
        alpha = "1"
    elif t.anim == "slide_up":
        y = f"{t.y}+{off}*(1-{ease})"
    elif t.anim == "slide_down":
        y = f"{t.y}-{off}*(1-{ease})"
    elif t.anim == "from_left":
        x = f"{x0}-{round(0.7 * w)}*(1-{ease})"
        alpha = f"min(1,3*{ease})"
    elif t.anim == "from_right":
        x = f"{x0}+{round(0.7 * w)}*(1-{ease})"
        alpha = f"min(1,3*{ease})"
    elif t.anim == "pop":
        alpha = _ease(t.delay, t.duration / 3)
        y = f"{t.y}+{round(off / 2)}*(1-{ease})"
    return (
        f"drawtext=fontfile={_safe(font_path(t.font))}:textfile={_safe(path)}:expansion=none:"
        f"fontsize={t.size}:fontcolor={_hex(t.color)}:y_align=font:"
        f"x='{x}':y='{y}':alpha='{alpha}'"
    )


def _box_filter(b: BoxLayer) -> str:
    color = f"{_hex(b.color)}@{b.opacity:.2f}"
    w, h = str(b.w), str(b.h)
    enable = ""
    if b.anim == "grow_w":
        w = f"max(1,{b.w}*{_ease(b.delay, b.duration)})"
        enable = f":enable='gte(t,{b.delay:.3f})'"
    elif b.anim == "grow_h":
        h = f"max(1,{b.h}*{_ease(b.delay, b.duration)})"
        enable = f":enable='gte(t,{b.delay:.3f})'"
    elif b.anim == "appear":
        enable = f":enable='gte(t,{b.delay:.3f})'"
    return f"drawbox=x={b.x}:y={b.y}:w='{w}':h='{h}':color={color}:t=fill{enable}"


def _strike_filter(t: TextLayer, frame_w: int) -> str:
    from app.render.text import width

    tw = round(width(t.text, t.font, t.size))
    x = (frame_w - tw) // 2 if t.x is None else t.x
    y = t.y + round(t.size * 0.55)
    # Thin and semi-transparent: the struck price must stay legible (people and OCR).
    thick = max(2, round(t.size * 0.045))
    color = _hex(t.strike_color or t.color)
    end = t.delay + t.duration
    grow = f"max(1,{tw + 8}*{_ease(end, 0.3)})"
    return (
        f"drawbox=x={x - 4}:y={y}:w='{grow}':h={thick}:color={color}@0.6:t=fill"
        f":enable='gte(t,{end:.3f})'"
    )


def _background(scene: Scene, w: int, h: int, fps: int, length: float) -> str:
    bg = scene.background
    if bg.kind == "solid" or len(bg.colors) == 1:
        return f"color=c={_hex(bg.colors[0])}:s={w}x{h}:r={fps}:d={length:.3f}"
    cols = ":".join(f"c{i}={_hex(c)}" for i, c in enumerate(bg.colors[:8]))
    return (
        f"gradients=s={w}x{h}:r={fps}:d={length:.3f}:{cols}:n={min(len(bg.colors), 8)}"
        f":x0=0:y0=0:x1={w}:y1={h}:speed={bg.speed}:seed=1"
    )


def compile_storyboard(
    board: Storyboard, workdir: Path, output: Path, encode: EncodeSettings
) -> CompiledJob:
    w, h, fps = board.width, board.height, board.fps
    timings = compute(board)
    text_files: dict[str, str] = {}
    inputs: list[str] = []
    image_inputs: list[tuple[ImageLayer, int, float]] = []
    chains: list[str] = []

    for scene, tm in zip(board.scenes, timings, strict=True):
        if scene.transition_out not in XFADE_TRANSITIONS:
            raise CompileError(f"unknown transition {scene.transition_out}")
        k = scene.index
        chains.append(f"{_background(scene, w, h, fps, tm.clip_length)}[bg{k}]")
        label = f"bg{k}"
        if scene.underlay_boxes:  # e.g. a product card frame that sits *behind* the photo
            under = ",".join(_box_filter(b) for b in scene.underlay_boxes)
            chains.append(f"[{label}]{under}[bg{k}u]")
            label = f"bg{k}u"
        for j, img in enumerate(scene.images):
            idx = len(image_inputs)
            image_inputs.append((img, idx, tm.clip_length))
            pan_x = {"left": "(iw-ow)*(1-t/{L})", "right": "(iw-ow)*t/{L}"}.get(
                img.pan, "(iw-ow)/2"
            )
            pan_y = {"up": "(ih-oh)*(1-t/{L})", "down": "(ih-oh)*t/{L}"}.get(img.pan, "(ih-oh)/2")
            L = f"{tm.clip_length:.3f}"
            chains.append(
                f"[{idx}:v]scale={round(img.w * img.zoom)}:{round(img.h * img.zoom)}:"
                f"force_original_aspect_ratio=increase,"
                f"crop={img.w}:{img.h}:x='{pan_x.format(L=L)}':y='{pan_y.format(L=L)}',"
                f"format=rgba,fade=t=in:st={img.delay:.3f}:d={img.duration:.3f}:alpha=1"
                f"[img{k}_{j}]"
            )
            chains.append(f"[{label}][img{k}_{j}]overlay=x={img.x}:y={img.y}[bg{k}i{j}]")
            label = f"bg{k}i{j}"
        filters = [_box_filter(b) for b in scene.boxes + scene.overlay_boxes]
        for i, t in enumerate(scene.texts):
            path = str(workdir / f"s{k:02d}_t{i:02d}.txt")
            text_files[path] = clean_line(t.text)
            filters.append(_text_filter(t, path, w))
            if t.strike:
                filters.append(_strike_filter(t, w))
        filters += ["format=yuv420p", "setsar=1"]
        chains.append(f"[{label}]" + ",".join(filters) + f"[s{k}]")

    prev = "s0"
    for scene, tm in zip(board.scenes[1:], timings[1:], strict=True):
        out = f"x{scene.index}"
        transition = board.scenes[scene.index - 1].transition_out
        chains.append(
            f"[{prev}][s{scene.index}]xfade=transition={transition}:"
            f"duration={board.transition_seconds:.3f}:offset={tm.xfade_offset:.3f}[{out}]"
        )
        prev = out
    chains.append(f"[{prev}]fps={fps},format=yuv420p[vout]")
    script = ";\n".join(chains) + "\n"

    script_path = workdir / "filter.txt"
    for img, _, length in image_inputs:
        inputs += [
            "-loop",
            "1",
            "-framerate",
            str(fps),
            "-t",
            f"{length:.3f}",
            "-i",
            _safe(img.path),
        ]
    audio_index = len(image_inputs)
    args = ["-hide_banner", "-nostdin", "-y", "-loglevel", "error", *inputs]
    if encode.audio:
        args += ["-f", "lavfi", "-t", f"{board.duration:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
    args += ["-filter_complex_script", _safe(str(script_path)), "-map", "[vout]"]
    if encode.audio:
        args += ["-map", f"{audio_index}:a", "-c:a", "aac", "-b:a", "64k"]
    args += [
        "-c:v",
        "libx264",
        "-preset",
        encode.preset,
        "-crf",
        str(encode.crf),
        "-profile:v",
        "high",
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(fps),
        "-g",
        str(fps * 2),
        "-threads",
        str(encode.threads),
        "-filter_threads",
        "2",
        "-movflags",
        "+faststart",
        "-t",
        f"{board.duration:.3f}",
        _safe(str(output)),
    ]
    return CompiledJob(args, script, text_files, timings)
