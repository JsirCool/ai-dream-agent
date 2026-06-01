from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from .config import project_root


def _sqlite_path(database_url: str) -> Path:
    if not database_url.startswith("sqlite:///"):
        raise RuntimeError("V1.0 local runtime supports sqlite:/// DATABASE_URL only")
    raw = database_url[len("sqlite:///") :]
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
    _add_column_if_missing(conn, "conversation_record", "scope_type", "TEXT NOT NULL DEFAULT 'global'")
    _add_column_if_missing(conn, "conversation_record", "tree_id", "TEXT NOT NULL DEFAULT ''")
    _add_column_if_missing(conn, "conversation_record", "branch_id", "TEXT NOT NULL DEFAULT ''")
    _add_column_if_missing(conn, "conversation_record", "node_id", "TEXT NOT NULL DEFAULT ''")
    _add_column_if_missing(conn, "memory_item", "source_conversation_id", "TEXT NOT NULL DEFAULT ''")
    _add_column_if_missing(conn, "memory_item", "source_message_id", "TEXT NOT NULL DEFAULT ''")
    _add_column_if_missing(conn, "memory_item", "source_trace_id", "TEXT NOT NULL DEFAULT ''")
    _add_column_if_missing(conn, "memory_item", "scope_type", "TEXT NOT NULL DEFAULT 'global'")
    _add_column_if_missing(conn, "memory_item", "tree_id", "TEXT NOT NULL DEFAULT ''")
    _add_column_if_missing(conn, "memory_item", "branch_id", "TEXT NOT NULL DEFAULT ''")
    _add_column_if_missing(conn, "memory_item", "node_id", "TEXT NOT NULL DEFAULT ''")
    _add_column_if_missing(conn, "memory_item", "inheritance_mode", "TEXT NOT NULL DEFAULT 'inherit'")
    _add_column_if_missing(conn, "memory_item", "visibility_json", "TEXT NOT NULL DEFAULT '{}'")
    _add_column_if_missing(conn, "model_provider", "wire_api", "TEXT NOT NULL DEFAULT 'chat_completions'")
    _add_column_if_missing(conn, "model_provider", "reasoning_effort", "TEXT NOT NULL DEFAULT 'medium'")
    _add_column_if_missing(conn, "model_provider", "disable_response_storage", "INTEGER NOT NULL DEFAULT 0")
    _add_column_if_missing(conn, "life_branch", "branch_role", "TEXT NOT NULL DEFAULT 'simulation'")
    _add_column_if_missing(conn, "life_branch", "is_trainable", "INTEGER NOT NULL DEFAULT 0")
    _add_column_if_missing(conn, "life_node", "node_type", "TEXT NOT NULL DEFAULT 'stage'")
    _add_column_if_missing(conn, "life_node", "stage_biography", "TEXT NOT NULL DEFAULT ''")
    _add_column_if_missing(conn, "life_node", "future_status", "TEXT NOT NULL DEFAULT 'complete'")
    _add_column_if_missing(conn, "life_node", "layout_json", "TEXT NOT NULL DEFAULT '{}'")
    _add_column_if_missing(conn, "knowledge_pack", "template_id", "TEXT NOT NULL DEFAULT ''")
    _add_column_if_missing(conn, "knowledge_pack", "manifest_json", "TEXT NOT NULL DEFAULT '{}'")
    _add_column_if_missing(conn, "knowledge_chunk", "required_mastery_tier", "INTEGER NOT NULL DEFAULT 25")
    _add_column_if_missing(conn, "knowledge_chunk", "topic_tags_json", "TEXT NOT NULL DEFAULT '[]'")
    _add_column_if_missing(conn, "knowledge_chunk", "source_trust_level", "TEXT NOT NULL DEFAULT 'medium'")
    _add_column_if_missing(conn, "knowledge_pack_binding", "unlocked_by_event_id", "TEXT NOT NULL DEFAULT ''")
    _add_column_if_missing(conn, "knowledge_pack_binding", "unlock_reason", "TEXT NOT NULL DEFAULT ''")
    _add_column_if_missing(conn, "knowledge_pack_binding", "mastery_tier", "INTEGER NOT NULL DEFAULT 25")
    _add_column_if_missing(conn, "knowledge_pack_binding", "mastery_reason", "TEXT NOT NULL DEFAULT ''")
    _add_column_if_missing(conn, "knowledge_pack_binding", "binding_source", "TEXT NOT NULL DEFAULT 'auto_unlock'")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_memory_item_source_conversation ON memory_item(source_conversation_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_conversation_life_scope ON conversation_record(tree_id, branch_id, node_id)"
    )
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS life_event (
          event_id TEXT PRIMARY KEY,
          tree_id TEXT NOT NULL,
          branch_id TEXT NOT NULL,
          node_id TEXT NOT NULL,
          event_order INTEGER NOT NULL DEFAULT 0,
          age_years INTEGER NOT NULL DEFAULT 0,
          title TEXT NOT NULL,
          summary TEXT NOT NULL DEFAULT '',
          detail TEXT NOT NULL DEFAULT '',
          event_type TEXT NOT NULL DEFAULT 'life',
          source_type TEXT NOT NULL DEFAULT 'ai',
          source_ref TEXT NOT NULL DEFAULT '',
          impact_json TEXT NOT NULL DEFAULT '{}',
          skill_delta_json TEXT NOT NULL DEFAULT '{}',
          is_intervention INTEGER NOT NULL DEFAULT 0,
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL,
          UNIQUE (node_id, event_order),
          FOREIGN KEY (tree_id) REFERENCES life_tree(tree_id) ON DELETE CASCADE,
          FOREIGN KEY (branch_id) REFERENCES life_branch(branch_id) ON DELETE CASCADE,
          FOREIGN KEY (node_id) REFERENCES life_node(node_id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_life_event_node_order ON life_event(node_id, event_order);
        CREATE INDEX IF NOT EXISTS idx_life_event_branch_age ON life_event(branch_id, age_years, event_type);
        """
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
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS capability_exploration_task (
          task_id TEXT PRIMARY KEY,
          version_id TEXT NOT NULL,
          tree_id TEXT NOT NULL,
          branch_id TEXT NOT NULL,
          node_id TEXT NOT NULL DEFAULT '',
          branch_role TEXT NOT NULL DEFAULT '',
          direction_key TEXT NOT NULL,
          direction_label TEXT NOT NULL,
          trigger_source TEXT NOT NULL DEFAULT 'manual',
          trigger_ref TEXT NOT NULL DEFAULT '',
          trigger_text TEXT NOT NULL DEFAULT '',
          search_plan_json TEXT NOT NULL DEFAULT '{}',
          status TEXT NOT NULL DEFAULT 'pending',
          status_reason TEXT NOT NULL DEFAULT '',
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL,
          FOREIGN KEY (tree_id) REFERENCES life_tree(tree_id) ON DELETE CASCADE,
          FOREIGN KEY (branch_id) REFERENCES life_branch(branch_id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_capability_task_scope
        ON capability_exploration_task(version_id, tree_id, branch_id, node_id);

        CREATE INDEX IF NOT EXISTS idx_capability_task_direction
        ON capability_exploration_task(direction_key, status);

        CREATE TABLE IF NOT EXISTS capability_source_candidate (
          candidate_id TEXT PRIMARY KEY,
          task_id TEXT NOT NULL,
          source_kind TEXT NOT NULL,
          platform TEXT NOT NULL,
          title TEXT NOT NULL,
          source_url TEXT NOT NULL DEFAULT '',
          license_text TEXT NOT NULL DEFAULT '',
          risk_level TEXT NOT NULL DEFAULT 'medium',
          summary TEXT NOT NULL DEFAULT '',
          content TEXT NOT NULL DEFAULT '',
          metadata_json TEXT NOT NULL DEFAULT '{}',
          download_status TEXT NOT NULL DEFAULT 'metadata_only',
          check_status TEXT NOT NULL DEFAULT 'pending',
          apply_status TEXT NOT NULL DEFAULT 'pending',
          score REAL NOT NULL DEFAULT 0,
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL,
          FOREIGN KEY (task_id) REFERENCES capability_exploration_task(task_id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_capability_candidate_task
        ON capability_source_candidate(task_id, apply_status, check_status);

        CREATE TABLE IF NOT EXISTS capability_application (
          application_id TEXT PRIMARY KEY,
          candidate_id TEXT NOT NULL,
          task_id TEXT NOT NULL,
          version_id TEXT NOT NULL,
          tree_id TEXT NOT NULL,
          branch_id TEXT NOT NULL,
          node_id TEXT NOT NULL DEFAULT '',
          direction_key TEXT NOT NULL,
          target_type TEXT NOT NULL,
          target_id TEXT NOT NULL,
          effect_type TEXT NOT NULL DEFAULT 'branch_knowledge',
          is_callable INTEGER NOT NULL DEFAULT 0,
          apply_status TEXT NOT NULL DEFAULT 'applied',
          apply_report_json TEXT NOT NULL DEFAULT '{}',
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL,
          FOREIGN KEY (candidate_id) REFERENCES capability_source_candidate(candidate_id) ON DELETE CASCADE,
          FOREIGN KEY (task_id) REFERENCES capability_exploration_task(task_id) ON DELETE CASCADE,
          FOREIGN KEY (tree_id) REFERENCES life_tree(tree_id) ON DELETE CASCADE,
          FOREIGN KEY (branch_id) REFERENCES life_branch(branch_id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_capability_application_scope
        ON capability_application(version_id, tree_id, branch_id, node_id, direction_key);
        """
    )


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {key: row[key] for key in row.keys()}


def rows_to_dicts(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [row_to_dict(row) or {} for row in rows]
