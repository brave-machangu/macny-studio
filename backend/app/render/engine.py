"""Render a Storyboard to MP4: write controlled text files + filter script, run FFmpeg."""

import asyncio
import time
from dataclasses import dataclass
from pathlib import Path

from app.render import ffmpeg
from app.render.compiler import CompiledJob, EncodeSettings, compile_storyboard
from app.render.ir import Storyboard


@dataclass(frozen=True)
class RenderOutcome:
    compiled: CompiledJob
    render_ms: int
    output: Path


async def render(
    board: Storyboard,
    output: Path,
    workdir: Path,
    *,
    encode: EncodeSettings,
    ffmpeg_bin: str = "ffmpeg",
    cancel: asyncio.Event | None = None,
    handle: ffmpeg.ProcessHandle | None = None,
    timeout: float = 600.0,
) -> RenderOutcome:
    workdir.mkdir(parents=True, exist_ok=True)
    compiled = compile_storyboard(board, workdir, output, encode)
    for path, content in compiled.text_files.items():
        Path(path).write_text(content, encoding="utf-8")
    (workdir / "filter.txt").write_text(compiled.filter_script, encoding="utf-8")
    started = time.perf_counter()
    await ffmpeg.run([ffmpeg_bin, *compiled.args], cancel=cancel, handle=handle, timeout=timeout)
    return RenderOutcome(compiled, int((time.perf_counter() - started) * 1000), output)
