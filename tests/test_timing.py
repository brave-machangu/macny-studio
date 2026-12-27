import time

from app.core.timing import Stopwatch, percentile, summarize


def test_stopwatch_laps_are_monotonic_and_accumulate():
    sw = Stopwatch()
    time.sleep(0.01)
    sw.lap("a")
    sw.lap("b")
    sw.lap("a")
    d = sw.as_dict()
    assert d["a"] >= 10 and d["b"] >= 0 and d["total"] >= d["a"] + d["b"] - 0.2


def test_nearest_rank_percentile_and_summary():
    values = list(range(1, 101))
    assert percentile(values, 95) == 95 and percentile([7.0], 95) == 7.0
    s = summarize([10.0, 20.0, 30.0], failures=1)
    assert s == {
        "count": 3,
        "median": 20.0,
        "p95": 30.0,
        "max": 30.0,
        "failures": 1,
        "failure_rate": 0.25,
        "p95_reliable": False,
    }
    assert summarize([], failures=2)["failure_rate"] == 1.0
