"""Real FFmpeg renders (small frame + ultrafast preset to keep the suite quick)."""

import asyncio
import hashlib
import os
import shutil
from pathlib import Path

import pytest

from app.producers import lumen, nova, orbit
from app.render import ffmpeg
from app.render.compiler import EncodeSettings
from app.render.engine import render
from tests.render_helpers import make_ctx

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
FAST = EncodeSettings(preset="ultrafast", crf=28, threads=2)


async def _render(studio, tmp: Path, **ctx_kw):
    out = studio.build(make_ctx(size=(360, 640), **ctx_kw))
    outcome = await render(out.storyboard, tmp / "out.mp4", tmp / "work", encode=FAST)
    return out, outcome


@pytest.mark.parametrize("studio", [nova, lumen, orbit], ids=["nova", "lumen", "orbit"])
async def test_real_mp4_is_valid_h264_with_exact_duration(tmp_path: Path, studio):
    _, outcome = await _render(studio, tmp_path)
    p = await ffmpeg.probe(outcome.output)
    assert (p.codec, p.pix_fmt, p.width, p.height) == ("h264", "yuv420p", 360, 640)
    assert p.fps == pytest.approx(30.0)
    assert p.duration == pytest.approx(15.0, abs=1 / 30 + 0.01)
    assert p.frames == 450
    assert p.has_audio  # silent AAC track for player compatibility
    assert await ffmpeg.is_faststart(outcome.output)


async def test_landscape_render_for_a_studio_that_supports_it(tmp_path: Path):
    out = lumen.build(make_ctx(video_format="16:9", size=(640, 360)))
    outcome = await render(out.storyboard, tmp_path / "o.mp4", tmp_path / "w", encode=FAST)
    p = await ffmpeg.probe(outcome.output)
    assert (p.width, p.height) == (640, 360)


async def test_stable_frames_are_extracted_per_scene(tmp_path: Path):
    out, outcome = await _render(nova, tmp_path)
    timings = outcome.compiled.timings
    frames = await ffmpeg.extract_frames(
        outcome.output, [t.sample_timestamp for t in timings], tmp_path / "frames"
    )
    assert len(frames) == len(out.storyboard.scenes)
    digests = {hashlib.sha256(f.read_bytes()).hexdigest() for f in frames}
    assert len(digests) == len(frames)  # each sample shows a different scene
    p = await ffmpeg.probe(frames[0])
    assert (p.width, p.height) == (360, 640)
    # The stable window really is stable: two frames inside it are identical apart from the
    # slowly drifting gradient, i.e. no text is still moving.
    t = timings[2]
    a, b = await ffmpeg.extract_frames(
        outcome.output, [t.stable_start + 0.05, t.stable_end - 0.05], tmp_path / "stable"
    )
    assert abs(a.stat().st_size - b.stat().st_size) / a.stat().st_size < 0.05


async def test_cancellation_kills_ffmpeg_and_raises(tmp_path: Path):
    out = nova.build(make_ctx(size=(720, 1280)))
    cancel, handle = asyncio.Event(), ffmpeg.ProcessHandle()
    task = asyncio.create_task(
        render(
            out.storyboard,
            tmp_path / "o.mp4",
            tmp_path / "w",
            encode=EncodeSettings(preset="slow"),
            cancel=cancel,
            handle=handle,
        )
    )
    for _ in range(100):
        if handle.process is not None:
            break
        await asyncio.sleep(0.02)
    pid = handle.process.pid
    await asyncio.sleep(0.3)
    cancel.set()
    with pytest.raises(ffmpeg.ProcessCancelled):
        await task
    with pytest.raises(ProcessLookupError):
        os.killpg(pid, 0)  # the whole process group is gone: no orphans


async def test_ffmpeg_failure_is_reported_not_hidden(tmp_path: Path):
    out = orbit.build(make_ctx(size=(360, 640)))
    with pytest.raises(ffmpeg.ProcessFailed) as err:
        await render(
            out.storyboard, tmp_path / "o.mp4", tmp_path / "w", encode=FAST, ffmpeg_bin="/bin/false"
        )
    assert err.value.code == 1
    assert not (tmp_path / "o.mp4").exists()
