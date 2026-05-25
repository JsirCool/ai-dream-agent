from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from aidream.config import get_settings
from aidream.database import initialize_database


def main() -> None:
    settings = get_settings()
    initialize_database(settings.database_url)
    print(f"Migration completed: {settings.database_url}")


if __name__ == "__main__":
    main()
