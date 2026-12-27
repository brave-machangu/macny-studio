"""Timeline maths. Transitions overlap scenes, so every clip except the last is extended by the
transition length T. With xfade offsets O_k = S_k (scene k's nominal start) the exported length
is exactly the sum of scene durations, i.e. the campaign duration.

Scene k clip (local time 0 == global S_k):
  [0, T)            incoming transition (k > 0)
  [T, d_k)          scene fully visible; text animations finish early in this span
  [d_k, d_k + T)    outgoing transition (k < n-1)
"""

from dataclasses import dataclass

from app.render.ir import Storyboard

MIN_STABLE_SECONDS = 0.7
MIN_SCENE_SECONDS = 1.5


class TimelineError(ValueError):
    pass


@dataclass(frozen=True)
class SceneTiming:
    index: int
    start: float  # global nominal start S_k
    end: float  # global nominal end S_k + d_k
    clip_length: float
    xfade_offset: float | None  # for k > 0
    stable_start: float  # global
    stable_end: float  # global
    sample_timestamp: float  # global, midpoint of the stable window


def _anim_end(scene) -> float:
    ends = [t.delay + t.duration for t in scene.texts]
    ends += [b.delay + b.duration for b in scene.boxes + scene.overlay_boxes if b.anim != "none"]
    ends += [i.delay + i.duration for i in scene.images]
    return max(ends, default=0.0)


def compute(board: Storyboard) -> list[SceneTiming]:
    n = len(board.scenes)
    if n < 2:
        raise TimelineError("a storyboard needs at least two scenes")
    total = round(sum(s.duration for s in board.scenes), 3)
    if abs(total - board.duration) > 1e-6:
        raise TimelineError(f"scene durations sum to {total}s, expected {board.duration}s")
    tr = board.transition_seconds
    timings = []
    start = 0.0
    for k, scene in enumerate(board.scenes):
        d = scene.duration
        if d < MIN_SCENE_SECONDS:
            raise TimelineError(f"scene {k} is shorter than {MIN_SCENE_SECONDS}s")
        if tr * 3 > d:
            raise TimelineError(f"transition {tr}s too long for scene {k} ({d}s)")
        incoming = tr if k > 0 else 0.0
        stable_local_start = max(incoming, _anim_end(scene)) + 0.05
        stable_local_end = d - 0.05
        if stable_local_end - stable_local_start < MIN_STABLE_SECONDS:
            raise TimelineError(
                f"scene {k}: text is stable for only "
                f"{stable_local_end - stable_local_start:.2f}s (< {MIN_STABLE_SECONDS}s)"
            )
        timings.append(
            SceneTiming(
                index=k,
                start=round(start, 3),
                end=round(start + d, 3),
                clip_length=round(d + (tr if k < n - 1 else 0.0), 3),
                xfade_offset=round(start, 3) if k > 0 else None,
                stable_start=round(start + stable_local_start, 3),
                stable_end=round(start + stable_local_end, 3),
                sample_timestamp=round(start + (stable_local_start + stable_local_end) / 2, 3),
            )
        )
        start += d
    return timings
