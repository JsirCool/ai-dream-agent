from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _load_dotenv(project_root: Path) -> None:
    env_path = project_root / ".env"
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    app_env: str
    host: str
    port: int
    database_url: str
    use_llm_stub: bool
    llm_base_url: str
    llm_api_key: str
    llm_model: str
    llm_timeout_seconds: int
    qdrant_url: str
    qdrant_collection: str

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    def validate(self) -> None:
        if self.is_production and self.use_llm_stub:
            raise RuntimeError("APP_ENV=production cannot run with USE_LLM_STUB=true")
        if not self.database_url:
            raise RuntimeError("DATABASE_URL is required")


def get_settings() -> Settings:
    _load_dotenv(project_root())
    settings = Settings(
        app_env=os.getenv("APP_ENV", "development").strip().lower(),
        host=os.getenv("HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "8765")),
        database_url=os.getenv("DATABASE_URL", "sqlite:///./data/aidream.sqlite3"),
        use_llm_stub=parse_bool(os.getenv("USE_LLM_STUB"), default=True),
        llm_base_url=os.getenv("LLM_BASE_URL", "https://api.openai.com/v1/chat/completions"),
        llm_api_key=os.getenv("LLM_API_KEY", ""),
        llm_model=os.getenv("LLM_MODEL", "gpt-4.1-mini"),
        llm_timeout_seconds=int(os.getenv("LLM_TIMEOUT_SECONDS", "300")),
        qdrant_url=os.getenv("QDRANT_URL", "").strip(),
        qdrant_collection=os.getenv("QDRANT_COLLECTION", "ai_dream_knowledge").strip(),
    )
    settings.validate()
    return settings
