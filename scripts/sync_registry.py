"""Apply agent profile changes from registry/specs.py to the existing database.

Keeps ids, keys, owners, reputation and history. Usage: python -m scripts.sync_registry
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.config import Settings  # noqa: E402
from app.main import initialize  # noqa: E402
from app.registry.service import sync_registry  # noqa: E402


def main() -> None:
    settings = Settings()
    _, factory, keystore = initialize(settings)
    with factory() as session:
        report = sync_registry(session, keystore, settings.initial_reputation)
    print(f"Created: {report.created or 'none'}")
    for handle, fields in report.updated.items():
        print(f"Updated {handle}: {', '.join(fields)}")
    if not report.updated:
        print("Updated: none")


if __name__ == "__main__":
    main()
