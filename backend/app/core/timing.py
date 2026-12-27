"""Lightweight timing on the monotonic clock (``time.perf_counter``) plus small statistics.

No global registry: timings travel with the evidence they describe (plan document, artifact
manifest) and the benchmark script aggregates them. Wall-clock time is never used for
durations, so NTP adjustments cannot produce negative or inflated measurements.
"""

import math
import statistics
import time


class Stopwatch:
    """Named laps in milliseconds: ``sw.lap("llm")`` records time since the previous lap."""

    def __init__(self) -> None:
        self._start = self._last = time.perf_counter()
        self.laps: dict[str, float] = {}

    def lap(self, name: str) -> float:
        now = time.perf_counter()
        ms = round((now - self._last) * 1000, 1)
        self.laps[name] = round(self.laps.get(name, 0.0) + ms, 1)
        self._last = now
        return ms

    def total_ms(self) -> float:
        return round((time.perf_counter() - self._start) * 1000, 1)

    def as_dict(self) -> dict[str, float]:
        return {**self.laps, "total": self.total_ms()}


def percentile(values: list[float], pct: float) -> float:
    """Nearest-rank percentile (no interpolation: honest for small samples)."""
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100 * len(ordered)))
    return ordered[rank - 1]


def summarize(samples: list[float], failures: int = 0) -> dict:
    """count / median / p95 / max / failure rate. p95 of fewer than 20 samples is reported but
    flagged, because it is then effectively the maximum."""
    n = len(samples)
    if n == 0:
        return {"count": 0, "failures": failures, "failure_rate": 1.0 if failures else 0.0}
    return {
        "count": n,
        "median": round(statistics.median(samples), 1),
        "p95": round(percentile(samples, 95), 1),
        "max": round(max(samples), 1),
        "failures": failures,
        "failure_rate": round(failures / (n + failures), 3),
        "p95_reliable": n >= 20,
    }
