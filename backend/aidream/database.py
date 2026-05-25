from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from .config import project_root


def _sqlite_path(database_url: str) -> Path:
    if not database_url.startswith("sqlite:///"):
        raise RuntimeError("V1.0 local runtime supports sqlite:/// DATABASE_URL only")
    raw = database_url.removeprefix("sqlite:///")
    path = Path(raw)
    if not path.is_absolute():
        path = project_root() / path
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


class ClosingConnection(sqlite3.Connection):
    def __exit__(self, exc_type: object, exc_value: object, traceback: object) -> bool:
        result = super().__exit__(exc_type, exc_value, traceback)
        self.close()
        return result


def connect(database_url: str) -> sqlite3.Connection:
    conn = sqlite3.connect(_sqlite_path(database_url), factory=ClosingConnection)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def initialize_database(database_url: str) -> None:
    conn = connect(database_url)
    try:
        schema_path = project_root() / "backend" / "migrations" / "001_v1_schema.sql"
        conn.executescript(schema_path.read_text(encoding="utf-8"))
        _run_lightweight_migrations(conn)
        conn.commit()
    finally:
        conn.close()


def _column_exists(conn: sqlite3.Connection, table: str, column: str) -> bool:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return any(row["name"] == column for row in rows)


def _add_column_if_missing(conn: sqlite3.Connection, table: str, column: str, definition: str) -> None:
    if not _column_exists(conn, table, column):
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def _run_lightweight_migrations(conn: sqlite3.Connection) -> None:
    _add_column_if_missing(conn, "conversation_record", "context_sync_enabled", "INTEGER NOT NULL DEFAULT 1")
    _add_column_if_missing(conn, "conversation_record", "memory_capture_status", "TEXT NOT NULL DEFAULT 'legacy'")
    _add_column_if_missing(conn, "memory_item", "source_conversation_id", "TEXT NOT NULL DEFAULT ''")
    _add_column_if_missing(conn, "memory_item", "source_message_id", "TEXT NOT NULL DEFAULT ''")
    _add_column_if_missing(conn, "memory_item", "source_trace_id", "TEXT NOT NULL DEFAULT ''")
    _add_column_if_missing(conn, "model_provider", "wire_api", "TEXT NOT NULL DEFAULT 'chat_completions'")
    _add_column_if_missing(conn, "model_provider", "reasoning_effort", "TEXT NOT NULL DEFAULT 'medium'")
    _add_column_if_missing(conn, "model_provider", "disable_response_storage", "INTEGER NOT NULL DEFAULT 0")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_memory_item_source_conversation ON memory_item(source_conversation_id)"
    )
    conn.execute(
        """
        UPDATE conversation_record
        SET memory_capture_status = 'legacy'
        WHERE memory_capture_status = 'captured'
          AND conversation_id NOT IN (
            SELECT source_conversation_id FROM memory_item WHERE source_conversation_id <> ''
          )
        """
    )


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {key: row[key] for key in row.keys()}


def rows_to_dicts(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [row_to_dict(row) or {} for row in rows]
