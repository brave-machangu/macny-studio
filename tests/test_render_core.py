"""Renderer building blocks: timing, text handling, escaping and FFmpeg graph safety."""

import re
from pathlib import Path

import pytest

from app.render.compiler import CompileError, EncodeSettings, compile_storyboard
from app.render.fonts import metrics
from app.render.ir import Background, ImageLayer, Scene, Storyboard, TextLayer
from app.render.text import TextFitError, check_glyphs, clean_line, contrast, fit, text_box
from app.render.timeline import TimelineError, compute


def _board(durations, transition=0.5, texts=None, total=None):
    scenes = [
        Scene(
            index=i,
            beat="hook" if i == 0 else "brand",
            duration=d,
            background=Background("solid", ("#112233",)),
            texts=texts or [TextLayer("Hello", "sans_bold", 40, "#FFFFFF", 100)],
        )
        for i, d in enumerate(durations)
    ]
    return Storyboard(360, 640, 30, total or sum(durations), transition, scenes, "t")


def test_timeline_overlaps_keep_total_equal_to_campaign_duration():
    timings = compute(_board([2.5, 2.4, 2.4, 2.3, 2.4, 3.0], transition=0.5))
    assert timings[0].start == 0 and timings[-1].end == pytest.approx(15.0)
    # Every scene but the last is extended by the transition so the overlaps cost no time.
    assert sum(t.clip_length for t in timings) - 0.5 * 5 == pytest.approx(15.0)
    for prev, cur in zip(timings, timings[1:], strict=False):
        assert cur.xfade_offset == pytest.approx(cur.start)
        assert prev.end == pytest.approx(cur.start)


def test_timeline_stable_windows_avoid_transitions_and_animation():
    for t in compute(_board([2.5, 2.4, 2.4, 2.3, 2.4, 3.0])):
        assert t.stable_end - t.stable_start >= 0.7
        assert t.start <= t.stable_start < t.sample_timestamp < t.stable_end <= t.end


def test_timeline_rejects_bad_sums_and_too_short_scenes():
    with pytest.raises(TimelineError):
        compute(_board([5, 5, 4], total=15))
    with pytest.raises(TimelineError):
        compute(_board([1.0, 14.0]))


def test_text_cleaning_and_glyph_checks():
    assert clean_line("Café 30% OFF") == "Café 30% OFF"  # NFC normalised
    with pytest.raises(TextFitError):
        clean_line("bad\x07bell")
    check_glyphs("€£$%'–·é", "sans_bold")
    with pytest.raises(TextFitError):
        check_glyphs("漢字", "sans_bold")


def test_fit_wraps_and_shrinks_within_width():
    f = fit("New season at Macny Fashion", "serif_bold", 600, 90, 40, 3)
    assert len(f.lines) <= 3 and f.size <= 90
    assert all(metrics("serif_bold").text_width(line, f.size) <= 600 for line in f.lines)
    with pytest.raises(TextFitError):
        fit("Supercalifragilisticexpialidocious", "sans_bold", 100, 40, 38, 1)


def test_contrast_matches_wcag_reference_values():
    assert contrast("#000000", "#FFFFFF") == pytest.approx(21.0, abs=0.01)
    assert contrast("#FFF4E6", "#1D3557") == pytest.approx(11.38, abs=0.05)


def test_text_box_centres_when_x_is_none():
    x, y, w, h = text_box("30% OFF", "sans_bold", 100, None, 50, 720)
    assert x == (720 - w) // 2 and y == 50 and h == 120


@pytest.mark.parametrize(
    "text",
    ["Don't miss it", "30% OFF", "Now $35 · €12 · £9", "Café: 8–10 Jan", "a\\b {c} [d] ;e,f"],
)
def test_text_goes_to_files_never_into_the_filter_graph(tmp_path: Path, text: str):
    board = _board([7.5, 7.5], texts=[TextLayer(text, "sans_bold", 30, "#FFFFFF", 100)])
    job = compile_storyboard(board, tmp_path, tmp_path / "out.mp4", EncodeSettings())
    assert text in job.text_files.values()
    assert "expansion=none" in job.filter_script
    assert text not in job.filter_script  # exact bytes are only in the controlled text file
    assert all(isinstance(a, str) for a in job.args)  # argv list, no shell


def test_unsafe_paths_are_refused(tmp_path: Path):
    bad = tmp_path / "we:ird[dir]"
    bad.mkdir()
    with pytest.raises(CompileError):
        compile_storyboard(_board([7.5, 7.5]), bad, bad / "out.mp4", EncodeSettings())
    scene = _board([7.5, 7.5])
    scene.scenes[0].images.append(ImageLayer("/tmp/x,y.png", "a", 0, 0, 10, 10))
    with pytest.raises(CompileError):
        compile_storyboard(scene, tmp_path, tmp_path / "out.mp4", EncodeSettings())


def test_encoder_settings_are_h264_yuv420p_faststart(tmp_path: Path):
    job = compile_storyboard(_board([7.5, 7.5]), tmp_path, tmp_path / "o.mp4", EncodeSettings())
    argv = " ".join(job.args)
    for flag in ("-c:v libx264", "-pix_fmt yuv420p", "-movflags +faststart", "-r 30"):
        assert flag in argv or flag.replace("-r 30", "fps=30") in job.filter_script
    assert re.search(r"-t 15(\.0+)?\b", argv)
