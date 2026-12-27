"""Independent frame sampling for verification.

Positions come from the *approved plan* (scene durations) and the *actual* video duration,
never from the producer's manifest. Producers start each scene with an entrance transition and
animations, and the next transition begins exactly at the next scene's start, so the end of
each scene is the most stable point. Extra coverage frames are spread across the whole video
to catch claims shown outside the expected scenes.

Limitation (stated in every record): this inspects sampled frames, not every frame. A claim
flashed for less than the sampling interval between samples can be missed.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Sample:
    timestamp: float
    kind: str  # scene | coverage
    scene_index: int | None
    full: bool  # all OCR variants + region hints (scene end samples) or the light set


def scene_bounds(plan: dict) -> list[tuple[int, float, float]]:
    out, start = [], 0.0
    for sc in plan["scenes"]:
        d = float(sc["duration_seconds"])
        out.append((sc["index"], round(start, 3), round(start + d, 3)))
        start += d
    return out


def plan_samples(
    plan: dict,
    actual_duration: float,
    fps: float,
    *,
    per_scene: int = 2,
    coverage_interval: float = 1.0,
) -> list[Sample]:
    last = max(0.0, actual_duration - 1.0 / max(fps, 1.0))
    samples: list[Sample] = []
    for index, start, end in scene_bounds(plan):
        d = end - start
        positions = [(end - min(0.3, 0.15 * d), True)]  # most stable: just before next scene
        if per_scene >= 2:
            positions.append((start + 0.72 * d, False))
        for k in range(3, per_scene + 1):  # optional extra density
            positions.append((start + (0.5 + 0.1 * (k - 3)) * d, False))
        for t, full in positions:
            if t <= last:
                samples.append(Sample(round(t, 3), "scene", index, full))
    taken = [s.timestamp for s in samples]
    t = coverage_interval / 2
    while t <= last:
        if all(abs(t - x) > 0.4 for x in taken):
            samples.append(Sample(round(t, 3), "coverage", None, False))
        t += coverage_interval
    return sorted(samples, key=lambda s: s.timestamp)
