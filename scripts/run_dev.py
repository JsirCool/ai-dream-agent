from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from aidream.config import get_settings
from aidream.web import run


if __name__ == "__main__":
    run(get_settings())
