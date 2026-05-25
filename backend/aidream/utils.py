from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:16]}"


def checksum_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def checksum_json(payload: Any) -> str:
    data = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return checksum_text(data)


def dumps(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def loads(raw: str | None, default: Any = None) -> Any:
    if raw is None or raw == "":
        return default
    return json.loads(raw)


def elapsed_ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip())


def split_text_blocks(text: str) -> list[str]:
    blocks = [normalize_text(part) for part in re.split(r"\n\s*\n|[。！？!?]\s*", text)]
    return [block for block in blocks if len(block) >= 8]
