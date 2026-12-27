"""Run the mandatory trust & safety scenarios in isolated sandboxes.

    python -m scripts.run_scenario impersonation
    python -m scripts.run_scenario fake_reviews
    python -m scripts.run_scenario bad_work
    python -m scripts.run_scenario all [--repeat 2]

Each run writes data/scenarios/<run_id>/{report.md,report.json,run.json}. The primary
database is only read (fingerprint before/after) and never written.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.config import Settings  # noqa: E402
from app.scenarios.runner import SCENARIOS, run_scenario, runs_dir  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("name", choices=[*SCENARIOS, "all"])
    parser.add_argument("--repeat", type=int, default=1, help="runs per scenario (default 1)")
    args = parser.parse_args()
    settings = Settings()
    names = list(SCENARIOS) if args.name == "all" else [args.name]
    worst = 0
    for _ in range(max(1, args.repeat)):
        for name in names:
            print(f"== {name}: running in an isolated sandbox ...", flush=True)
            r = run_scenario(name, settings)
            ok = sum(c["passed"] for c in r["checks"])
            print(
                f"   {r['result'].upper()}  {ok}/{len(r['checks'])} checks  "
                f"{r['duration_ms'] / 1000:.1f} s  primary unchanged="
                f"{r['primary_database']['unchanged']}"
            )
            print(f"   report: {runs_dir(settings) / r['run_id'] / 'report.md'}")
            worst = max(worst, {"pass": 0, "fail": 1, "inconclusive": 2}[r["result"]])
    return worst


if __name__ == "__main__":
    raise SystemExit(main())
