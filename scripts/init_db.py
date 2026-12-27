"""Initialise the database and agent registry (idempotent). Usage: python -m scripts.init_db"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.config import Settings  # noqa: E402
from app.core.eventlog import verify_chain  # noqa: E402
from app.main import initialize  # noqa: E402


def main() -> None:
    _, factory, _ = initialize(Settings())
    with factory() as session:
        report = verify_chain(session)
    print(f"Registry ready. Events: {report.count}, chain ok: {report.ok}")
    print(f"Head hash (record this as an external anchor): {report.head_hash}")


if __name__ == "__main__":
    main()
