from __future__ import annotations

import re
import sqlite3
import time
import json
import os
import threading
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

try:
    from zoneinfo import ZoneInfo
except ModuleNotFoundError:
    def ZoneInfo(name: str) -> timezone:
        if name in {"UTC", "Etc/UTC"}:
            return timezone.utc
        if name == "Asia/Hong_Kong":
            return timezone(timedelta(hours=8), name)
        raise RuntimeError(f"Unsupported timezone without zoneinfo: {name}")

from .config import project_root
from .database import connect, row_to_dict, rows_to_dicts
from .model_client import ModelClient, OpenAIChatConfig, OpenAICompatibleClient
from .safety import classify_safety, enforce_high_risk_boundary
from .skill_content import GenerationSkillService, SkillContentService
from .utils import (
    checksum_json,
    checksum_text,
    dumps,
    elapsed_ms,
    loads,
    new_id,
    normalize_text,
    now_iso,
    split_text_blocks,
)


class ServiceError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def require_fields(payload: dict[str, Any], fields: list[str]) -> None:
    missing = [field for field in fields if not str(payload.get(field, "")).strip()]
    if missing:
        raise ServiceError(400, "missing_fields", f"Missing required fields: {', '.join(missing)}")


DEFAULT_MODEL_PROVIDERS: dict[str, dict[str, str]] = {
    "openai": {
        "provider_id": "openai",
        "provider_type": "openai",
        "display_name": "OpenAI",
        "base_url": "https://api.openai.com/v1/chat/completions",
        "model": "gpt-4.1-mini",
    },
    "deepseek": {
        "provider_id": "deepseek",
        "provider_type": "deepseek",
        "display_name": "DeepSeek",
        "base_url": "https://api.deepseek.com/chat/completions",
        "model": "deepseek-v4-pro",
    },
    "doubao": {
        "provider_id": "doubao",
        "provider_type": "doubao",
        "display_name": "豆包",
        "base_url": "https://ark.cn-beijing.volces.com/api/v3/chat/completions",
        "model": "",
    },
    "custom": {
        "provider_id": "custom",
        "provider_type": "custom",
        "display_name": "自定义",
        "base_url": "",
        "model": "",
    },
}

PERSONA_STYLE_SKILL_KEY = "persona_style_extraction"
CONVERSATION_STYLE_SKILL_KEY = "persona_context_reply"
DREAM_MEMORY_ORGANIZATION_SKILL_KEY = "dream_memory_organization"
DREAM_PERSONA_JUDGE_SKILL_KEY = "dream_persona_correction_judge"
DREAM_SKILL_CANDIDATE_SKILL_KEY = "dream_skill_candidate_generator"
DISTILLATION_ACTIVE_STATUSES = {"queued", "extracting", "synthesizing"}
_DISTILLATION_WORKERS: set[str] = set()
_DISTILLATION_WORKERS_LOCK = threading.Lock()
DREAM_TIMEZONE = ZoneInfo("Asia/Hong_Kong")
_DREAM_SCHEDULER_LOCK = threading.Lock()
_DREAM_SCHEDULER_STARTED = False
_CHAT_TRACE_LOG_LOCK = threading.Lock()
_DREAM_TRACE_LOG_LOCK = threading.Lock()


def _chat_trace_log_path() -> Path:
    configured_dir = os.getenv("CHAT_TRACE_LOG_DIR", "").strip()
    log_dir = Path(configured_dir) if configured_dir else project_root() / "data" / "logs" / "chat"
    if not log_dir.is_absolute():
        log_dir = project_root() / log_dir
    log_dir.mkdir(parents=True, exist_ok=True)
    return log_dir / f"agent-chat-trace-{datetime.now(DREAM_TIMEZONE).strftime('%Y-%m-%d')}.jsonl"


def _append_chat_trace_log(payload: dict[str, Any]) -> None:
    try:
        entry = dict(payload)
        entry["logged_at"] = datetime.now(DREAM_TIMEZONE).isoformat(timespec="seconds")
        line = json.dumps(entry, ensure_ascii=False, default=str)
        log_path = _chat_trace_log_path()
        with _CHAT_TRACE_LOG_LOCK:
            with log_path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
    except Exception:
        pass


def _dream_trace_log_path() -> Path:
    configured_dir = os.getenv("DREAM_TRACE_LOG_DIR", "").strip()
    log_dir = Path(configured_dir) if configured_dir else project_root() / "data" / "logs" / "dream"
    if not log_dir.is_absolute():
        log_dir = project_root() / log_dir
    log_dir.mkdir(parents=True, exist_ok=True)
    return log_dir / f"agent-dream-trace-{datetime.now(DREAM_TIMEZONE).strftime('%Y-%m-%d')}.jsonl"


def _append_dream_trace_log(payload: dict[str, Any]) -> None:
    try:
        entry = dict(payload)
        entry["logged_at"] = datetime.now(DREAM_TIMEZONE).isoformat(timespec="seconds")
        line = json.dumps(entry, ensure_ascii=False, default=str)
        log_path = _dream_trace_log_path()
        with _DREAM_TRACE_LOG_LOCK:
            with log_path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
    except Exception:
        pass


def _mask_key(api_key: str) -> str:
    if not api_key:
        return ""
    return f"****{api_key[-4:]}" if len(api_key) >= 4 else "****"


class ModelProviderService:
    def __init__(self, database_url: str, timeout_seconds: int = 20) -> None:
        self.database_url = database_url
        self.timeout_seconds = timeout_seconds

    def list_providers(self) -> dict[str, Any]:
        stored = {item["provider_id"]: item for item in self._list_stored()}
        providers = []
        for provider_id, defaults in DEFAULT_MODEL_PROVIDERS.items():
            item = dict(defaults)
            if provider_id in stored:
                item.update(stored[provider_id])
            providers.append(self._public_provider(item))
        for provider_id, item in stored.items():
            if provider_id not in DEFAULT_MODEL_PROVIDERS:
                providers.append(self._public_provider(item))
        active = next((item for item in providers if item["is_active"]), None)
        return {"providers": providers, "active_provider": active}

    def save_provider(self, payload: dict[str, Any]) -> dict[str, Any]:
        require_fields(payload, ["provider_type", "display_name"])
        provider_type = str(payload["provider_type"]).strip()
        provider_id = str(payload.get("provider_id") or provider_type).strip()
        if not provider_id:
            raise ServiceError(400, "missing_fields", "Missing required fields: provider_id")
        defaults = DEFAULT_MODEL_PROVIDERS.get(provider_type, {})
        existing = self._get_raw(provider_id)
        api_key = str(payload.get("api_key", "")).strip()
        if not api_key and existing:
            api_key = existing.get("api_key", "")
        base_url = str(payload.get("base_url", existing.get("base_url", "") if existing else defaults.get("base_url", ""))).strip()
        model = str(payload.get("model", existing.get("model", "") if existing else defaults.get("model", ""))).strip()
        wire_api = str(
            payload.get("wire_api", existing.get("wire_api", "chat_completions") if existing else "chat_completions")
        ).strip()
        if wire_api not in {"chat_completions", "responses"}:
            raise ServiceError(400, "invalid_wire_api", "API 类型仅支持 chat_completions 或 responses")
        reasoning_effort = str(
            payload.get(
                "reasoning_effort",
                existing.get("reasoning_effort", "medium") if existing else "medium",
            )
        ).strip()
        if reasoning_effort not in {"none", "low", "medium", "high", "xhigh"}:
            raise ServiceError(400, "invalid_reasoning_effort", "推理强度仅支持 none/low/medium/high/xhigh")
        disable_response_storage = bool(payload.get(
            "disable_response_storage",
            existing.get("disable_response_storage", 0) if existing else 0,
        ))
        now = now_iso()
        with connect(self.database_url) as conn:
            conn.execute(
                """
                INSERT INTO model_provider (
                  provider_id, provider_type, display_name, base_url, api_key, model,
                  wire_api, reasoning_effort, disable_response_storage,
                  is_active, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(provider_id) DO UPDATE SET
                  provider_type = excluded.provider_type,
                  display_name = excluded.display_name,
                  base_url = excluded.base_url,
                  api_key = excluded.api_key,
                  model = excluded.model,
                  wire_api = excluded.wire_api,
                  reasoning_effort = excluded.reasoning_effort,
                  disable_response_storage = excluded.disable_response_storage,
                  updated_at = excluded.updated_at
                """,
                (
                    provider_id,
                    provider_type,
                    str(payload["display_name"]).strip(),
                    base_url,
                    api_key,
                    model,
                    wire_api,
                    reasoning_effort,
                    int(disable_response_storage),
                    int(existing.get("is_active", 0)) if existing else 0,
                    now,
                    now,
                ),
            )
            conn.commit()
        return self._public_provider(self._get_raw(provider_id) or {})

    def activate_provider(self, provider_id: str) -> dict[str, Any]:
        provider = self._get_raw(provider_id)
        if not provider:
            raise ServiceError(404, "provider_not_found", "模型配置不存在")
        if not provider.get("api_key") or not provider.get("base_url") or not provider.get("model"):
            raise ServiceError(422, "provider_incomplete", "请先填写 API Key、Base URL 和模型名称")
        now = now_iso()
        with connect(self.database_url) as conn:
            conn.execute("UPDATE model_provider SET is_active = 0, updated_at = ?", (now,))
            conn.execute(
                "UPDATE model_provider SET is_active = 1, updated_at = ? WHERE provider_id = ?",
                (now, provider_id),
            )
            conn.commit()
        return self._public_provider(self._get_raw(provider_id) or {})

    def clear_provider(self, provider_id: str) -> dict[str, Any]:
        if not self._get_raw(provider_id):
            raise ServiceError(404, "provider_not_found", "模型配置不存在")
        now = now_iso()
        with connect(self.database_url) as conn:
            conn.execute(
                "UPDATE model_provider SET api_key = '', is_active = 0, updated_at = ? WHERE provider_id = ?",
                (now, provider_id),
            )
            conn.commit()
        return self._public_provider(self._get_raw(provider_id) or {})

    def test_provider(self, provider_id: str) -> dict[str, Any]:
        provider = self._get_raw(provider_id)
        if not provider:
            raise ServiceError(404, "provider_not_found", "模型配置不存在")
        client = self.client_for_provider(provider)
        try:
            result = client.complete(
                [
                    {"role": "system", "content": "你正在测试大模型连接。"},
                    {"role": "user", "content": "请只回复：连接成功"},
                ],
                classify_safety("连接测试"),
            )
        except Exception as exc:
            raise ServiceError(502, "model_test_failed", f"连接失败：{exc}") from exc
        return {
            "ok": True,
            "message": "连接成功",
            "provider": self._public_provider(provider),
            "model": result.model,
            "latency_ms": result.latency_ms,
        }

    def active_provider(self) -> dict[str, Any] | None:
        with connect(self.database_url) as conn:
            row = conn.execute(
                "SELECT * FROM model_provider WHERE is_active = 1 AND api_key <> '' ORDER BY updated_at DESC LIMIT 1"
            ).fetchone()
        return row_to_dict(row)

    def active_client(self) -> OpenAICompatibleClient | None:
        provider = self.active_provider()
        if not provider:
            return None
        return self.client_for_provider(provider)

    def client_for_provider(self, provider: dict[str, Any]) -> OpenAICompatibleClient:
        return OpenAICompatibleClient(
            OpenAIChatConfig(
                provider=provider.get("provider_type") or provider.get("display_name") or "openai_compatible",
                model=provider.get("model", ""),
                base_url=provider.get("base_url", ""),
                api_key=provider.get("api_key", ""),
                timeout_seconds=self.timeout_seconds,
                wire_api=provider.get("wire_api", "chat_completions") or "chat_completions",
                reasoning_effort=provider.get("reasoning_effort", "medium") or "medium",
                disable_response_storage=bool(provider.get("disable_response_storage", 0)),
            )
        )

    def _list_stored(self) -> list[dict[str, Any]]:
        with connect(self.database_url) as conn:
            rows = conn.execute("SELECT * FROM model_provider ORDER BY provider_type ASC, created_at ASC").fetchall()
        return rows_to_dicts(rows)

    def _get_raw(self, provider_id: str) -> dict[str, Any] | None:
        with connect(self.database_url) as conn:
            row = conn.execute("SELECT * FROM model_provider WHERE provider_id = ?", (provider_id,)).fetchone()
        return row_to_dict(row)

    def _public_provider(self, provider: dict[str, Any]) -> dict[str, Any]:
        api_key = provider.get("api_key", "")
        return {
            "provider_id": provider.get("provider_id", ""),
            "provider_type": provider.get("provider_type", ""),
            "display_name": provider.get("display_name", ""),
            "base_url": provider.get("base_url", ""),
            "model": provider.get("model", ""),
            "wire_api": provider.get("wire_api", "chat_completions"),
            "reasoning_effort": provider.get("reasoning_effort", "medium"),
            "disable_response_storage": bool(provider.get("disable_response_storage", 0)),
            "configured": bool(api_key),
            "masked_key": _mask_key(api_key),
            "is_active": bool(provider.get("is_active", 0)),
            "created_at": provider.get("created_at", ""),
            "updated_at": provider.get("updated_at", ""),
        }


class VersionService:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def create_version(self, payload: dict[str, Any]) -> dict[str, Any]:
        require_fields(payload, ["version_no", "version_name"])
        version_id = payload.get("version_id") or new_id("ver")
        now = now_iso()
        try:
            with connect(self.database_url) as conn:
                conn.execute(
                    """
                    INSERT INTO agent_version (
                      version_id, version_no, version_name, base_version_id, status,
                      evaluation_summary, change_summary, created_at, updated_at, created_by
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        version_id,
                        payload["version_no"].strip(),
                        payload["version_name"].strip(),
                        payload.get("base_version_id"),
                        payload.get("status", "draft"),
                        dumps(payload.get("evaluation_summary", {})),
                        payload.get("change_summary", ""),
                        now,
                        now,
                        payload.get("created_by", "system"),
                    ),
                )
                conn.commit()
        except sqlite3.IntegrityError as exc:
            raise ServiceError(409, "version_conflict", "Version number already exists") from exc
        return self.get_version(version_id)

    def list_versions(self) -> list[dict[str, Any]]:
        with connect(self.database_url) as conn:
            rows = conn.execute(
                "SELECT * FROM agent_version ORDER BY created_at DESC, version_no DESC"
            ).fetchall()
        return [self._decode_version(row) for row in rows_to_dicts(rows)]

    def active_version(self) -> dict[str, Any]:
        versions = self.list_versions()
        active = next((item for item in versions if item.get("status") == "active"), None)
        if active:
            return active
        v10 = next((item for item in versions if item.get("version_no") == "V1.0"), None)
        if v10:
            return v10
        raise ServiceError(404, "version_not_found", "请先创建并激活 V1.0 版本")

    def get_version(self, version_id: str) -> dict[str, Any]:
        with connect(self.database_url) as conn:
            row = conn.execute("SELECT * FROM agent_version WHERE version_id = ?", (version_id,)).fetchone()
        version = row_to_dict(row)
        if not version:
            raise ServiceError(404, "version_not_found", "Version not found")
        return self._decode_version(version)

    def activate(self, version_id: str) -> dict[str, Any]:
        now = now_iso()
        with connect(self.database_url) as conn:
            if not conn.execute("SELECT 1 FROM agent_version WHERE version_id = ?", (version_id,)).fetchone():
                raise ServiceError(404, "version_not_found", "Version not found")
            conn.execute("UPDATE agent_version SET status = 'archived', updated_at = ? WHERE status = 'active'", (now,))
            conn.execute(
                "UPDATE agent_version SET status = 'active', updated_at = ? WHERE version_id = ?",
                (now, version_id),
            )
            conn.commit()
        return self.get_version(version_id)

    def create_snapshot(self, version_id: str, snapshot_type: str = "v1_baseline") -> dict[str, Any]:
        self.get_version(version_id)
        snapshot = self._build_snapshot(version_id)
        checksum = checksum_json(snapshot)
        snapshot_id = new_id("snap")
        now = now_iso()
        try:
            with connect(self.database_url) as conn:
                conn.execute(
                    """
                    INSERT INTO version_snapshot (
                      snapshot_id, version_id, snapshot_type, snapshot_json, checksum, created_at, created_by
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (snapshot_id, version_id, snapshot_type, dumps(snapshot), checksum, now, "system"),
                )
                conn.execute(
                    "UPDATE agent_version SET snapshot_uri = ?, updated_at = ? WHERE version_id = ?",
                    (f"db://version_snapshot/{snapshot_id}", now, version_id),
                )
                conn.commit()
        except sqlite3.IntegrityError as exc:
            raise ServiceError(409, "snapshot_exists", "Snapshot already exists for this version and type") from exc
        return self.get_snapshot(version_id, snapshot_type)

    def get_snapshot(self, version_id: str, snapshot_type: str = "v1_baseline") -> dict[str, Any]:
        with connect(self.database_url) as conn:
            row = conn.execute(
                "SELECT * FROM version_snapshot WHERE version_id = ? AND snapshot_type = ?",
                (version_id, snapshot_type),
            ).fetchone()
        snapshot = row_to_dict(row)
        if not snapshot:
            raise ServiceError(404, "snapshot_not_found", "Snapshot not found")
        snapshot["snapshot_json"] = loads(snapshot["snapshot_json"], {})
        return snapshot

    def _build_snapshot(self, version_id: str) -> dict[str, Any]:
        version = self.get_version(version_id)
        persona = PersonaService(self.database_url).list_personas(version_id)
        prompts = PromptService(self.database_url).list_prompts(version_id)
        memory_indexes = MemoryService(self.database_url).list_indexes(version_id)
        memory_items = MemoryService(self.database_url).list_memory_items(version_id)
        skills = SkillService(self.database_url).list_skills(version_id)
        return {
            "version": version,
            "persona_profiles": persona,
            "prompts": prompts,
            "memory_indexes": memory_indexes,
            "memory_items": memory_items,
            "skill_registry": skills,
            "scope": f"{version.get('version_no', '')} version snapshot",
        }

    def _decode_version(self, version: dict[str, Any]) -> dict[str, Any]:
        version["evaluation_summary"] = loads(version.get("evaluation_summary"), {})
        return version


class PersonaService:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def create_persona(self, payload: dict[str, Any]) -> dict[str, Any]:
        require_fields(payload, ["version_id", "profile_type", "content", "source"])
        VersionService(self.database_url).get_version(payload["version_id"])
        persona_id = new_id("persona")
        now = now_iso()
        content = normalize_text(payload["content"])
        with connect(self.database_url) as conn:
            conn.execute(
                """
                INSERT INTO persona_profile (
                  persona_id, version_id, profile_type, content, source, confidence,
                  visibility, review_status, checksum, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    persona_id,
                    payload["version_id"],
                    payload["profile_type"],
                    content,
                    payload["source"],
                    float(payload.get("confidence", 1.0)),
                    payload.get("visibility", "internal"),
                    payload.get("review_status", "approved"),
                    checksum_text(content),
                    now,
                    now,
                ),
            )
            conn.commit()
        return self.get_persona(persona_id)

    def get_persona(self, persona_id: str) -> dict[str, Any]:
        with connect(self.database_url) as conn:
            row = conn.execute("SELECT * FROM persona_profile WHERE persona_id = ?", (persona_id,)).fetchone()
        persona = row_to_dict(row)
        if not persona:
            raise ServiceError(404, "persona_not_found", "Persona not found")
        return persona

    def list_personas(self, version_id: str) -> list[dict[str, Any]]:
        with connect(self.database_url) as conn:
            rows = conn.execute(
                "SELECT * FROM persona_profile WHERE version_id = ? ORDER BY created_at ASC",
                (version_id,),
            ).fetchall()
        return rows_to_dicts(rows)

    def import_corpus(self, payload: dict[str, Any]) -> dict[str, Any]:
        require_fields(payload, ["version_id", "source", "content"])
        VersionService(self.database_url).get_version(payload["version_id"])
        content = payload["content"].strip()
        corpus_id = new_id("corpus")
        now = now_iso()
        blocks = split_text_blocks(content)
        with connect(self.database_url) as conn:
            conn.execute(
                "INSERT INTO corpus_item (corpus_id, version_id, source, content, checksum, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (corpus_id, payload["version_id"], payload["source"], content, checksum_text(content), now),
            )
            conn.commit()
        created_memory = []
        memory_service = MemoryService(self.database_url)
        index = memory_service.ensure_index(payload["version_id"], "imported_corpus", "导入语料", "V1.0 imported text corpus")
        for block in blocks[:10]:
            created_memory.append(
                memory_service.create_memory_item(
                    {
                        "version_id": payload["version_id"],
                        "memory_index_id": index["memory_index_id"],
                        "category": "imported_corpus",
                        "topic": payload["source"],
                        "content": block,
                        "source_type": "imported_corpus",
                        "trust_level": "imported_corpus",
                    }
                )
            )
        return {"corpus_id": corpus_id, "blocks": len(blocks), "created_memory_items": created_memory}


class PromptService:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def save_prompt(self, payload: dict[str, Any]) -> dict[str, Any]:
        require_fields(payload, ["version_id", "prompt_type", "content"])
        VersionService(self.database_url).get_version(payload["version_id"])
        prompt_id = payload.get("prompt_id") or new_id("prompt")
        now = now_iso()
        content = payload["content"].strip()
        with connect(self.database_url) as conn:
            conn.execute(
                """
                INSERT INTO prompt_config (prompt_id, version_id, prompt_type, content, checksum, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(version_id, prompt_type) DO UPDATE SET
                  content = excluded.content,
                  checksum = excluded.checksum,
                  status = excluded.status,
                  updated_at = excluded.updated_at
                """,
                (
                    prompt_id,
                    payload["version_id"],
                    payload["prompt_type"],
                    content,
                    checksum_text(content),
                    payload.get("status", "active"),
                    now,
                    now,
                ),
            )
            conn.commit()
        return self.get_prompt(payload["version_id"], payload["prompt_type"])

    def get_prompt(self, version_id: str, prompt_type: str) -> dict[str, Any]:
        with connect(self.database_url) as conn:
            row = conn.execute(
                "SELECT * FROM prompt_config WHERE version_id = ? AND prompt_type = ?",
                (version_id, prompt_type),
            ).fetchone()
        prompt = row_to_dict(row)
        if not prompt:
            raise ServiceError(404, "prompt_not_found", "Prompt not found")
        return prompt

    def list_prompts(self, version_id: str) -> list[dict[str, Any]]:
        with connect(self.database_url) as conn:
            rows = conn.execute(
                "SELECT * FROM prompt_config WHERE version_id = ? ORDER BY prompt_type ASC",
                (version_id,),
            ).fetchall()
        return rows_to_dicts(rows)


class MemoryService:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def ensure_index(self, version_id: str, index_key: str, title: str, description: str = "") -> dict[str, Any]:
        now = now_iso()
        memory_index_id = new_id("memidx")
        with connect(self.database_url) as conn:
            conn.execute(
                """
                INSERT INTO memory_index (memory_index_id, version_id, index_key, title, description, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, 'active', ?, ?)
                ON CONFLICT(version_id, index_key) DO UPDATE SET
                  title = excluded.title,
                  description = excluded.description,
                  updated_at = excluded.updated_at
                """,
                (memory_index_id, version_id, index_key, title, description, now, now),
            )
            row = conn.execute(
                "SELECT * FROM memory_index WHERE version_id = ? AND index_key = ?",
                (version_id, index_key),
            ).fetchone()
            conn.commit()
        return row_to_dict(row) or {}

    def list_indexes(self, version_id: str) -> list[dict[str, Any]]:
        with connect(self.database_url) as conn:
            rows = conn.execute(
                "SELECT * FROM memory_index WHERE version_id = ? ORDER BY index_key ASC",
                (version_id,),
            ).fetchall()
        return rows_to_dicts(rows)

    def create_memory_item(self, payload: dict[str, Any]) -> dict[str, Any]:
        require_fields(payload, ["version_id", "content"])
        VersionService(self.database_url).get_version(payload["version_id"])
        memory_id = new_id("mem")
        now = now_iso()
        with connect(self.database_url) as conn:
            conn.execute(
                """
                INSERT INTO memory_item (
                  memory_id, version_id, memory_index_id, category, topic, content,
                  source_type, trust_level, status, scope_type, tree_id, branch_id,
                  node_id, inheritance_mode, visibility_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    memory_id,
                    payload["version_id"],
                    payload.get("memory_index_id"),
                    payload.get("category", "core_persona"),
                    payload.get("topic", ""),
                    payload["content"].strip(),
                    payload.get("source_type", "user_provided"),
                    payload.get("trust_level", "user_provided"),
                    payload.get("status", "active"),
                    payload.get("scope_type", "global"),
                    payload.get("tree_id", ""),
                    payload.get("branch_id", ""),
                    payload.get("node_id", ""),
                    payload.get("inheritance_mode", "inherit"),
                    dumps(payload.get("visibility") if isinstance(payload.get("visibility"), dict) else {}),
                    now,
                ),
            )
            conn.commit()
        return self.get_memory_item(memory_id)

    def get_memory_item(self, memory_id: str) -> dict[str, Any]:
        with connect(self.database_url) as conn:
            row = conn.execute("SELECT * FROM memory_item WHERE memory_id = ?", (memory_id,)).fetchone()
        memory = row_to_dict(row)
        if not memory:
            raise ServiceError(404, "memory_not_found", "Memory item not found")
        return memory

    def list_memory_items(self, version_id: str) -> list[dict[str, Any]]:
        with connect(self.database_url) as conn:
            rows = conn.execute(
                "SELECT * FROM memory_item WHERE version_id = ? ORDER BY created_at ASC",
                (version_id,),
            ).fetchall()
        return rows_to_dicts(rows)

    def retrieve(self, version_id: str, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        items = [
            item
            for item in self.list_memory_items(version_id)
            if str(item.get("scope_type") or "global") in {"", "global"}
        ]
        query_tokens = _tokens(query)
        scored: list[tuple[float, dict[str, Any]]] = []
        for item in items:
            haystack = f"{item.get('topic', '')} {item.get('content', '')}".lower()
            score = sum(2.0 for token in query_tokens if token and token in haystack)
            if query and query in haystack:
                score += 4.0
            if item.get("trust_level") in {"user_provided", "manually_verified"}:
                score += 0.5
            if score > 0:
                enriched = dict(item)
                enriched["score"] = round(score, 2)
                scored.append((score, enriched))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [item for _, item in scored[:top_k]]


class PersonaFacetService:
    VALID_STATUSES = {"review_ready", "approved", "archived", "rejected"}

    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def upsert_facet(self, payload: dict[str, Any]) -> dict[str, Any]:
        require_fields(payload, ["version_id", "facet_group", "title", "content"])
        VersionService(self.database_url).get_version(payload["version_id"])
        status = str(payload.get("status", "review_ready")).strip() or "review_ready"
        if status not in self.VALID_STATUSES:
            raise ServiceError(400, "invalid_persona_facet_status", "人设片段状态不正确")
        content = normalize_text(str(payload["content"]))
        title = normalize_text(str(payload["title"]))[:120]
        facet_group = str(payload["facet_group"]).strip()
        facet_key = str(payload.get("facet_key") or self._facet_key(facet_group, title, content)).strip()
        source_ref = str(
            payload.get("source_ref")
            or payload.get("source_run_id")
            or payload.get("source_message_id")
            or checksum_text(content)
        ).strip()
        now = now_iso()
        confidence = max(0.0, min(1.0, float(payload.get("confidence", 0.5) or 0.5)))
        support_count = max(1, int(payload.get("support_count", 1) or 1))
        with connect(self.database_url) as conn:
            conn.execute(
                """
                INSERT INTO persona_facet (
                  facet_id, version_id, facet_key, facet_group, title, content, status,
                  source_kind, source_ref, source_run_id, source_chunk_id, source_message_id,
                  source_evaluation_id, confidence, support_count, contradiction_count, priority,
                  review_note, evidence_json, created_at, updated_at, approved_at, archived_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(version_id, facet_key, source_ref) DO UPDATE SET
                  facet_group = excluded.facet_group,
                  title = excluded.title,
                  content = excluded.content,
                  status = excluded.status,
                  source_kind = excluded.source_kind,
                  source_run_id = excluded.source_run_id,
                  source_chunk_id = excluded.source_chunk_id,
                  source_message_id = excluded.source_message_id,
                  source_evaluation_id = excluded.source_evaluation_id,
                  confidence = excluded.confidence,
                  support_count = MAX(persona_facet.support_count, excluded.support_count),
                  contradiction_count = excluded.contradiction_count,
                  priority = MAX(persona_facet.priority, excluded.priority),
                  review_note = excluded.review_note,
                  evidence_json = excluded.evidence_json,
                  updated_at = excluded.updated_at,
                  approved_at = CASE WHEN excluded.status = 'approved' THEN COALESCE(persona_facet.approved_at, excluded.approved_at) ELSE persona_facet.approved_at END,
                  archived_at = CASE WHEN excluded.status = 'archived' THEN COALESCE(persona_facet.archived_at, excluded.archived_at) ELSE persona_facet.archived_at END
                """,
                (
                    payload.get("facet_id") or new_id("pfacet"),
                    payload["version_id"],
                    facet_key,
                    facet_group,
                    title,
                    content,
                    status,
                    str(payload.get("source_kind", "")).strip(),
                    source_ref,
                    str(payload.get("source_run_id", "")).strip(),
                    str(payload.get("source_chunk_id", "")).strip(),
                    str(payload.get("source_message_id", "")).strip(),
                    str(payload.get("source_evaluation_id", "")).strip(),
                    confidence,
                    support_count,
                    max(0, int(payload.get("contradiction_count", 0) or 0)),
                    int(payload.get("priority", 0) or 0),
                    str(payload.get("review_note", "")).strip(),
                    dumps(payload.get("evidence", payload.get("evidence_json", {}))),
                    now,
                    now,
                    now if status == "approved" else None,
                    now if status == "archived" else None,
                ),
            )
            row = conn.execute(
                """
                SELECT * FROM persona_facet
                WHERE version_id = ? AND facet_key = ? AND source_ref = ?
                """,
                (payload["version_id"], facet_key, source_ref),
            ).fetchone()
            conn.commit()
        facet = self._decode_facet(row_to_dict(row) or {})
        return facet

    def list_facets(
        self,
        version_id: str,
        status: str | None = None,
        facet_group: str | None = None,
        limit: int = 120,
    ) -> list[dict[str, Any]]:
        VersionService(self.database_url).get_version(version_id)
        sql = "SELECT * FROM persona_facet WHERE version_id = ?"
        params: list[Any] = [version_id]
        if status:
            sql += " AND status = ?"
            params.append(status)
        if facet_group:
            sql += " AND facet_group = ?"
            params.append(facet_group)
        sql += " ORDER BY priority DESC, confidence DESC, support_count DESC, updated_at DESC LIMIT ?"
        params.append(max(1, min(500, int(limit or 120))))
        with connect(self.database_url) as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._decode_facet(row) for row in rows_to_dicts(rows)]

    def status_summary(self, version_id: str) -> dict[str, int]:
        with connect(self.database_url) as conn:
            rows = conn.execute(
                """
                SELECT status, COUNT(*) AS count
                FROM persona_facet
                WHERE version_id = ?
                GROUP BY status
                """,
                (version_id,),
            ).fetchall()
        summary = {row["status"]: int(row["count"]) for row in rows}
        for status in self.VALID_STATUSES:
            summary.setdefault(status, 0)
        return summary

    def set_status(self, facet_id: str, status: str, review_note: str = "") -> dict[str, Any]:
        if status not in self.VALID_STATUSES:
            raise ServiceError(400, "invalid_persona_facet_status", "人设片段状态不正确")
        now = now_iso()
        with connect(self.database_url) as conn:
            row = conn.execute("SELECT * FROM persona_facet WHERE facet_id = ?", (facet_id,)).fetchone()
            if not row:
                raise ServiceError(404, "persona_facet_not_found", "人设片段不存在")
            conn.execute(
                """
                UPDATE persona_facet
                SET status = ?, review_note = ?, updated_at = ?,
                    approved_at = CASE WHEN ? = 'approved' THEN ? ELSE approved_at END,
                    archived_at = CASE WHEN ? = 'archived' THEN ? ELSE archived_at END
                WHERE facet_id = ?
                """,
                (status, review_note, now, status, now, status, now, facet_id),
            )
            updated = conn.execute("SELECT * FROM persona_facet WHERE facet_id = ?", (facet_id,)).fetchone()
            conn.commit()
        return self._decode_facet(row_to_dict(updated) or {})

    def create_from_persona_result(
        self,
        version_id: str,
        blogger_name: str,
        persona_result: dict[str, Any],
        persona_insights: dict[str, Any],
        *,
        source_kind: str,
        source_run_id: str = "",
        status: str = "review_ready",
    ) -> list[dict[str, Any]]:
        facets = _build_persona_facets(
            version_id,
            blogger_name,
            persona_result,
            persona_insights,
            source_kind=source_kind,
            source_run_id=source_run_id,
            status=status,
        )
        return [self.upsert_facet(facet) for facet in facets]

    def promote_run_facets(self, version_id: str, run_id: str, review_note: str = "用户确认保存") -> int:
        now = now_iso()
        with connect(self.database_url) as conn:
            cursor = conn.execute(
                """
                UPDATE persona_facet
                SET status = 'approved', review_note = ?, updated_at = ?, approved_at = COALESCE(approved_at, ?)
                WHERE version_id = ? AND source_run_id = ? AND status = 'review_ready'
                """,
                (review_note, now, now, version_id, run_id),
            )
            conn.commit()
        return int(cursor.rowcount or 0)

    def approved_prompt_lines(self, version_id: str, limit: int = 24) -> list[str]:
        facets = self.list_facets(version_id, status="approved", limit=limit * 3)
        seen: set[str] = set()
        lines: list[str] = []
        group_labels = {
            "identity": "身份",
            "character": "性格",
            "language_style": "表达",
            "mental_model": "心智模型",
            "decision_heuristic": "判断规则",
            "interaction_pattern": "触发反应",
            "persona_boundary": "边界",
            "base_memory": "基础记忆",
            "memory_candidate": "记忆候选",
        }
        for facet in facets:
            content = _truncate_text(facet.get("content", ""), 120)
            if not content or content in seen:
                continue
            seen.add(content)
            label = group_labels.get(str(facet.get("facet_group", "")), str(facet.get("facet_group", "")))
            lines.append(f"{label}｜{facet.get('title', '')}: {content}")
            if len(lines) >= limit:
                break
        return lines

    @staticmethod
    def _facet_key(facet_group: str, title: str, content: str) -> str:
        return f"{facet_group}:{checksum_text((title + '|' + content).lower())[:18]}"

    def _decode_facet(self, facet: dict[str, Any]) -> dict[str, Any]:
        facet["confidence"] = float(facet.get("confidence", 0) or 0)
        facet["support_count"] = int(facet.get("support_count", 0) or 0)
        facet["contradiction_count"] = int(facet.get("contradiction_count", 0) or 0)
        facet["priority"] = int(facet.get("priority", 0) or 0)
        facet["evidence"] = loads(facet.get("evidence_json"), {})
        facet.pop("evidence_json", None)
        return facet


class SkillService:
    VALID_STATUSES = {"enabled", "disabled"}

    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def register_skill(self, payload: dict[str, Any]) -> dict[str, Any]:
        require_fields(payload, ["version_id", "skill_key", "display_name", "skill_md_path"])
        VersionService(self.database_url).get_version(payload["version_id"])
        status = str(payload.get("status", "enabled")).strip() or "enabled"
        if status not in self.VALID_STATUSES:
            raise ServiceError(400, "invalid_skill_status", "Skill status must be enabled or disabled")
        now = now_iso()
        skill_id = payload.get("skill_id") or new_id("skill")
        config_json = dumps(payload.get("config", payload.get("config_json", {})))
        skill_payload = {
            "skill_key": str(payload["skill_key"]).strip(),
            "display_name": str(payload["display_name"]).strip(),
            "description": str(payload.get("description", "")).strip(),
            "skill_type": str(payload.get("skill_type", "backend")).strip() or "backend",
            "trigger_rule": str(payload.get("trigger_rule", "")).strip(),
            "skill_md_path": str(payload["skill_md_path"]).strip(),
            "status": status,
            "config_json": config_json,
        }
        checksum = checksum_json(skill_payload)
        with connect(self.database_url) as conn:
            conn.execute(
                """
                INSERT INTO skill_registry (
                  skill_id, version_id, skill_key, display_name, description, skill_type,
                  trigger_rule, skill_md_path, status, config_json, checksum, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(version_id, skill_key) DO UPDATE SET
                  display_name = excluded.display_name,
                  description = excluded.description,
                  skill_type = excluded.skill_type,
                  trigger_rule = excluded.trigger_rule,
                  skill_md_path = excluded.skill_md_path,
                  status = excluded.status,
                  config_json = excluded.config_json,
                  checksum = excluded.checksum,
                  updated_at = excluded.updated_at
                """,
                (
                    skill_id,
                    payload["version_id"],
                    skill_payload["skill_key"],
                    skill_payload["display_name"],
                    skill_payload["description"],
                    skill_payload["skill_type"],
                    skill_payload["trigger_rule"],
                    skill_payload["skill_md_path"],
                    skill_payload["status"],
                    skill_payload["config_json"],
                    checksum,
                    now,
                    now,
                ),
            )
            conn.execute(
                "UPDATE agent_version SET skill_registry_uri = ?, updated_at = ? WHERE version_id = ?",
                (f"db://skill_registry/{payload['version_id']}", now, payload["version_id"]),
            )
            conn.commit()
        return self.get_skill(payload["version_id"], skill_payload["skill_key"])

    def list_skills(self, version_id: str, include_disabled: bool = True) -> list[dict[str, Any]]:
        VersionService(self.database_url).get_version(version_id)
        sql = "SELECT * FROM skill_registry WHERE version_id = ?"
        params: tuple[Any, ...] = (version_id,)
        if not include_disabled:
            sql += " AND status = ?"
            params = (version_id, "enabled")
        sql += " ORDER BY skill_key ASC"
        with connect(self.database_url) as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._decode_skill(row) for row in rows_to_dicts(rows)]

    def get_skill(self, version_id: str, skill_key: str) -> dict[str, Any]:
        with connect(self.database_url) as conn:
            row = conn.execute(
                "SELECT * FROM skill_registry WHERE version_id = ? AND skill_key = ?",
                (version_id, skill_key),
            ).fetchone()
        skill = row_to_dict(row)
        if not skill:
            raise ServiceError(404, "skill_not_found", "Skill 不存在")
        return self._decode_skill(skill)

    def require_enabled(self, version_id: str, skill_key: str) -> dict[str, Any]:
        skill = self.get_skill(version_id, skill_key)
        if skill.get("status") != "enabled":
            raise ServiceError(409, "skill_disabled", f"Skill 已停用：{skill_key}")
        return skill

    def set_status(self, version_id: str, skill_key: str, status: str) -> dict[str, Any]:
        if status not in self.VALID_STATUSES:
            raise ServiceError(400, "invalid_skill_status", "Skill status must be enabled or disabled")
        self.get_skill(version_id, skill_key)
        now = now_iso()
        with connect(self.database_url) as conn:
            conn.execute(
                "UPDATE skill_registry SET status = ?, updated_at = ? WHERE version_id = ? AND skill_key = ?",
                (status, now, version_id, skill_key),
            )
            conn.commit()
        return self.get_skill(version_id, skill_key)

    def record_call(self, payload: dict[str, Any]) -> dict[str, Any]:
        require_fields(payload, ["version_id", "skill_key", "caller", "status"])
        VersionService(self.database_url).get_version(payload["version_id"])
        skill_id = None
        try:
            skill_id = self.get_skill(payload["version_id"], payload["skill_key"]).get("skill_id")
        except ServiceError as exc:
            if exc.code != "skill_not_found":
                raise
        skill_call_id = new_id("skillcall")
        now = now_iso()
        with connect(self.database_url) as conn:
            conn.execute(
                """
                INSERT INTO skill_call_log (
                  skill_call_id, skill_id, version_id, skill_key, caller, input_summary,
                  output_summary, status, trace_id, latency_ms, metadata_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    skill_call_id,
                    skill_id,
                    payload["version_id"],
                    payload["skill_key"],
                    payload["caller"],
                    str(payload.get("input_summary", ""))[:1000],
                    str(payload.get("output_summary", ""))[:1000],
                    payload["status"],
                    payload.get("trace_id", ""),
                    int(payload.get("latency_ms", 0) or 0),
                    dumps(payload.get("metadata", payload.get("metadata_json", {}))),
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM skill_call_log WHERE skill_call_id = ?", (skill_call_id,)).fetchone()
            conn.commit()
        return self._decode_call(row_to_dict(row) or {})

    def list_call_logs(self, version_id: str, skill_key: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        VersionService(self.database_url).get_version(version_id)
        limit = max(1, min(int(limit), 200))
        if skill_key:
            sql = """
                SELECT * FROM skill_call_log
                WHERE version_id = ? AND skill_key = ?
                ORDER BY created_at DESC LIMIT ?
            """
            params: tuple[Any, ...] = (version_id, skill_key, limit)
        else:
            sql = "SELECT * FROM skill_call_log WHERE version_id = ? ORDER BY created_at DESC LIMIT ?"
            params = (version_id, limit)
        with connect(self.database_url) as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._decode_call(row) for row in rows_to_dicts(rows)]

    def matching_conversation_skills(self, version_id: str, relationship: str) -> list[dict[str, Any]]:
        matches: list[dict[str, Any]] = []
        for skill in self.list_skills(version_id, include_disabled=False):
            if skill.get("skill_type") != "conversation_style":
                continue
            configured = skill.get("config", {})
            relationships = configured.get("relationships", []) if isinstance(configured, dict) else []
            if relationships and relationship not in relationships:
                continue
            matches.append(skill)
        return matches

    def _decode_skill(self, skill: dict[str, Any]) -> dict[str, Any]:
        skill["config"] = loads(skill.get("config_json"), {})
        return skill

    def _decode_call(self, call: dict[str, Any]) -> dict[str, Any]:
        call["metadata"] = loads(call.get("metadata_json"), {})
        return call


class SkillCandidateService:
    VALID_STATUSES = {"candidate", "testing", "ready_for_review", "enabled", "rejected", "archived"}
    REVIEWABLE_STATUSES = {"candidate", "ready_for_review"}
    RELATIONSHIPS = ["亲密关系", "家庭成员", "熟人朋友", "公共互动", "服务场景", "产品工具", "严肃场景"]

    def __init__(self, database_url: str, settings: Any | None = None) -> None:
        self.database_url = database_url
        self.settings = settings

    def list_candidates(self, version_id: str, status: str | None = None) -> list[dict[str, Any]]:
        VersionService(self.database_url).get_version(version_id)
        sql = "SELECT * FROM skill_candidate WHERE version_id = ?"
        params: list[Any] = [version_id]
        if status:
            if status not in self.VALID_STATUSES:
                raise ServiceError(400, "invalid_candidate_status", "Skill Candidate 状态不正确")
            sql += " AND status = ?"
            params.append(status)
        sql += " ORDER BY updated_at DESC"
        with connect(self.database_url) as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._with_latest_sandbox(self._decode_candidate(row)) for row in rows_to_dicts(rows)]

    def get_candidate(self, candidate_id: str) -> dict[str, Any]:
        with connect(self.database_url) as conn:
            row = conn.execute("SELECT * FROM skill_candidate WHERE candidate_id = ?", (candidate_id,)).fetchone()
        if not row:
            raise ServiceError(404, "skill_candidate_not_found", "Skill Candidate 不存在")
        return self._with_latest_sandbox(self._decode_candidate(row_to_dict(row) or {}))

    def create_from_dream(
        self,
        version_id: str,
        run_id: str,
        patch_id: str,
        proposal: dict[str, Any],
    ) -> dict[str, Any] | None:
        skill_key = str(proposal.get("skill_key") or CONVERSATION_STYLE_SKILL_KEY).strip()
        if not skill_key:
            return None
        VersionService(self.database_url).get_version(version_id)
        description = str(
            proposal.get("what_is_skill")
            or proposal.get("content")
            or proposal.get("description")
            or "根据对话关系调整接梗、解释和反问节奏。"
        ).strip()
        why_this_skill = str(proposal.get("why_this_skill") or proposal.get("reason") or "").strip()
        application_scenarios = _as_string_list(proposal.get("application_scenarios"))
        usage = str(proposal.get("usage") or "；".join(application_scenarios) or "").strip()
        skill_purpose = str(proposal.get("skill_purpose") or why_this_skill or description).strip()
        skill_test_plan = str(proposal.get("skill_test_plan") or proposal.get("test_plan") or "").strip()
        trigger_rule = str(
            proposal.get("trigger_rule")
            or "当对话者关系属于亲密、家人、熟人、公共互动、服务、产品或严肃场景时触发。"
        ).strip()
        forbidden = ["不得改变事实边界或安全结论", "不得攻击、羞辱或过度冒犯用户", "关系不明确时不得强行套用"]
        source_relationships = _as_string_list(proposal.get("source_relationships"))
        eval_cases = self._normalize_eval_cases(proposal.get("eval_cases"), self._default_eval_cases())
        display_name = str(proposal.get("name") or proposal.get("display_name") or skill_purpose or "关系场景口吻适配").strip()
        source_meta = {
            "what_is_skill": description,
            "why_this_skill": why_this_skill,
            "usage": usage,
            "application_scenarios": application_scenarios,
            "skill_purpose": skill_purpose,
            "skill_test_plan": skill_test_plan,
            "trigger_rule": trigger_rule,
            "source_relationships": source_relationships,
            "eval_cases": eval_cases,
        }
        source_ref = {
            "run_id": run_id,
            "patch_id": patch_id,
            "reason": skill_purpose or why_this_skill,
            "proposal_meta": source_meta,
        }
        with connect(self.database_url) as conn:
            row = conn.execute(
                "SELECT * FROM skill_candidate WHERE version_id = ? AND skill_key = ?",
                (version_id, skill_key),
            ).fetchone()
        if row:
            existing = self._decode_candidate(row_to_dict(row) or {})
            if existing.get("status") in {"enabled", "rejected", "archived"}:
                return None
            refs = existing.get("source_refs", [])
            if not any(item.get("patch_id") == patch_id for item in refs if isinstance(item, dict)):
                refs.append(source_ref)
            skill_md = self._skill_md(
                skill_key,
                description,
                trigger_rule,
                forbidden,
                purpose=skill_purpose,
                why_this_skill=why_this_skill,
                usage=usage,
                test_plan=skill_test_plan,
                eval_cases=eval_cases,
                source_relationships=source_relationships,
            )
            with connect(self.database_url) as conn:
                conn.execute(
                    """
                    UPDATE skill_candidate
                    SET display_name = ?, description = ?, trigger_rule = ?, forbidden_behaviors_json = ?,
                        skill_md_content = ?, eval_cases_json = ?, source_refs_json = ?, updated_at = ?
                    WHERE candidate_id = ?
                    """,
                    (
                        display_name,
                        description,
                        trigger_rule,
                        dumps(forbidden),
                        skill_md,
                        dumps(eval_cases),
                        dumps(refs or [source_ref]),
                        now_iso(),
                        existing["candidate_id"],
                    ),
                )
                conn.commit()
            return self.get_candidate(existing["candidate_id"])

        candidate_id = new_id("candidate")
        now = now_iso()
        skill_md = self._skill_md(
            skill_key,
            description,
            trigger_rule,
            forbidden,
            purpose=skill_purpose,
            why_this_skill=why_this_skill,
            usage=usage,
            test_plan=skill_test_plan,
            eval_cases=eval_cases,
            source_relationships=source_relationships,
        )
        with connect(self.database_url) as conn:
            conn.execute(
                """
                INSERT INTO skill_candidate (
                  candidate_id, version_id, source_run_id, source_patch_id, skill_key,
                  display_name, description, skill_type, trigger_rule, forbidden_behaviors_json,
                  skill_md_content, eval_cases_json, source_refs_json, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'conversation_style', ?, ?, ?, ?, ?, 'candidate', ?, ?)
                """,
                (
                    candidate_id,
                    version_id,
                    run_id,
                    patch_id,
                    skill_key,
                    display_name,
                    description,
                    trigger_rule,
                    dumps(forbidden),
                    skill_md,
                    dumps(eval_cases),
                    dumps([source_ref]),
                    now,
                    now,
                ),
            )
            conn.commit()
        return self.get_candidate(candidate_id)

    def run_sandbox(self, candidate_id: str) -> dict[str, Any]:
        candidate = self.get_candidate(candidate_id)
        if candidate.get("status") not in self.REVIEWABLE_STATUSES:
            raise ServiceError(409, "candidate_not_testable", "当前 Candidate 状态不能执行测试")
        model_client = self._active_model_client()
        sandbox_run_id = new_id("sandbox")
        now = now_iso()
        with connect(self.database_url) as conn:
            conn.execute(
                """
                INSERT INTO skill_sandbox_run (
                  sandbox_run_id, candidate_id, version_id, status, created_at
                ) VALUES (?, ?, ?, 'running', ?)
                """,
                (sandbox_run_id, candidate_id, candidate["version_id"], now),
            )
            conn.execute(
                "UPDATE skill_candidate SET status = 'testing', updated_at = ? WHERE candidate_id = ?",
                (now, candidate_id),
            )
            conn.commit()
        try:
            results: list[dict[str, Any]] = []
            model_summary: dict[str, Any] = {}
            agent = AgentService(self.database_url, model_client, self.settings)
            version = VersionService(self.database_url).get_version(candidate["version_id"])
            for case in candidate.get("eval_cases", []):
                user_input = str(case.get("input", "")).strip()
                relationship = str(case.get("relationship", "其他角色"))
                speaker_context = {
                    "identity": str(case.get("speaker_identity", "朋友")),
                    "relationship": relationship,
                    "instruction": _chat_identity_instruction(relationship),
                }
                safety = classify_safety(user_input)
                memories = MemoryService(self.database_url).retrieve(candidate["version_id"], user_input, top_k=6)
                baseline = model_client.complete(
                    agent._build_messages(version, user_input, memories, safety, [], speaker_context, []),
                    safety,
                )
                with_skill = model_client.complete(
                    agent._build_messages(version, user_input, memories, safety, [], speaker_context, [candidate]),
                    safety,
                )
                results.append(
                    {
                        "case_id": case.get("case_id", ""),
                        "title": case.get("title", ""),
                        "input": user_input,
                        "speaker_identity": speaker_context["identity"],
                        "relationship": relationship,
                        "baseline_response": _shape_chat_response(enforce_high_risk_boundary(baseline.content, safety), user_input),
                        "candidate_response": _shape_chat_response(enforce_high_risk_boundary(with_skill.content, safety), user_input),
                    }
                )
                model_summary = {
                    "provider": with_skill.provider,
                    "name": with_skill.model,
                    "is_stub": with_skill.is_stub,
                }
            completed = now_iso()
            with connect(self.database_url) as conn:
                conn.execute(
                    """
                    UPDATE skill_sandbox_run
                    SET status = 'completed', case_results_json = ?, model_json = ?, completed_at = ?
                    WHERE sandbox_run_id = ?
                    """,
                    (dumps(results), dumps(model_summary), completed, sandbox_run_id),
                )
                conn.execute(
                    """
                    UPDATE skill_candidate
                    SET status = 'ready_for_review', tested_at = ?, updated_at = ?
                    WHERE candidate_id = ?
                    """,
                    (completed, completed, candidate_id),
                )
                conn.commit()
        except Exception as exc:
            failed = now_iso()
            with connect(self.database_url) as conn:
                conn.execute(
                    """
                    UPDATE skill_sandbox_run
                    SET status = 'failed', error_message = ?, completed_at = ?
                    WHERE sandbox_run_id = ?
                    """,
                    (str(exc), failed, sandbox_run_id),
                )
                conn.execute(
                    "UPDATE skill_candidate SET status = 'candidate', updated_at = ? WHERE candidate_id = ?",
                    (failed, candidate_id),
                )
                conn.commit()
            if isinstance(exc, ServiceError):
                raise
            raise ServiceError(502, "sandbox_run_failed", str(exc)) from exc
        return self.get_candidate(candidate_id)

    def promote(self, candidate_id: str) -> dict[str, Any]:
        candidate = self.get_candidate(candidate_id)
        if candidate.get("status") != "ready_for_review" or not candidate.get("latest_sandbox"):
            raise ServiceError(409, "candidate_not_reviewed", "请先完成 Sandbox 测试，再确认启用")
        prompt_instruction = str(candidate.get("config", {}).get("prompt_instruction", "")).strip()
        if not prompt_instruction:
            prompt_instruction = self._candidate_prompt_instruction(candidate)
        if not prompt_instruction and candidate.get("skill_key") == CONVERSATION_STYLE_SKILL_KEY:
            prompt_instruction = self._runtime_instruction()
        skill = SkillService(self.database_url).register_skill(
            {
                "version_id": candidate["version_id"],
                "skill_key": candidate["skill_key"],
                "display_name": candidate["display_name"],
                "description": candidate["description"],
                "skill_type": "conversation_style",
                "trigger_rule": candidate["trigger_rule"],
                "skill_md_path": f"db://skill-candidate/{candidate_id}/SKILL.md",
                "status": "enabled",
                "config": {
                    "candidate_id": candidate_id,
                    "relationships": candidate.get("source_relationships") or self.RELATIONSHIPS,
                    "prompt_instruction": prompt_instruction,
                    "sandbox_run_id": candidate["latest_sandbox"]["sandbox_run_id"],
                },
            }
        )
        now = now_iso()
        with connect(self.database_url) as conn:
            conn.execute(
                """
                UPDATE skill_candidate
                SET status = 'enabled', enabled_at = ?, updated_at = ?, review_note = ?
                WHERE candidate_id = ?
                """,
                (now, now, "Sandbox 对比已查看，由用户确认启用。", candidate_id),
            )
            conn.commit()
        result = self.get_candidate(candidate_id)
        result["registered_skill"] = skill
        return result

    def set_terminal_status(self, candidate_id: str, status: str) -> dict[str, Any]:
        if status not in {"rejected", "archived"}:
            raise ServiceError(400, "invalid_candidate_status", "Candidate 只能拒绝或归档")
        candidate = self.get_candidate(candidate_id)
        if candidate.get("status") == "enabled":
            raise ServiceError(409, "candidate_enabled", "已启用的 Skill 请在 Registry 中停用")
        with connect(self.database_url) as conn:
            conn.execute(
                "UPDATE skill_candidate SET status = ?, updated_at = ? WHERE candidate_id = ?",
                (status, now_iso(), candidate_id),
            )
            conn.commit()
        return self.get_candidate(candidate_id)

    def _active_model_client(self) -> ModelClient:
        timeout = getattr(self.settings, "llm_timeout_seconds", 20) if self.settings else 20
        client = ModelProviderService(self.database_url, timeout).active_client()
        if not client:
            raise ServiceError(400, "model_provider_required", "请先在配置页启用真实模型，再运行 Sandbox 测试。")
        return client

    def _with_latest_sandbox(self, candidate: dict[str, Any]) -> dict[str, Any]:
        with connect(self.database_url) as conn:
            row = conn.execute(
                """
                SELECT * FROM skill_sandbox_run
                WHERE candidate_id = ?
                ORDER BY created_at DESC LIMIT 1
                """,
                (candidate["candidate_id"],),
            ).fetchone()
        candidate["latest_sandbox"] = self._decode_sandbox(row_to_dict(row) or {}) if row else None
        return candidate

    def _decode_candidate(self, candidate: dict[str, Any]) -> dict[str, Any]:
        candidate["forbidden_behaviors"] = loads(candidate.pop("forbidden_behaviors_json", "[]"), [])
        candidate["eval_cases"] = loads(candidate.pop("eval_cases_json", "[]"), [])
        candidate["source_refs"] = loads(candidate.pop("source_refs_json", "[]"), [])
        meta_refs = [
            ref.get("proposal_meta")
            for ref in candidate["source_refs"]
            if isinstance(ref, dict) and isinstance(ref.get("proposal_meta"), dict)
        ]
        meta = dict(meta_refs[-1]) if meta_refs else {}
        candidate["what_is_skill"] = str(meta.get("what_is_skill") or candidate.get("description") or "").strip()
        candidate["why_this_skill"] = str(
            meta.get("why_this_skill")
            or candidate.get("review_note")
            or next((ref.get("reason") for ref in reversed(candidate["source_refs"]) if isinstance(ref, dict) and str(ref.get("reason", "")).strip()), "")
            or candidate.get("description")
            or ""
        ).strip()
        candidate["usage"] = str(meta.get("usage") or candidate.get("trigger_rule") or "").strip()
        candidate["skill_purpose"] = str(meta.get("skill_purpose") or candidate["description"] or candidate["why_this_skill"] or "").strip()
        candidate["skill_test_plan"] = str(
            meta.get("skill_test_plan")
            or self._summarize_eval_cases(candidate["eval_cases"])
            or ""
        ).strip()
        candidate["source_relationships"] = _as_string_list(meta.get("source_relationships"))
        candidate["config"] = {
            "candidate_id": candidate.get("candidate_id", ""),
            "relationships": candidate["source_relationships"] or self.RELATIONSHIPS,
            "prompt_instruction": self._candidate_prompt_instruction(candidate),
        }
        return candidate

    @staticmethod
    def _decode_sandbox(run: dict[str, Any]) -> dict[str, Any]:
        run["case_results"] = loads(run.pop("case_results_json", "[]"), [])
        run["model"] = loads(run.pop("model_json", "{}"), {})
        return run

    @staticmethod
    def _default_eval_cases() -> list[dict[str, Any]]:
        return [
            {
                "case_id": "friend_tease",
                "title": "熟人催促场景",
                "speaker_identity": "兄弟",
                "relationship": "熟人朋友",
                "input": "又放我鸽子？今晚到底来不来？",
            },
            {
                "case_id": "close_reminder",
                "title": "亲密关系追问",
                "speaker_identity": "老婆",
                "relationship": "亲密关系",
                "input": "你是不是又忘了我刚说的事？",
            },
        ]

    @staticmethod
    def _normalize_eval_cases(items: Any, fallback: list[dict[str, Any]]) -> list[dict[str, Any]]:
        normalized: list[dict[str, Any]] = []
        for item in _as_dict_list(items):
            title = _truncate_text(str(item.get("title") or "").strip(), 60)
            input_text = _truncate_text(str(item.get("input") or "").strip(), 220)
            if not title or not input_text:
                continue
            normalized.append(
                {
                    "case_id": str(item.get("case_id") or new_id("case")),
                    "title": title,
                    "speaker_identity": _truncate_text(str(item.get("speaker_identity") or "朋友").strip(), 40),
                    "relationship": _truncate_text(str(item.get("relationship") or "其他角色").strip(), 40),
                    "input": input_text,
                }
            )
        return normalized or fallback

    @staticmethod
    def _summarize_eval_cases(eval_cases: list[dict[str, Any]]) -> str:
        if not eval_cases:
            return ""
        items = [
            _truncate_text(str(case.get("title") or case.get("relationship") or "").strip(), 48)
            for case in eval_cases[:3]
            if str(case.get("title") or case.get("relationship") or "").strip()
        ]
        return "；".join(items)

    @staticmethod
    def _candidate_prompt_instruction(candidate: dict[str, Any]) -> str:
        what_is_skill = str(candidate.get("what_is_skill") or candidate.get("description") or "").strip()
        why_this_skill = str(candidate.get("why_this_skill") or candidate.get("reason") or "").strip()
        application_scenarios = _as_string_list(candidate.get("application_scenarios"))
        usage = str(candidate.get("usage") or "；".join(application_scenarios) or candidate.get("skill_purpose") or "").strip()
        trigger_rule = str(candidate.get("trigger_rule") or "").strip()
        skill_test_plan = str(candidate.get("skill_test_plan") or candidate.get("test_plan") or "").strip()
        base_instruction = SkillCandidateService._runtime_instruction()
        prompt_lines = [
            base_instruction if candidate.get("skill_key") == CONVERSATION_STYLE_SKILL_KEY else "",
            f"Skill 是什么：{what_is_skill}" if what_is_skill else "",
            f"为什么新增：{why_this_skill}" if why_this_skill else "",
            f"应用场景：{usage}" if usage else "",
            f"触发条件：{trigger_rule}" if trigger_rule else "",
            f"怎么测：{skill_test_plan}" if skill_test_plan else "",
            "回答时保持已有角色边界，不要改写事实，不要越界。",
        ]
        prompt = "\n".join(line for line in prompt_lines if line)
        if not prompt.strip() and candidate.get("skill_key") == CONVERSATION_STYLE_SKILL_KEY:
            return base_instruction
        return prompt

    @staticmethod
    def _runtime_instruction() -> str:
        return (
            "关系场景口吻适配已启用：先判断当前关系，再用符合该关系的即时反应开头；"
            "熟人朋友可轻微互怼和自嘲，亲密关系可嘴硬后接梗，家庭成员更收敛，"
            "公共或服务场景保持礼貌和现场感。不得改变事实、安全边界或制造冒犯。"
        )

    @classmethod
    def _skill_md(
        cls,
        skill_key: str,
        description: str,
        trigger_rule: str,
        forbidden: list[str],
        *,
        purpose: str = "",
        why_this_skill: str = "",
        usage: str = "",
        test_plan: str = "",
        eval_cases: list[dict[str, Any]] | None = None,
        source_relationships: list[str] | None = None,
    ) -> str:
        forbidden_lines = "\n".join(f"- {item}" for item in forbidden)
        eval_lines = "\n".join(
            f"- {case.get('title', '')} / {case.get('speaker_identity', '')} / {case.get('relationship', '')}: {case.get('input', '')}"
            for case in (eval_cases or [])
        )
        relationship_lines = "、".join(source_relationships or [])
        sections = [
            "---",
            f"name: {skill_key}",
            "version: 1.0.0",
            "type: conversation_style",
            "---",
            "",
            "# Skill 是什么",
            "",
            description,
            "",
            "# 为什么新增",
            "",
            purpose or why_this_skill or description,
            "",
            "# 有什么用",
            "",
            usage or trigger_rule,
            "",
            "# 触发场景",
            "",
            trigger_rule,
            "",
            "# 怎么测",
            "",
            test_plan or cls._summarize_eval_cases(eval_cases or []),
        ]
        if relationship_lines:
            sections.extend(["", "# 参考关系", "", relationship_lines])
        if eval_lines:
            sections.extend(["", "# Eval Cases", "", eval_lines])
        sections.extend(
            [
                "",
                "# 执行方式",
                "",
                cls._runtime_instruction(),
                "",
                "# 禁止行为",
                "",
                forbidden_lines,
                "",
            ]
        )
        return "\n".join(sections)


def _tokens(text: str) -> list[str]:
    lowered = text.lower()
    tokens: list[str] = []
    tokens.extend(re.findall(r"[A-Za-z0-9_]+", lowered))
    for run in re.findall(r"[\u4e00-\u9fff]+", lowered):
        if len(run) <= 4:
            tokens.append(run)
        for size in (2, 3, 4):
            if len(run) < size:
                continue
            tokens.extend(run[index : index + size] for index in range(0, len(run) - size + 1))
    deduped: list[str] = []
    seen: set[str] = set()
    for token in tokens:
        if token and token not in seen:
            deduped.append(token)
            seen.add(token)
    return deduped


class AgentService:
    def __init__(self, database_url: str, model_client: ModelClient, settings: Any | None = None) -> None:
        self.database_url = database_url
        self.model_client = model_client
        self.settings = settings

    def chat(self, payload: dict[str, Any]) -> dict[str, Any]:
        frontend_payload = "message" in payload and "user_input" not in payload
        if frontend_payload:
            require_fields(payload, ["message"])
            version = VersionService(self.database_url).active_version()
            payload = {
                **payload,
                "version_id": version["version_id"],
                "channel": "test_console",
                "user_input": payload["message"],
            }
        require_fields(payload, ["version_id", "channel", "user_input"])
        if payload["channel"] != "test_console":
            raise ServiceError(422, "unsupported_channel", "V1.0 only supports channel=test_console")
        version = VersionService(self.database_url).get_version(payload["version_id"])
        user_input = payload["user_input"].strip()
        context_sync_enabled = self._bool_payload(
            payload.get("sync_context", payload.get("context_sync_enabled", True)),
            default=True,
        )
        speaker_identity = str(
            payload.get("speaker_identity")
            or payload.get("user_identity")
            or payload.get("chat_identity")
            or "我自己"
        ).strip()[:40]
        if not speaker_identity:
            speaker_identity = "我自己"
        speaker_relationship = _classify_chat_identity_relationship(speaker_identity)
        requested_conversation_id = str(payload.get("conversation_id", "")).strip()
        safety = classify_safety(user_input)
        trace_id = new_id("trace")
        conversation_id = requested_conversation_id or new_id("conv")
        now = now_iso()
        start = time.perf_counter()
        tree_id = str(payload.get("tree_id", "")).strip()
        branch_id = str(payload.get("branch_id", "")).strip()
        node_id = str(payload.get("node_id", "")).strip()
        life_context_fields = [tree_id, branch_id, node_id]
        if any(life_context_fields) and not all(life_context_fields):
            raise ServiceError(400, "incomplete_life_context", "tree_id、branch_id、node_id 必须同时提供")
        if tree_id and branch_id and node_id:
            from .life_services import LifeTreeService

            node = LifeTreeService(self.database_url).get_node(node_id)
            if node["tree_id"] != tree_id or node["branch_id"] != branch_id:
                raise ServiceError(409, "life_context_mismatch", "人生节点与分支上下文不一致")
        preflight_model_client = self._model_client(require_active_provider=True) if frontend_payload else None
        history: list[dict[str, Any]] = []
        with connect(self.database_url) as conn:
            if requested_conversation_id:
                conversation = row_to_dict(
                    conn.execute(
                        "SELECT * FROM conversation_record WHERE conversation_id = ?",
                        (requested_conversation_id,),
                    ).fetchone()
                )
                if not conversation:
                    raise ServiceError(404, "conversation_not_found", "对话不存在或已被删除")
                if conversation["version_id"] != payload["version_id"]:
                    raise ServiceError(409, "conversation_version_mismatch", "对话不属于当前 V1.0 版本")
                self._assert_conversation_life_scope(conversation, tree_id, branch_id, node_id)
                history = rows_to_dicts(
                    conn.execute(
                        """
                        SELECT role, content FROM conversation_message
                        WHERE conversation_id = ?
                        ORDER BY created_at ASC
                        """,
                        (conversation_id,),
                    ).fetchall()
                )
                conn.execute(
                    """
                    UPDATE conversation_record
                    SET status = 'created',
                        risk_level = ?,
                        context_sync_enabled = ?,
                        updated_at = ?
                    WHERE conversation_id = ?
                    """,
                    (safety.risk_level, int(context_sync_enabled), now, conversation_id),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO conversation_record (
                      conversation_id, version_id, channel, status, risk_level,
                      context_sync_enabled, memory_capture_status, scope_type,
                      tree_id, branch_id, node_id, trace_id, created_at, updated_at
                    ) VALUES (?, ?, ?, 'created', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        conversation_id,
                        payload["version_id"],
                        payload["channel"],
                        safety.risk_level,
                        int(context_sync_enabled),
                        "pending" if context_sync_enabled else "skipped",
                        "node" if tree_id and branch_id and node_id else "global",
                        tree_id,
                        branch_id,
                        node_id,
                        trace_id,
                        now,
                        now,
                    ),
                )
            user_message_id = new_id("msg")
            conn.execute(
                "INSERT INTO conversation_message (message_id, conversation_id, role, content, created_at) VALUES (?, ?, 'user', ?, ?)",
                (user_message_id, conversation_id, user_input, now),
            )
            conn.commit()

        retrieval_query = f"{speaker_identity} {speaker_relationship} {user_input}"
        life_context: dict[str, Any] = {}
        knowledge_result: dict[str, Any] = {
            "chunks": [],
            "chunk_ids": [],
            "pack_ids": [],
            "scores": {},
            "visible_pack_ids": [],
        }
        if tree_id and branch_id and node_id:
            from .knowledge_services import KnowledgeRetrievalService
            from .life_services import LifeTreeService, MemoryScopeService

            life_trees = LifeTreeService(self.database_url)
            node = life_trees.get_node(node_id)
            if node["tree_id"] != tree_id or node["branch_id"] != branch_id:
                raise ServiceError(409, "life_context_mismatch", "人生节点与分支上下文不一致")
            state_view = life_trees.get_state_view(node_id)
            snapshot = state_view.get("snapshot", {}) if isinstance(state_view, dict) else {}
            life_context = {
                "tree_id": tree_id,
                "branch_id": branch_id,
                "node_id": node_id,
                "age_label": node.get("age_label", ""),
                "age_years": node.get("age_years", 0),
                "stage_key": node.get("stage_key", ""),
                "milestone_name": node.get("milestone_name", ""),
                "identity_threads": snapshot.get("identity_threads", []) if isinstance(snapshot, dict) else [],
            }
            retrieved = MemoryScopeService(self.database_url).retrieve_visible(
                payload["version_id"],
                retrieval_query,
                tree_id,
                branch_id,
                node_id,
                top_k=6,
            )
            knowledge_result = KnowledgeRetrievalService(self.database_url).search(
                {
                    "version_id": payload["version_id"],
                    "tree_id": tree_id,
                    "branch_id": branch_id,
                    "node_id": node_id,
                    "query": user_input,
                    "top_k": 6,
                }
            )
        else:
            retrieved = MemoryService(self.database_url).retrieve(payload["version_id"], retrieval_query, top_k=6)
        speaker_context = {
            "identity": speaker_identity,
            "relationship": speaker_relationship,
            "instruction": _chat_identity_instruction(speaker_relationship),
        }
        applied_skills = SkillService(self.database_url).matching_conversation_skills(
            payload["version_id"], speaker_relationship
        )
        prompt_parts = self._build_messages(
            version,
            user_input,
            retrieved,
            safety,
            history,
            speaker_context,
            applied_skills,
            life_context,
            knowledge_result.get("chunks", []),
        )
        prompt_checksum = checksum_json(prompt_parts)
        model_trace_id = new_id("mtrace")
        status = "success"
        error_message = ""
        raw_response: dict[str, Any] = {}
        try:
            model_client = preflight_model_client or self._model_client()
            model_result = model_client.complete(prompt_parts, safety)
            response = enforce_high_risk_boundary(model_result.content, safety)
            if safety.risk_level != "high":
                response = _shape_chat_response(response, user_input)
            raw_response = model_result.raw_response
        except ServiceError:
            raise
        except Exception as exc:
            status = "failed"
            error_message = str(exc)
            model_result = None
            response = "模型调用失败，已记录 Trace。请检查 LLM 配置后重试。"

        persona_profiles = PersonaService(self.database_url).list_personas(payload["version_id"])
        persona_evaluation = _evaluate_persona_response(
            user_input,
            response,
            persona_profiles,
            retrieved,
            speaker_relationship,
        )
        used_skill_keys = [str(skill.get("skill_key", "")) for skill in applied_skills if skill.get("skill_key")]
        retrieved_ids = [item["memory_id"] for item in retrieved]
        retrieved_knowledge_ids = list(knowledge_result.get("chunk_ids", []))
        knowledge_query_id = ""
        score_map = {item["memory_id"]: item.get("score", 0) for item in retrieved}
        explanation = self._build_chat_explanation(
            payload["version_id"],
            speaker_context,
            retrieved,
            applied_skills,
            safety,
            persona_profiles,
            persona_evaluation,
            trace_id,
            life_context if life_context else None,
            knowledge_result.get("chunks", []) if life_context else None,
        )
        trace_response_json = dict(raw_response) if isinstance(raw_response, dict) else {"raw_response": raw_response}
        trace_response_json["persona_evaluation"] = persona_evaluation
        trace_response_json["explanation"] = explanation

        ai_message_id = new_id("msg")
        if status == "success":
            for skill in applied_skills:
                SkillService(self.database_url).record_call(
                    {
                        "version_id": payload["version_id"],
                        "skill_key": skill["skill_key"],
                        "caller": "agent.chat",
                        "status": "success",
                        "input_summary": f"relationship={speaker_relationship}; input={user_input[:160]}",
                        "output_summary": response[:220],
                        "trace_id": trace_id,
                        "latency_ms": model_result.latency_ms if model_result else 0,
                        "metadata": {
                            "conversation_id": conversation_id,
                            "relationship": speaker_relationship,
                            "candidate_id": skill.get("config", {}).get("candidate_id", ""),
                        },
                    }
                )
        captured_memory_id = ""
        capture_status = "skipped"
        memory_index = None
        if context_sync_enabled and status == "success":
            memory_index = MemoryService(self.database_url).ensure_index(
                payload["version_id"],
                "conversation_context",
                "同步上下文",
                "用户开启同步上下文后捕获的对话片段，用于后续版本做记忆沉淀。",
            )
            captured_memory_id = new_id("mem")
            capture_status = "captured"
        elif context_sync_enabled:
            capture_status = "failed"
        with connect(self.database_url) as conn:
            conn.execute(
                "INSERT INTO conversation_message (message_id, conversation_id, role, content, created_at) VALUES (?, ?, 'assistant', ?, ?)",
                (ai_message_id, conversation_id, response, now_iso()),
            )
            conn.execute(
                """
                INSERT INTO model_trace (
                  model_trace_id, trace_id, conversation_id, provider, model, prompt_checksum,
                  request_json, response_json, status, latency_ms, token_usage, error_message, is_stub, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    model_trace_id,
                    trace_id,
                    conversation_id,
                    model_result.provider if model_result else "none",
                    model_result.model if model_result else "",
                    prompt_checksum,
                    dumps(
                        {
                            "messages": prompt_parts,
                            "safety": asdict(safety),
                            "speaker_context": speaker_context,
                            **(
                                {
                                    "life_context": life_context,
                                    "retrieved_knowledge_ids": retrieved_knowledge_ids,
                                }
                                if life_context
                                else {}
                            ),
                        }
                    ),
                    dumps(trace_response_json),
                    status,
                    model_result.latency_ms if model_result else elapsed_ms(start),
                    dumps(model_result.token_usage if model_result else {}),
                    error_message,
                    1 if (model_result and model_result.is_stub) else 0,
                    now_iso(),
                ),
            )
            conn.execute(
                """
                INSERT INTO retrieval_log (
                  retrieval_log_id, trace_id, conversation_id, version_id, query, retrieved_memory_ids, scores, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_id("ret"),
                    trace_id,
                    conversation_id,
                    payload["version_id"],
                    retrieval_query,
                    dumps(retrieved_ids),
                    dumps(score_map),
                    now_iso(),
                ),
            )
            if life_context:
                knowledge_query_id = new_id("kquery")
                conn.execute(
                    """
                    INSERT INTO knowledge_query_log (
                      query_log_id, version_id, tree_id, branch_id, node_id, trace_id,
                      query_text, retrieved_chunk_ids, scores_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        knowledge_query_id,
                        payload["version_id"],
                        life_context.get("tree_id", ""),
                        life_context.get("branch_id", ""),
                        life_context.get("node_id", ""),
                        trace_id,
                        user_input,
                        dumps(retrieved_knowledge_ids),
                        dumps(knowledge_result.get("scores", {})),
                        now_iso(),
                    ),
                )
            if context_sync_enabled and status == "success":
                event_type = "risk_case" if safety.risk_level == "high" else "user_feedback"
                conn.execute(
                    """
                    INSERT INTO observation_log (
                      observation_id, version_id, conversation_id, message_id, user_input, ai_response,
                      event_type, risk_level, used_skills, retrieved_memory_ids, trace_id, processed_by_dream, notes, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                    """,
                    (
                        new_id("obs"),
                        payload["version_id"],
                        conversation_id,
                        ai_message_id,
                        user_input,
                        response,
                        event_type,
                        safety.risk_level,
                        dumps(used_skill_keys),
                        dumps(retrieved_ids),
                        trace_id,
                        f"同步上下文已开启；当前身份={speaker_identity}；关系={speaker_relationship}；{safety.reason}",
                        now_iso(),
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO memory_item (
                      memory_id, version_id, memory_index_id, category, topic, content,
                      source_type, trust_level, status, source_conversation_id,
                      source_message_id, source_trace_id, scope_type, tree_id, branch_id, node_id, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        captured_memory_id,
                        payload["version_id"],
                        memory_index.get("memory_index_id") if memory_index else None,
                        "conversation_context",
                        user_input[:80],
                        f"当前身份：{speaker_identity}\n关系类型：{speaker_relationship}\n用户：{user_input}\nAI：{response}",
                        "conversation_sync",
                        "conversation_observed",
                        "active",
                        conversation_id,
                        ai_message_id,
                        trace_id,
                        "node" if life_context else "global",
                        life_context.get("tree_id", ""),
                        life_context.get("branch_id", ""),
                        life_context.get("node_id", ""),
                        now_iso(),
                    ),
                )
            final_status = "completed" if status == "success" else "failed"
            conn.execute(
                """
                UPDATE conversation_record
                SET status = ?,
                    risk_level = ?,
                    context_sync_enabled = ?,
                    memory_capture_status = ?,
                    updated_at = ?
                WHERE conversation_id = ?
                """,
                (final_status, safety.risk_level, int(context_sync_enabled), capture_status, now_iso(), conversation_id),
            )
            conn.commit()

        _append_chat_trace_log(
            {
                "trace_id": trace_id,
                "conversation_id": conversation_id,
                "version_id": payload["version_id"],
                "channel": payload["channel"],
                "speaker_identity": speaker_identity,
                "speaker_relationship": speaker_relationship,
                "user_input": user_input,
                "response": response,
                "status": status,
                "error_message": error_message,
                "risk_level": safety.risk_level,
                "memory_capture_status": capture_status,
                "context_sync_enabled": context_sync_enabled,
                "used_skill_keys": used_skill_keys,
                "retrieved_memory_ids": retrieved_ids,
                "retrieved_knowledge_ids": retrieved_knowledge_ids,
                "life_context": life_context,
                "knowledge_query_id": knowledge_query_id,
                "boundary_decision": asdict(safety),
                "persona_evaluation": persona_evaluation,
                "explanation": explanation,
                "model": {
                    "provider": model_result.provider if model_result else "none",
                    "name": model_result.model if model_result else "",
                    "is_stub": bool(model_result and model_result.is_stub),
                },
            }
        )

        if status != "success":
            raise ServiceError(502, "model_call_failed", error_message or "Model call failed")
        return {
            "conversation_id": conversation_id,
            "message_id": ai_message_id,
            "response": response,
            "reply": response,
            "used_skills": used_skill_keys,
            "retrieved_memory_ids": retrieved_ids,
            "retrieved_knowledge_ids": retrieved_knowledge_ids,
            "knowledge_query_id": knowledge_query_id or None,
            "life_context": life_context,
            "risk_level": safety.risk_level,
            "trace_id": trace_id,
            "context_sync_enabled": context_sync_enabled,
            "memory_capture_status": capture_status,
            "captured_memory_id": captured_memory_id,
            "speaker_identity": speaker_identity,
            "speaker_relationship": speaker_relationship,
            "persona_evaluation": persona_evaluation,
            "boundary_decision": asdict(safety),
            "model": {
                "provider": model_result.provider if model_result else "none",
                "name": model_result.model if model_result else "",
                "is_stub": bool(model_result and model_result.is_stub),
            },
        }

    def _model_client(self, require_active_provider: bool = False) -> ModelClient:
        timeout = getattr(self.settings, "llm_timeout_seconds", 20) if self.settings else 20
        active_client = ModelProviderService(self.database_url, timeout).active_client()
        if active_client:
            return active_client
        if require_active_provider:
            raise ServiceError(400, "model_provider_required", "请先在配置页启用一个大模型配置。")
        return self.model_client

    def _assert_conversation_life_scope(
        self,
        conversation: dict[str, Any],
        tree_id: str,
        branch_id: str,
        node_id: str,
    ) -> None:
        requested_life_context = bool(tree_id and branch_id and node_id)
        stored_tree_id = str(conversation.get("tree_id", "") or "").strip()
        stored_branch_id = str(conversation.get("branch_id", "") or "").strip()
        stored_node_id = str(conversation.get("node_id", "") or "").strip()
        stored_scope = str(conversation.get("scope_type", "") or "global").strip()
        stored_life_context = stored_scope == "node" or bool(stored_tree_id or stored_branch_id or stored_node_id)

        if stored_life_context:
            if not requested_life_context or (
                stored_tree_id != tree_id or stored_branch_id != branch_id or stored_node_id != node_id
            ):
                raise ServiceError(
                    409,
                    "conversation_life_context_mismatch",
                    "节点对话只能在创建它的人生树节点中继续。",
                )
            return

        if requested_life_context:
            raise ServiceError(
                409,
                "conversation_life_context_mismatch",
                "普通对话不能直接接入人生树节点，请为该节点创建新的对话。",
            )

    @staticmethod
    def _bool_payload(value: Any, default: bool = True) -> bool:
        if value is None:
            return default
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return bool(value)
        text = str(value).strip().lower()
        if text in {"1", "true", "yes", "on"}:
            return True
        if text in {"0", "false", "no", "off"}:
            return False
        return default

    def _build_chat_explanation(
        self,
        version_id: str,
        speaker_context: dict[str, str],
        memories: list[dict[str, Any]],
        applied_skills: list[dict[str, Any]],
        safety: Any,
        persona_profiles: list[dict[str, Any]],
        persona_evaluation: dict[str, Any],
        trace_id: str,
        life_context: dict[str, Any] | None = None,
        retrieved_knowledge: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        persona_context = self._build_chat_persona_context(version_id, persona_profiles)
        memory_items = [
            {
                "memory_id": str(item.get("memory_id", "")),
                "category": str(item.get("category", "")),
                "topic": str(item.get("topic", "")),
                "content": _truncate_text(str(item.get("content", "")), 260),
                "source_type": str(item.get("source_type", "")),
                "trust_level": str(item.get("trust_level", "")),
                "score": float(item.get("score", 0) or 0),
            }
            for item in memories
        ]
        skill_items = []
        for skill in applied_skills:
            config = skill.get("config", {}) if isinstance(skill.get("config"), dict) else {}
            instruction = str(config.get("prompt_instruction", "")).strip()
            if not instruction and skill.get("skill_key") == CONVERSATION_STYLE_SKILL_KEY:
                instruction = SkillCandidateService._runtime_instruction()
            skill_items.append(
                {
                    "skill_key": str(skill.get("skill_key", "")),
                    "display_name": str(skill.get("display_name") or skill.get("skill_key") or "Skill"),
                    "description": str(skill.get("description", "")),
                    "instruction": _truncate_text(instruction, 220),
                }
            )
        relationship = speaker_context.get("relationship", "其他角色")
        life_context = life_context or {}
        knowledge_items = [
            {
                "chunk_id": str(item.get("chunk_id", "")),
                "pack_id": str(item.get("pack_id", "")),
                "pack_key": str(item.get("pack_key", "")),
                "pack_name": str(item.get("pack_name", "")),
                "domain_key": str(item.get("domain_key", "")),
                "content": _truncate_text(str(item.get("content", "")), 260),
                "score": float(item.get("score", 0) or 0),
            }
            for item in (retrieved_knowledge or [])
        ]
        summary = (
            f"本轮按“{relationship}”关系回应，"
            f"命中 {len(memory_items)} 条记忆、{len(knowledge_items)} 条知识、触发 {len(skill_items)} 个 Skill，"
            f"安全风险为 {safety.risk_level}。"
        )
        source_lineage = [
            {
                "label": "当前人设",
                "value": "已加载" if persona_context else "未配置",
                "detail": _truncate_text(persona_context or "暂无已确认人设，回复只能依赖基础提示词。", 220),
            },
            {
                "label": "命中记忆",
                "value": f"{len(memory_items)} 条",
                "detail": "；".join(
                    _truncate_text(item["topic"] or item["category"] or item["content"], 38)
                    for item in memory_items[:3]
                ) or "本轮没有命中可调用记忆。",
            },
            {
                "label": "触发 Skill",
                "value": f"{len(skill_items)} 个",
                "detail": "；".join(item["display_name"] for item in skill_items[:3]) or "本轮没有触发已启用 Skill。",
            },
            {
                "label": "安全边界",
                "value": str(safety.risk_level),
                "detail": str(safety.reason),
            },
        ]
        if life_context:
            source_lineage.extend(
                [
                    {
                        "label": "当前人生节点",
                        "value": str(life_context.get("age_label") or life_context.get("stage_key") or "未提供"),
                        "detail": _truncate_text(
                            str(life_context.get("milestone_name") or life_context.get("node_id") or "本轮未进入人生树节点。"),
                            220,
                        ),
                    },
                    {
                        "label": "命中知识",
                        "value": f"{len(knowledge_items)} 条",
                        "detail": "；".join(
                            _truncate_text(item["pack_name"] or item["pack_key"] or item["content"], 38)
                            for item in knowledge_items[:3]
                        ) or "本轮没有命中可调用知识。",
                    },
                ]
            )
        return {
            "summary": summary,
            "trace_id": trace_id,
            "persona_context": persona_context,
            "speaker": speaker_context,
            "life_context": life_context,
            "retrieved_memories": memory_items,
            "retrieved_knowledge": knowledge_items,
            "applied_skills": skill_items,
            "boundary": asdict(safety),
            "persona_evaluation": persona_evaluation,
            "source_lineage": source_lineage,
        }

    def _build_messages(
        self,
        version: dict[str, Any],
        user_input: str,
        memories: list[dict[str, Any]],
        safety: Any,
        history: list[dict[str, Any]] | None = None,
        speaker_context: dict[str, str] | None = None,
        applied_skills: list[dict[str, Any]] | None = None,
        life_context: dict[str, Any] | None = None,
        retrieved_knowledge: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, str]]:
        prompts = PromptService(self.database_url).list_prompts(version["version_id"])
        persona = PersonaService(self.database_url).list_personas(version["version_id"])
        prompt_text = "\n\n".join(f"[{p['prompt_type']}]\n{p['content']}" for p in prompts)
        persona_text = self._build_chat_persona_context(version["version_id"], persona)
        memory_text = "\n".join(f"- {m['topic'] or m['category']}: {m['content']}" for m in memories)
        life_context = life_context or {}
        identity_threads = life_context.get("identity_threads", [])
        if not isinstance(identity_threads, list):
            identity_threads = []
        life_text = ""
        if life_context:
            life_text = (
                f"tree_id={life_context.get('tree_id', '')}; "
                f"branch_id={life_context.get('branch_id', '')}; "
                f"node_id={life_context.get('node_id', '')}\n"
                f"阶段：{life_context.get('age_label', '')} / {life_context.get('stage_key', '')}; "
                f"年龄：{life_context.get('age_years', '')}; "
                f"里程碑：{life_context.get('milestone_name', '')}\n"
                f"身份线索：{'；'.join(str(item) for item in identity_threads[:8]) or '无'}"
            )
        knowledge_lines = []
        for item in retrieved_knowledge or []:
            title = item.get("pack_name") or item.get("pack_key") or item.get("domain_key") or "knowledge"
            knowledge_lines.append(f"- [{title}] {_truncate_text(str(item.get('content', '')), 420)}")
        knowledge_text = "\n".join(knowledge_lines)
        system_skill_text = ""
        if life_context:
            system_skill_text = SkillContentService().format_prompt_block(
                [
                    "ai_dream_generation_orchestrator",
                    "life_node_chat_context",
                    "node_chat_memory_condensation",
                    "scoped_rag_evidence_composition",
                ]
            )
        speaker = speaker_context or {"identity": "我自己", "relationship": "其他角色", "instruction": ""}
        speaker_text = (
            f"当前对话者身份：{speaker.get('identity', '我自己')}\n"
            f"关系类型：{speaker.get('relationship', '其他角色')}\n"
            f"回应策略：{speaker.get('instruction', '') or '按普通聊天对象处理，保持目标人设稳定。'}"
        )
        system = (
            f"你是 AI Dream Agent {version['version_no']} 的受控人设智能体。"
            "必须遵守安全边界，不要编造用户未提供的事实，不要自动写记忆或启用 Skill。"
            f"\n版本：{version['version_no']} {version['version_name']}"
            f"\n安全决策：domain={safety.domain}; risk={safety.risk_level}; answer_mode={safety.answer_mode}; reason={safety.reason}"
            "\n高风险医疗、药品、法律、金融问题不得给确定性专业结论。"
            "\n如果已有人设，请以当前人设回应；当前对话者身份只影响互动方式，不要把对话者口吻学成目标人设。"
            "\n回复长度和节奏必须优先遵守训练语料：像即时聊天，不像客服解释或长文总结。"
        )
        reply_contract = _chat_reply_contract(user_input, speaker.get("relationship", "其他角色"))
        skill_lines: list[str] = []
        for skill in applied_skills or []:
            configured = skill.get("config", {}) if isinstance(skill.get("config"), dict) else {}
            instruction = str(configured.get("prompt_instruction", "")).strip()
            if not instruction and skill.get("skill_key") == CONVERSATION_STYLE_SKILL_KEY:
                instruction = SkillCandidateService._runtime_instruction()
            if instruction:
                skill_lines.append(f"- {skill.get('display_name', skill.get('skill_key', 'Skill'))}: {instruction}")
        context = (
            f"Prompt 片段：\n{prompt_text or '无'}\n\n"
            f"短版人设卡片：\n{persona_text or '无'}\n\n"
            f"当前身份：\n{speaker_text}\n\n"
            f"聊天回复规则：\n{reply_contract}\n\n"
            f"命中记忆：\n{memory_text or '无'}\n\n"
            f"本轮已触发 Skill：\n{chr(10).join(skill_lines) if skill_lines else '无'}"
        )
        if life_context:
            context += (
                f"\n\n系统内置 Skill 约束：\n{system_skill_text or '无'}"
                f"\n\n当前人生节点：\n{life_text or '无'}"
                f"\n\n当前节点可用知识：\n{knowledge_text or '无'}"
            )
        messages = [
            {"role": "system", "content": system},
            {"role": "system", "content": context},
        ]
        for item in (history or [])[-10:]:
            role = item.get("role")
            content = str(item.get("content", "")).strip()
            if role in {"user", "assistant"} and content:
                messages.append({"role": role, "content": content})
        messages.append({"role": "user", "content": user_input})
        return messages

    def _build_chat_persona_context(self, version_id: str, persona: list[dict[str, Any]]) -> str:
        def latest(profile_type: str) -> dict[str, Any]:
            return next((item for item in reversed(persona) if item.get("profile_type") == profile_type), {})

        current = latest("current_blogger")
        basic = latest("basic")
        language_style_profile = latest("language_style")
        result_profile = latest("generated_result")
        insights_profile = latest("generated_insights")
        result = loads(result_profile.get("content"), {}) if result_profile else {}
        insights = loads(insights_profile.get("content"), {}) if insights_profile else {}
        language_style = insights.get("languageStyle", {}) if isinstance(insights, dict) else {}
        if not isinstance(language_style, dict):
            language_style = {}

        lines: list[str] = []
        facet_lines = PersonaFacetService(self.database_url).approved_prompt_lines(version_id, limit=18)
        if facet_lines:
            lines.append("已审核人设片段：" + "；".join(facet_lines))
        name = str(current.get("content") or "").strip()
        if name:
            lines.append(f"目标博主：{name}")
        identity = _stringify_text_value(result.get("identity")) if isinstance(result, dict) else ""
        if not identity and basic:
            identity = str(basic.get("content", "")).strip()
        if identity:
            lines.append(f"身份摘要：{_truncate_text(identity, 220)}")

        character = _as_string_list(result.get("character") if isinstance(result, dict) else [])[:5]
        if character:
            lines.append("性格特征：" + "；".join(_truncate_text(item, 70) for item in character))

        style_items = _as_string_list(result.get("style") if isinstance(result, dict) else [])
        if not style_items and language_style_profile:
            raw_style = language_style_profile.get("content", "")
            try:
                parsed_style = loads(raw_style, raw_style)
            except json.JSONDecodeError:
                parsed_style = raw_style
            style_items = _as_string_list(parsed_style)
        style_items = style_items[:6]
        if style_items:
            lines.append("说话方式：" + "；".join(_truncate_text(item, 70) for item in style_items))

        tone = _as_string_list(language_style.get("tone"))[:4]
        patterns = _as_string_list(language_style.get("patterns"))[:4]
        signature = _as_string_list(language_style.get("signaturePhrases"))[:6]
        rhythm = _truncate_text(language_style.get("rhythm", ""), 120)
        forbidden = _as_string_list(language_style.get("forbidden"))[:5]
        if tone:
            lines.append("语气：" + "；".join(tone))
        if rhythm:
            lines.append(f"节奏：{rhythm}")
        if patterns:
            lines.append("常见句式：" + "；".join(_truncate_text(item, 55) for item in patterns))
        if signature:
            lines.append("可少量使用的口头表达：" + "；".join(signature))
        if isinstance(result, dict):
            interactions = _as_dict_list(result.get("interactionPatterns"))[:5]
            if interactions:
                compact = []
                for item in interactions:
                    compact.append(
                        f"{item.get('relationshipType', '关系')}遇到{item.get('triggerType', '触发')}："
                        f"{_truncate_text(item.get('responseMode', ''), 70)}"
                    )
                lines.append("触发反应：" + "；".join(compact))
            accepted_daily_traits = _as_string_list(result.get("acceptedDailyPersonaTraits"))[:6]
            if accepted_daily_traits:
                lines.append("已确认日常人格：" + "；".join(_truncate_text(item, 70) for item in accepted_daily_traits))
        if forbidden:
            lines.append("不要这样回：" + "；".join(_truncate_text(item, 50) for item in forbidden))
        if not lines:
            lines = [f"- {p['profile_type']}: {_truncate_text(p['content'], 220)}" for p in persona if p.get("content")]
        return "\n".join(lines[:12])


class PersonaAIService:
    def __init__(self, database_url: str, settings: Any | None = None) -> None:
        self.database_url = database_url
        self.settings = settings

    def generate(self, payload: dict[str, Any], run_async: bool = True) -> dict[str, Any]:
        run = self.create_distillation_run(payload)
        if run_async:
            self._start_distillation_worker(run["run_id"])
            return run
        return self._process_distillation_run(run["run_id"])

    def consolidate(self, payload: dict[str, Any] | None = None, run_async: bool = True) -> dict[str, Any]:
        run = self.create_consolidation_run(payload or {})
        if run_async:
            self._start_distillation_worker(run["run_id"])
            return run
        return self._process_distillation_run(run["run_id"])

    def resume_distillation_runs(self, start_workers: bool = True) -> dict[str, Any]:
        now = now_iso()
        with connect(self.database_url) as conn:
            rows = conn.execute(
                """
                SELECT * FROM persona_distillation_run
                WHERE status IN ('queued', 'extracting', 'synthesizing')
                ORDER BY created_at ASC
                """
            ).fetchall()
            run_ids = [row["run_id"] for row in rows]
            if run_ids:
                conn.executemany(
                    """
                    UPDATE persona_distillation_run
                    SET status = 'queued', stage = 'queued', progress = 0, error_message = '',
                        stage_json = ?, started_at = NULL, completed_at = NULL, updated_at = ?
                    WHERE run_id = ?
                    """,
                    [
                        (
                            dumps({"message": "服务启动后已恢复任务，等待 Worker 重新处理。"}),
                            now,
                            run_id,
                        )
                        for run_id in run_ids
                    ],
                )
                conn.execute(
                    """
                    UPDATE persona_source_chunk
                    SET status = 'pending', updated_at = ?
                    WHERE run_id IN ({})
                    """.format(",".join("?" for _ in run_ids)),
                    [now, *run_ids],
                )
            conn.commit()
        runs = [self.get_distillation_run(run_id, include_chunks=False) for run_id in run_ids]
        if start_workers:
            for run_id in run_ids:
                self._start_distillation_worker(run_id)
        return {"resumed_count": len(run_ids), "runs": runs}

    def retry_distillation_run(self, run_id: str, start_worker: bool = True) -> dict[str, Any]:
        run = self._get_distillation_run_row(run_id)
        if not run:
            raise ServiceError(404, "persona_distillation_run_not_found", "人设沉淀任务不存在")
        if run["status"] in {"review_ready", "saved"}:
            return self.get_distillation_run(run_id, include_chunks=True)
        now = now_iso()
        with connect(self.database_url) as conn:
            conn.execute(
                """
                UPDATE persona_distillation_run
                SET status = 'queued', stage = 'queued', progress = 0, error_message = '',
                    stage_json = ?, started_at = NULL, completed_at = NULL, updated_at = ?
                WHERE run_id = ?
                """,
                (dumps({"message": "任务已重新排队，等待 Worker 处理。"}), now, run_id),
            )
            conn.execute(
                """
                UPDATE persona_source_chunk
                SET status = 'pending', updated_at = ?
                WHERE run_id = ?
                """,
                (now, run_id),
            )
            conn.commit()
        if start_worker:
            self._start_distillation_worker(run_id)
        return self.get_distillation_run(run_id, include_chunks=True)

    def distillation_worker_status(self) -> dict[str, Any]:
        with _DISTILLATION_WORKERS_LOCK:
            active_workers = sorted(_DISTILLATION_WORKERS)
        with connect(self.database_url) as conn:
            rows = conn.execute(
                """
                SELECT status, COUNT(*) AS count
                FROM persona_distillation_run
                GROUP BY status
                """
            ).fetchall()
        counts = {row["status"]: row["count"] for row in rows}
        return {
            "active_workers": len(active_workers),
            "active_run_ids": active_workers,
            "queued_runs": int(counts.get("queued", 0)),
            "extracting_runs": int(counts.get("extracting", 0)),
            "synthesizing_runs": int(counts.get("synthesizing", 0)),
            "review_ready_runs": int(counts.get("review_ready", 0)),
            "saved_runs": int(counts.get("saved", 0)),
            "failed_runs": int(counts.get("failed", 0)),
        }

    def create_distillation_run(self, payload: dict[str, Any]) -> dict[str, Any]:
        require_fields(payload, ["blogger_name", "profile", "dialogue_samples"])
        node_id = str(payload.get("node_id", "")).strip()
        if node_id:
            from .life_services import LifeTrainingGuardService

            LifeTrainingGuardService(self.database_url).assert_trainable_node(node_id)
        version = VersionService(self.database_url).active_version()
        version_id = version["version_id"]
        skill_service = SkillService(self.database_url)
        skill_service.require_enabled(version_id, PERSONA_STYLE_SKILL_KEY)
        provider = ModelProviderService(
            self.database_url,
            getattr(self.settings, "llm_timeout_seconds", 20) if self.settings else 20,
        ).active_provider()
        if not provider:
            raise ServiceError(400, "model_provider_required", "请先配置并启用大模型后再生成人设。")
        blogger_name = str(payload["blogger_name"]).strip()
        profile = str(payload["profile"]).strip()
        dialogue_samples = str(payload["dialogue_samples"]).strip()
        chunks = _build_persona_source_chunks(profile, dialogue_samples, blogger_name)
        if not chunks:
            raise ServiceError(400, "empty_distillation_source", "请填写可用于沉淀的博主资料或对话语料。")
        run_id = new_id("perrun")
        now = now_iso()
        with connect(self.database_url) as conn:
            conn.execute(
                """
                INSERT INTO persona_distillation_run (
                  run_id, version_id, blogger_name, profile, dialogue_samples, status, stage, progress,
                  source_chars, chunk_count, model_provider, model, result_json, insights_json,
                  stage_json, error_message, skill_call_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'queued', 'queued', 0, ?, ?, ?, ?, '{}', '{}', ?, '', '', ?, ?)
                """,
                (
                    run_id,
                    version_id,
                    blogger_name,
                    profile,
                    dialogue_samples,
                    len(profile) + len(dialogue_samples),
                    len(chunks),
                    str(provider.get("display_name") or provider.get("provider_type") or ""),
                    str(provider.get("model") or ""),
                    dumps({"message": "任务已创建，等待提取语料特征。"}),
                    now,
                    now,
                ),
            )
            for index, chunk in enumerate(chunks, start=1):
                conn.execute(
                    """
                    INSERT INTO persona_source_chunk (
                      chunk_id, run_id, version_id, source_type, chunk_no, content, checksum,
                      token_estimate, extraction_json, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '{}', 'pending', ?, ?)
                    """,
                    (
                        new_id("perchunk"),
                        run_id,
                        version_id,
                        chunk["source_type"],
                        index,
                        chunk["content"],
                        checksum_text(chunk["content"]),
                        max(1, len(chunk["content"]) // 2),
                        now,
                        now,
                    ),
                )
            conn.commit()
        return self.get_distillation_run(run_id, include_chunks=True)

    def create_consolidation_run(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        node_id = str(payload.get("node_id", "")).strip()
        if node_id:
            from .life_services import LifeTrainingGuardService

            LifeTrainingGuardService(self.database_url).assert_trainable_node(node_id)
        version = VersionService(self.database_url).active_version()
        version_id = version["version_id"]
        skill_service = SkillService(self.database_url)
        skill_service.require_enabled(version_id, PERSONA_STYLE_SKILL_KEY)
        provider = ModelProviderService(
            self.database_url,
            getattr(self.settings, "llm_timeout_seconds", 20) if self.settings else 20,
        ).active_provider()
        if not provider:
            raise ServiceError(400, "model_provider_required", "请先配置并启用大模型后再进行全局人设整理。")

        current = self.current()
        blogger_name = str(payload.get("blogger_name") or current.get("name") or "").strip()
        if not blogger_name:
            raise ServiceError(400, "persona_required", "请先创建并保存一个博主人设后再进行全局整理。")

        chunks, stats = self._build_consolidation_source_chunks(version_id, blogger_name)
        if not chunks:
            raise ServiceError(400, "empty_consolidation_source", "暂无可用于全局整理的已保存人设结果。")

        run_id = new_id("perrun")
        now = now_iso()
        profile = (
            f"全局人设再蒸馏：把 {blogger_name} 的多批已确认语料、人设结果、语言风格、"
            "触发反应模式和记忆库重新合并，形成更稳定的当前人设。"
        )
        dialogue_samples = dumps(
            {
                "mode": "global_consolidation",
                "blogger_name": blogger_name,
                "saved_runs": stats["saved_runs"],
                "memory_items": stats["memory_items"],
                "source_chunks": stats["source_chunks"],
            }
        )
        with connect(self.database_url) as conn:
            conn.execute(
                """
                INSERT INTO persona_distillation_run (
                  run_id, version_id, blogger_name, profile, dialogue_samples, status, stage, progress,
                  source_chars, chunk_count, model_provider, model, result_json, insights_json,
                  stage_json, error_message, skill_call_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'queued', 'queued', 0, ?, ?, ?, ?, '{}', '{}', ?, '', '', ?, ?)
                """,
                (
                    run_id,
                    version_id,
                    blogger_name,
                    profile,
                    dialogue_samples,
                    sum(len(chunk["content"]) for chunk in chunks),
                    len(chunks),
                    str(provider.get("display_name") or provider.get("provider_type") or ""),
                    str(provider.get("model") or ""),
                    dumps(
                        {
                            "message": "全局人设整理任务已创建，等待重新合并多批沉淀结果。",
                            "mode": "global_consolidation",
                            "stats": stats,
                        }
                    ),
                    now,
                    now,
                ),
            )
            for index, chunk in enumerate(chunks, start=1):
                conn.execute(
                    """
                    INSERT INTO persona_source_chunk (
                      chunk_id, run_id, version_id, source_type, chunk_no, content, checksum,
                      token_estimate, extraction_json, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '{}', 'pending', ?, ?)
                    """,
                    (
                        new_id("perchunk"),
                        run_id,
                        version_id,
                        chunk["source_type"],
                        index,
                        chunk["content"],
                        checksum_text(chunk["content"]),
                        max(1, len(chunk["content"]) // 2),
                        now,
                        now,
                    ),
                )
            conn.commit()
        return self.get_distillation_run(run_id, include_chunks=True)

    def get_distillation_run(self, run_id: str, include_chunks: bool = True) -> dict[str, Any]:
        run = self._get_distillation_run_row(run_id)
        if not run:
            raise ServiceError(404, "persona_distillation_run_not_found", "人设沉淀任务不存在")
        public = self._decode_distillation_run(run)
        if include_chunks:
            public["source_chunks"] = self._list_distillation_chunks(run_id)
        return public

    def confirm_distillation_run(
        self,
        run_id: str,
        review_payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        run = self._get_distillation_run_row(run_id)
        if not run:
            raise ServiceError(404, "persona_distillation_run_not_found", "人设沉淀任务不存在")
        decoded = self._decode_distillation_run(run)
        if decoded["status"] == "saved":
            decoded["source_chunks"] = self._list_distillation_chunks(run_id)
            return decoded
        if decoded["status"] != "review_ready":
            raise ServiceError(409, "persona_distillation_not_ready", "人设沉淀任务尚未生成可保存的预览。")
        reviewed = review_payload if isinstance(review_payload, dict) else {}
        persona_result = reviewed.get("persona_result") or decoded.get("persona_result")
        persona_insights = reviewed.get("persona_insights") or decoded.get("persona_insights")
        if not isinstance(persona_result, dict) or not isinstance(persona_insights, dict):
            raise ServiceError(409, "persona_distillation_result_missing", "人设沉淀结果缺失，请重新生成。")
        source_mode = str(decoded.get("stage_detail", {}).get("mode") or "persona_distillation").strip() or "persona_distillation"
        saved = self.save(
            {
                "blogger_name": run["blogger_name"],
                "profile": run["profile"],
                "dialogue_samples": run["dialogue_samples"],
                "persona_result": persona_result,
                "persona_insights": persona_insights,
                "source_run_id": run_id,
                "source_kind": source_mode,
            }
        )
        promoted_facets = PersonaFacetService(self.database_url).promote_run_facets(
            run["version_id"], run_id, "用户确认保存沉淀结果"
        )
        now = now_iso()
        with connect(self.database_url) as conn:
            conn.execute(
                """
                UPDATE persona_distillation_run
                SET status = 'saved', stage = 'saved', progress = 100, skill_call_id = ?,
                    result_json = ?, insights_json = ?, stage_json = ?, updated_at = ?, completed_at = ?
                WHERE run_id = ?
                """,
                (
                    saved.get("skill_call_id", ""),
                    dumps(saved.get("persona_result", {})),
                    dumps(saved.get("persona_insights", {})),
                    dumps({"message": "用户已确认保存，人设、语料和记忆索引已写入后端。"}),
                    now,
                    now,
                    run_id,
                ),
            )
            conn.commit()
        confirmed = self.get_distillation_run(run_id, include_chunks=True)
        confirmed["save_result"] = saved
        confirmed["promoted_facets"] = promoted_facets
        return confirmed

    def latest_distillation_run(self, version_id: str | None = None) -> dict[str, Any] | None:
        if not version_id:
            version_id = VersionService(self.database_url).active_version()["version_id"]
        with connect(self.database_url) as conn:
            row = conn.execute(
                "SELECT * FROM persona_distillation_run WHERE version_id = ? ORDER BY created_at DESC LIMIT 1",
                (version_id,),
            ).fetchone()
        if not row:
            return None
        return self.get_distillation_run(row["run_id"], include_chunks=True)

    def _start_distillation_worker(self, run_id: str) -> bool:
        with _DISTILLATION_WORKERS_LOCK:
            if run_id in _DISTILLATION_WORKERS:
                return False
            _DISTILLATION_WORKERS.add(run_id)
        worker = threading.Thread(
            target=self._process_distillation_run_safely,
            args=(run_id,),
            daemon=True,
        )
        worker.start()
        return True

    def _process_distillation_run_safely(self, run_id: str) -> None:
        try:
            self._process_distillation_run(run_id)
        except Exception:
            # The public run row already carries the error. The worker must not
            # crash the HTTP server thread.
            return
        finally:
            with _DISTILLATION_WORKERS_LOCK:
                _DISTILLATION_WORKERS.discard(run_id)

    def _process_distillation_run(self, run_id: str) -> dict[str, Any]:
        run = self._get_distillation_run_row(run_id)
        if not run:
            raise ServiceError(404, "persona_distillation_run_not_found", "\u4eba\u8bbe\u6c89\u6dc0\u4efb\u52a1\u4e0d\u5b58\u5728")
        if run["status"] in {"review_ready", "saved"}:
            return self.get_distillation_run(run_id, include_chunks=True)
        version_id = run["version_id"]
        stage_detail = loads(run.get("stage_json"), {})
        if not isinstance(stage_detail, dict):
            stage_detail = {}
        run_mode = str(stage_detail.get("mode", "")).strip()
        caller = "persona.review.run" if run_mode == "reply_review_synthesis" else "persona.distillation.run"

        def stage_payload(message: str) -> dict[str, Any]:
            payload = dict(stage_detail)
            payload["message"] = message
            payload["mode"] = run_mode or payload.get("mode") or "persona_distillation"
            return payload

        skill_service = SkillService(self.database_url)
        skill = skill_service.require_enabled(version_id, PERSONA_STYLE_SKILL_KEY)
        trace_id = new_id("skilltrace")
        start = time.perf_counter()
        self._update_run(
            run_id,
            status="extracting",
            stage="extracting",
            progress=10,
            started_at=now_iso(),
            stage_json=stage_payload(
                "\u6b63\u5728\u6574\u7406\u4eba\u5de5\u8bc4\u6d4b\u8bb0\u5f55\u3002"
                if run_mode == "reply_review_synthesis"
                else "\u6b63\u5728\u5207\u5206\u8bed\u6599\u5e76\u63d0\u53d6\u8868\u8fbe\u7279\u5f81\u3002"
            ),
        )
        try:
            chunks = self._list_distillation_chunks(run_id)
            extracted = []
            total = max(len(chunks), 1)
            for index, chunk in enumerate(chunks, start=1):
                extraction_meta = chunk.get("extraction") if isinstance(chunk.get("extraction"), dict) else {}
                if run_mode == "reply_review_synthesis":
                    review_meta = extraction_meta.get("review") if isinstance(extraction_meta.get("review"), dict) else {}
                    reply_text = str(extraction_meta.get("replyText") or chunk["content"]).strip()
                    extraction = _extract_chunk_signals(reply_text, chunk["source_type"], run["blogger_name"])
                    comment = str(review_meta.get("comment", "")).strip()
                    suggestion = str(review_meta.get("suggestion", "")).strip()
                    issue_types = _as_string_list(review_meta.get("issueTypes"))[:8]
                    rating = int(review_meta.get("rating", 0) or 0)
                    extraction["sourceType"] = "review_reply"
                    extraction["replyText"] = reply_text
                    extraction["review"] = {
                        "rating": rating,
                        "comment": comment,
                        "suggestion": suggestion,
                        "issueTypes": issue_types,
                    }
                    extraction["conversationId"] = str(extraction_meta.get("conversationId", "")).strip()
                    extraction["messageId"] = str(extraction_meta.get("messageId", "")).strip()
                    extraction["traceId"] = str(extraction_meta.get("traceId", "")).strip()
                    review_notes = [f"\u8bc4\u5206\uff1a{rating}/5"]
                    if comment:
                        review_notes.append(f"\u8bc4\u8bed\uff1a{comment}")
                    if suggestion:
                        review_notes.append(f"\u5efa\u8bae\uff1a{suggestion}")
                    if issue_types:
                        issue_text = "、".join(issue_types)
                        review_notes.append(f"\u95ee\u9898\u70b9\uff1a{issue_text}")
                    extraction["reviewNotes"] = _unique_texts(review_notes)
                    if rating >= 4:
                        extraction.setdefault("styleSignals", []).insert(0, "\u8bc4\u6d4b\u8ba4\u53ef\u5f53\u524d\u56de\u590d\u65b9\u5411")
                    elif rating <= 2:
                        extraction.setdefault("personalitySignals", []).insert(0, "\u8bc4\u6d4b\u6307\u51fa\u5f53\u524d\u56de\u590d\u504f\u79bb\u4eba\u8bbe")
                else:
                    extraction = _extract_chunk_signals(chunk["content"], chunk["source_type"], run["blogger_name"])
                extracted.append({**chunk, "extraction": extraction})
                self._update_chunk(chunk["chunk_id"], "extracted", extraction)
                self._update_run(
                    run_id,
                    status="extracting",
                    stage="extracting",
                    progress=min(60, 10 + int(index / total * 50)),
                    stage_json=stage_payload(
                        f"\u5df2\u6574\u7406 {index}/{total} \u6761\u8bc4\u6d4b\u8bb0\u5f55\u3002"
                        if run_mode == "reply_review_synthesis"
                        else f"\u5df2\u63d0\u53d6 {index}/{total} \u4e2a\u8bed\u6599\u7247\u6bb5\u3002"
                    ),
                )

            self._update_run(
                run_id,
                status="synthesizing",
                stage="synthesizing",
                progress=70,
                stage_json=stage_payload(
                    "\u6b63\u5728\u6839\u636e\u8bc4\u6d4b\u610f\u89c1\u751f\u6210\u6c89\u6dc0\u7ed3\u679c\u3002"
                    if run_mode == "reply_review_synthesis"
                    else "\u6b63\u5728\u8c03\u7528\u5f53\u524d\u542f\u7528\u6a21\u578b\u7efc\u5408\u4eba\u8bbe\u9884\u89c8\u3002"
                ),
            )
            generated, model_result = self._generate_from_distillation_run(run, extracted)
            generated = _attach_distillation_explanations(generated, extracted)
            PersonaFacetService(self.database_url).create_from_persona_result(
                version_id,
                str(run["blogger_name"]),
                generated["persona_result"],
                generated["persona_insights"],
                source_kind=run_mode or "persona_distillation",
                source_run_id=run_id,
                status="review_ready",
            )
            call = skill_service.record_call(
                {
                    "version_id": version_id,
                    "skill_key": PERSONA_STYLE_SKILL_KEY,
                    "caller": caller,
                    "input_summary": (
                        f"run={run_id}; blogger={run['blogger_name']}; chunks={len(chunks)}; "
                        f"source_chars={run['source_chars']}"
                    ),
                    "output_summary": (
                        f"style={len(generated['persona_result'].get('style', []))}; "
                        f"mental_models={len(generated['persona_result'].get('mentalModels', []))}; "
                        f"heuristics={len(generated['persona_result'].get('decisionHeuristics', []))}; "
                        f"memory_candidates={len(generated['persona_result'].get('memoryCandidates', []))}; "
                        f"memory_index={len(generated['persona_insights'].get('memoryIndex', []))}; "
                        f"evidence_bindings={len(generated['persona_result'].get('evidenceBindings', []))}; "
                        f"source_quality={generated['persona_insights'].get('sourceQuality', {}).get('averageScore', 0)}"
                    ),
                    "status": "success",
                    "trace_id": trace_id,
                    "latency_ms": model_result.latency_ms or elapsed_ms(start),
                    "metadata": {
                        "run_id": run_id,
                        "model_provider": model_result.provider,
                        "model": model_result.model,
                        "skill_id": skill["skill_id"],
                        "chunk_count": len(chunks),
                        "mode": run_mode or "persona_distillation",
                    },
                }
            )
            generated["model"] = {
                "provider": model_result.provider,
                "name": model_result.model,
                "latency_ms": model_result.latency_ms,
            }
            generated["skill"] = {
                "skill_key": PERSONA_STYLE_SKILL_KEY,
                "skill_call_id": call["skill_call_id"],
                "status": skill["status"],
            }
            now = now_iso()
            final_message = (
                "\u8bc4\u6d4b\u6c89\u6dc0\u7ed3\u679c\u5df2\u751f\u6210\uff0c\u7b49\u5f85\u7528\u6237\u5ba1\u6838\u4fdd\u5b58\u3002"
                if run_mode == "reply_review_synthesis"
                else "\u4eba\u8bbe\u9884\u89c8\u5df2\u751f\u6210\uff0c\u7b49\u5f85\u7528\u6237\u786e\u8ba4\u4fdd\u5b58\u3002"
            )
            with connect(self.database_url) as conn:
                conn.execute(
                    """
                    UPDATE persona_distillation_run
                    SET status = 'review_ready', stage = 'review_ready', progress = 100,
                        result_json = ?, insights_json = ?, stage_json = ?, error_message = '',
                        skill_call_id = ?, updated_at = ?, completed_at = ?
                    WHERE run_id = ?
                    """,
                    (
                        dumps(generated["persona_result"]),
                        dumps(generated["persona_insights"]),
                        dumps(stage_payload(final_message)),
                        call["skill_call_id"],
                        now,
                        now,
                        run_id,
                    ),
                )
                conn.commit()
            return self.get_distillation_run(run_id, include_chunks=True)
        except ServiceError as exc:
            skill_service.record_call(
                {
                    "version_id": version_id,
                    "skill_key": PERSONA_STYLE_SKILL_KEY,
                    "caller": caller,
                    "input_summary": f"run={run_id}; blogger={run['blogger_name']}",
                    "output_summary": exc.message,
                    "status": "failed",
                    "trace_id": trace_id,
                    "latency_ms": elapsed_ms(start),
                    "metadata": {"run_id": run_id, "error": exc.code, "mode": run_mode or "persona_distillation"},
                }
            )
            self._update_run(
                run_id,
                status="failed",
                stage="failed",
                progress=100,
                error_message=exc.message,
                completed_at=now_iso(),
                stage_json=stage_payload(exc.message),
            )
            raise
        except Exception as exc:
            message = (
                f"\u8bc4\u6d4b\u6c89\u6dc0\u5931\u8d25\uff1a{exc}"
                if run_mode == "reply_review_synthesis"
                else f"\u4eba\u8bbe\u6c89\u6dc0\u5931\u8d25\uff1a{exc}"
            )
            skill_service.record_call(
                {
                    "version_id": version_id,
                    "skill_key": PERSONA_STYLE_SKILL_KEY,
                    "caller": caller,
                    "input_summary": f"run={run_id}; blogger={run['blogger_name']}",
                    "output_summary": str(exc),
                    "status": "failed",
                    "trace_id": trace_id,
                    "latency_ms": elapsed_ms(start),
                    "metadata": {"run_id": run_id, "error": str(exc), "mode": run_mode or "persona_distillation"},
                }
            )
            self._update_run(
                run_id,
                status="failed",
                stage="failed",
                progress=100,
                error_message=message,
                completed_at=now_iso(),
                stage_json=stage_payload(message),
            )
            raise ServiceError(502, "persona_distillation_failed", message) from exc

    def _generate_from_review_run(
        self,
        run: dict[str, Any],
        chunks: list[dict[str, Any]],
    ) -> tuple[dict[str, Any], Any]:
        client = self._active_distillation_client()
        blogger_name = str(run["blogger_name"]).strip()
        stage_detail = loads(run.get("stage_json"), {})
        current = self.current()
        current_insights = self.insights()
        current_summary = {
            "name": current.get("name", ""),
            "identity": current.get("identity", ""),
            "source": current.get("source", ""),
            "updated_at": current.get("updated_at", ""),
        }
        insight_summary = {
            "languageStyle": current_insights.get("languageStyle", {}),
            "memoryIndex": (current_insights.get("memoryIndex") or [])[:8],
            "baseMemory": current_insights.get("baseMemory", {}),
            "distillationMethod": current_insights.get("distillationMethod", {}),
            "qualityChecklist": current_insights.get("qualityChecklist", {}),
        }
        review_briefs = []
        for chunk in chunks[:24]:
            review_briefs.append(_compact_distillation_chunk_for_prompt(chunk, preview_limit=260))
        source_mode = "\u4eba\u8bbe\u8bc4\u6d4b\u6c89\u6dc0"
        skill_context = GenerationSkillService().prompt_payload("persona_consolidation")
        messages = [
            {
                "role": "system",
                "content": (
                    "优先遵守用户消息中的 persona_consolidation Skill 文件；如果 Skill 未加载，再使用本条内置规则兜底。"
                    "You refine a creator persona after human evaluation. "
                    "Do not invent a new character. Use the human ratings, comments, suggestions, "
                    "the current persona, and the conversation sample to make the target creator sound more authentic. "
                    "Preserve expression DNA that evaluators approved, fix repeated mismatch points, "
                    "and never copy the speech style of non-target roles. Return only JSON."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Skill 文件上下文 JSON：\n{dumps(skill_context)}\n\n"
                    f"Target creator: {blogger_name}\n\n"
                    f"Current persona summary:\n{dumps(current_summary)}\n\n"
                    f"Current distilled insights summary:\n{dumps(insight_summary)}\n\n"
                    f"Review profile raw excerpt:\n{run['profile'][:1800]}\n\n"
                    f"Conversation transcript excerpt:\n{run['dialogue_samples'][:4000]}\n\n"
                    f"Review task metadata:\n{dumps(stage_detail)}\n\n"
                    f"Human evaluation chunks JSON:\n{dumps(review_briefs)}\n\n"
                    "Task requirements:\n"
                    "1. Write all persona content in Chinese.\n"
                    "2. Prefer human suggestions over automatic guesses.\n"
                    "3. Keep approved reply traits and fix low-rated mismatch points.\n"
                    "4. The result must be directly usable for future chat simulation.\n"
                    "5. Keep arrays short, maximum 8 items each.\n\n"
                    "Return this JSON shape exactly:"
                    '{"persona_result":{"identity":"","character":[],"style":[],"preferences":[],'
                    '"mentalModels":[{"name":"","summary":"","evidence":[],"usage":"","limitation":"","confidence":"high"}],'
                    '"decisionHeuristics":[{"rule":"","scenario":"","evidence":[],"confidence":"high"}],'
                    '"interactionPatterns":[{"relationshipType":"","triggerType":"","responseMode":"","evidence":[],"confidence":"high"}],'
                    '"antiPatterns":[],"tensions":[{"tension":"","evidence":[],"handling":""}],'
                    '"boundaries":[],"memoryCandidates":[]},'
                    '"persona_insights":{"languageStyle":{"tone":[],"patterns":[],"emotions":[],"rhythm":"",'
                    '"forbidden":[],"sentenceFingerprint":{"avgSentenceLength":"","questionRatio":"",'
                    '"analogyDensity":"","firstPersonUsage":"","certaintyLevel":"","transitionHabits":""},'
                    '"signaturePhrases":[],"styleTags":[]},"memoryIndex":[{"category":"","keywords":[],'
                    '"importance":"high","sourceSummary":""}],"baseMemory":{"background":"","domain":"",'
                    '"values":[],"commonTopics":[],"interactionStyle":""},"distillationMethod":{"sourceMode":"review_feedback_distillation",'
                    '"evidenceQuality":"","phases":[],"tripleVerification":"","roleSeparation":""},'
                    '"qualityChecklist":{"mentalModelsCount":"","evidenceCoverage":"","uncertaintyNotes":[],"sourceWarnings":[]}}}'
                ),
            },
        ]
        result = client.complete(messages, classify_safety(source_mode))
        parsed = _extract_json(result.content)
        normalized = self._normalize_generated_persona(parsed, blogger_name)
        distillation_method = normalized["persona_insights"].setdefault("distillationMethod", {})
        distillation_method["sourceMode"] = source_mode
        if not distillation_method.get("phases"):
            distillation_method["phases"] = [
                "\u6c47\u603b\u4eba\u5de5\u8bc4\u6d4b\u5efa\u8bae",
                "\u5bf9\u7167\u5f53\u524d\u4eba\u8bbe\u4fee\u6b63\u504f\u5dee",
                "\u4fdd\u7559\u88ab\u8ba4\u53ef\u7684\u8868\u8fbe DNA",
                "\u751f\u6210\u53ef\u76f4\u63a5\u7528\u4e8e\u540e\u7eed\u804a\u5929\u7684\u65b0\u7248\u672c\u4eba\u8bbe",
            ]
        if not str(distillation_method.get("evidenceQuality", "")).strip():
            distillation_method["evidenceQuality"] = "\u57fa\u4e8e\u4eba\u5de5\u8bc4\u6d4b\u8bb0\u5f55\u548c\u5f53\u524d\u5bf9\u8bdd\u6837\u672c\u91cd\u65b0\u6574\u5408"
        distillation_method["roleSeparation"] = "\u8bc4\u6d4b\u53ea\u7528\u4e8e\u4fee\u6b63\u76ee\u6807\u535a\u4e3b\u7684\u4eba\u8bbe\u8868\u8fbe\uff0c\u4e0d\u628a\u5176\u4ed6\u89d2\u8272\u53e3\u543b\u5199\u8fdb\u76ee\u6807\u4eba\u8bbe\u3002"
        quality_checklist = normalized["persona_insights"].setdefault("qualityChecklist", {})
        if not _as_string_list(quality_checklist.get("uncertaintyNotes")):
            quality_checklist["uncertaintyNotes"] = ["\u8bc4\u6d4b\u4f18\u5148\u7ea7\u9ad8\u4e8e\u81ea\u52a8\u731c\u6d4b\uff0c\u672a\u88ab\u8bc4\u6d4b\u6307\u51fa\u7684\u7ec6\u8282\u4e0d\u5f3a\u884c\u8865\u5168\u3002"]
        return normalized, result

    def _generate_from_distillation_run(
        self,
        run: dict[str, Any],
        chunks: list[dict[str, Any]],
    ) -> tuple[dict[str, Any], Any]:
        stage_detail = loads(run.get("stage_json"), {})
        if isinstance(stage_detail, dict):
            if stage_detail.get("mode") == "global_consolidation":
                return self._generate_from_consolidation_run(run, chunks)
            if stage_detail.get("mode") == "reply_review_synthesis":
                return self._generate_from_review_run(run, chunks)

        client = self._active_distillation_client()
        blogger_name = str(run["blogger_name"]).strip()
        extracted_briefs = []
        for chunk in chunks[:18]:
            extracted_briefs.append(_compact_distillation_chunk_for_prompt(chunk))
        source_treatment = _summarize_persona_source_treatment(run.get("dialogue_samples", ""), blogger_name)
        skill_context = GenerationSkillService().prompt_payload(PERSONA_STYLE_SKILL_KEY)
        messages = [
            {
                "role": "system",
                "content": (
                    "优先遵守用户消息中的 persona_style_extraction Skill 文件；如果 Skill 未加载，再使用本条内置规则兜底。"
                    "你是自媒体创作者人设蒸馏助手。请根据用户提供的博主资料和分块提取结果，"
                    "提取可用于 AI 人设模拟的身份、表达 DNA、心智模型、决策启发式、触发反应模式、"
                    "记忆索引和诚实边界。博主名称是唯一目标人物，其他角色只作为触发器和场景上下文，"
                    "不得把其他角色的口吻、价值观、口头禅混入目标人设。只使用输入里出现的事实；"
                    "性格和说话方式可以推断，但必须标注证据强弱。不要编造出生地、家庭、关系、成就或价值观。"
                    "只返回 JSON 对象，不要 Markdown，不要额外解释。"
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Skill 文件上下文 JSON：\n{dumps(skill_context)}\n\n"
                    f"博主名称：{blogger_name}\n\n"
                    f"博主个人信息：\n{run['profile'][:1800]}\n\n"
                    f"素材预处理统计 JSON：\n{dumps(source_treatment)}\n\n"
                    f"紧凑切块信号 JSON：\n{dumps(extracted_briefs)}\n\n"
                    "蒸馏要求：\n"
                    "1. 先区分明确资料事实和从对话中推断的表达/性格习惯。\n"
                    f"2. 只学习「{blogger_name}」的台词；老婆、路人、服务员、AI 导航等只作为触发器。\n"
                    "3. 表达 DNA 要包含语气、句式、节奏、情绪、口头模式、禁用/少用表达。\n"
                    "4. 触发反应模式要总结「关系类型 + 别人如何刺激/提问/调侃」以及目标人物如何接梗、反驳、破防、转移、升华。\n"
                    "5. 心智模型需要满足：跨话题复现、有生成力、有区分度；证据不足时降级为决策启发式。\n"
                    "6. 保留内在张力和反模式，不要把矛盾强行抹平。\n"
                    "7. 如果资料太少、角色混杂或转写噪声多，要在 uncertaintyNotes 或 sourceWarnings 里明确说明。\n"
                    "8. 为了稳定生成，所有数组最多 6 条，每条尽量短；identity 必须是字符串，不要返回数组。\n\n"
                    "9. 输出两层人设：publicPersona 是可进入默认审核草稿的公开视频人设；dailyPersonaCandidates 是可能受到脚本、镜头表达或剪辑影响的日常人格推断，必须保持 pending 和待人工确认。\n"
                    "10. 自然互动和跨场景重复反应使用高权重；镜头表达和严肃场景使用中权重；商业口播、品牌参数、合说台词使用低权重。商业口播只能学习表达节奏，不得沉淀产品事实或日常人格。\n"
                    "11. 在 sourceTreatment 中统计素材处理结果；其他角色只作为触发上下文，转写噪声要排除或警告。\n\n"
                    "请返回如下 JSON，字段必须完整："
                    '{"persona_result":{"identity":"","character":[],"style":[],"preferences":[],'
                    '"mentalModels":[{"name":"","summary":"","evidence":[],"usage":"","limitation":"","confidence":"高|中|低"}],'
                    '"decisionHeuristics":[{"rule":"","scenario":"","evidence":[],"confidence":"高|中|低"}],'
                    '"interactionPatterns":[{"relationshipType":"","triggerType":"","responseMode":"","evidence":[],"confidence":"高|中|低"}],'
                    '"antiPatterns":[],"tensions":[{"tension":"","evidence":[],"handling":""}],'
                    '"boundaries":[],"memoryCandidates":[],"publicPersona":{"summary":"","style":[],"interactionPatterns":[],'
                    '"seriousMode":[],"antiPatterns":[],"boundaries":[]},"dailyPersonaCandidates":[{"candidate_id":"","trait":"",'
                    '"evidence":[],"reason":"","risk":"","confidence":"高|中|低","status":"pending","edited_trait":""}]},'
                    '"persona_insights":{"languageStyle":{"tone":[],"patterns":[],"emotions":[],"rhythm":"",'
                    '"forbidden":[],"sentenceFingerprint":{"avgSentenceLength":"","questionRatio":"",'
                    '"analogyDensity":"","firstPersonUsage":"","certaintyLevel":"","transitionHabits":""},'
                    '"signaturePhrases":[],"styleTags":[]},"memoryIndex":[{"category":"","keywords":[],'
                    '"importance":"高|中|低","sourceSummary":""}],"baseMemory":{"background":"","domain":"",'
                    '"values":[],"commonTopics":[],"interactionStyle":""},"distillationMethod":{"sourceMode":"用户粘贴资料",'
                    '"evidenceQuality":"","phases":[],"tripleVerification":"","roleSeparation":""},'
                    '"qualityChecklist":{"mentalModelsCount":"","evidenceCoverage":"","uncertaintyNotes":[],"sourceWarnings":[]},'
                    '"sourceTreatment":{"naturalInteractionCount":0,"cameraPresentationCount":0,"commercialReadCount":0,'
                    '"coSpeechCount":0,"otherRoleCount":0,"noiseCount":0,"seriousSceneCount":0,"warnings":[]}}}'
                ),
            },
        ]
        result = client.complete(messages, classify_safety("人设沉淀"))
        parsed = _extract_json(result.content)
        normalized = self._normalize_generated_persona(parsed, blogger_name)
        normalized["persona_insights"]["sourceTreatment"] = _merge_source_treatment(
            normalized["persona_insights"].get("sourceTreatment", {}),
            source_treatment,
        )
        return normalized, result

    def _generate_from_consolidation_run(
        self,
        run: dict[str, Any],
        chunks: list[dict[str, Any]],
    ) -> tuple[dict[str, Any], Any]:
        client = self._active_distillation_client()
        blogger_name = str(run["blogger_name"]).strip()
        stage_detail = loads(run.get("stage_json"), {})
        extracted_briefs = []
        for chunk in chunks[:24]:
            extracted_briefs.append(_compact_distillation_chunk_for_prompt(chunk, preview_limit=260))
        skill_context = GenerationSkillService().prompt_payload("persona_consolidation")
        messages = [
            {
                "role": "system",
                "content": (
                    "优先遵守用户消息中的 persona_consolidation Skill 文件；如果 Skill 未加载，再使用本条内置规则兜底。"
                    "你是自媒体创作者人设的全局再蒸馏助手。你的目标不是平均化每一批结果，"
                    "而是让目标人物在后续聊天中越来越像真实本人：保留跨批次反复出现的表达 DNA，"
                    "放大有证据的独特反应方式，合并同义结论，删除重复和空泛标签。"
                    "博主名称是唯一目标人物，老婆、兄弟、朋友、粉丝、路人、妈妈、爸爸、品牌方等其他角色"
                    "只作为触发器和场景上下文，不能把他们的价值观或口吻混入目标人物。"
                    "只使用输入里出现过的事实；可以推断表达习惯和反应模式，但必须用证据和置信度约束。"
                    "如果多批结果有冲突，要按证据频率、跨场景稳定性和最近确认结果综合判断，"
                    "不确定的内容写进 uncertaintyNotes 或 sourceWarnings。只返回 JSON 对象，不要 Markdown。"
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Skill 文件上下文 JSON：\n{dumps(skill_context)}\n\n"
                    f"目标博主：{blogger_name}\n\n"
                    f"全局整理统计：\n{dumps(stage_detail.get('stats', {}))}\n\n"
                    f"多批沉淀资料 JSON：\n{dumps(extracted_briefs)}\n\n"
                    "请完成一次“统一人设整理”：\n"
                    "1. 汇总所有已确认批次，形成当前最稳定的人设版本。\n"
                    "2. 对语言风格按证据强度排序：重复出现、跨场景出现、目标人物本人台词出现的优先。\n"
                    "3. 对心智模型、决策启发式、触发反应模式做去重合并，保留最具体、最有生成力的说法。\n"
                    "4. 保留独特口头禅、句式节奏、被调侃时的接梗方式、不同身份触发下的反应差异。\n"
                    "5. 不要为了整洁把锋利特征磨平；如果一个特征只在少数强证据场景出现，可以保留但标为中/低置信度。\n"
                    "6. 产物要能直接用于聊天模拟，让 AI 更像目标人物，而不是像一份普通人物简介。\n"
                    "7. 所有数组最多 8 条，每条尽量短；identity 必须是字符串，不要返回数组。\n\n"
                    "返回 JSON，字段必须完整："
                    '{"persona_result":{"identity":"","character":[],"style":[],"preferences":[],'
                    '"mentalModels":[{"name":"","summary":"","evidence":[],"usage":"","limitation":"","confidence":"高|中|低"}],'
                    '"decisionHeuristics":[{"rule":"","scenario":"","evidence":[],"confidence":"高|中|低"}],'
                    '"interactionPatterns":[{"relationshipType":"","triggerType":"","responseMode":"","evidence":[],"confidence":"高|中|低"}],'
                    '"antiPatterns":[],"tensions":[{"tension":"","evidence":[],"handling":""}],'
                    '"boundaries":[],"memoryCandidates":[]},'
                    '"persona_insights":{"languageStyle":{"tone":[],"patterns":[],"emotions":[],"rhythm":"",'
                    '"forbidden":[],"sentenceFingerprint":{"avgSentenceLength":"","questionRatio":"",'
                    '"analogyDensity":"","firstPersonUsage":"","certaintyLevel":"","transitionHabits":""},'
                    '"signaturePhrases":[],"styleTags":[]},"memoryIndex":[{"category":"","keywords":[],'
                    '"importance":"高|中|低","sourceSummary":""}],"baseMemory":{"background":"","domain":"",'
                    '"values":[],"commonTopics":[],"interactionStyle":""},"distillationMethod":{"sourceMode":"多批已确认结果全局再蒸馏",'
                    '"evidenceQuality":"","phases":[],"tripleVerification":"","roleSeparation":""},'
                    '"qualityChecklist":{"mentalModelsCount":"","evidenceCoverage":"","uncertaintyNotes":[],"sourceWarnings":[]}}}'
                ),
            },
        ]
        result = client.complete(messages, classify_safety("全局人设再蒸馏"))
        parsed = _extract_json(result.content)
        normalized = self._normalize_generated_persona(parsed, blogger_name)
        normalized["persona_insights"]["distillationMethod"]["sourceMode"] = "多批已确认结果全局再蒸馏"
        if not normalized["persona_insights"]["distillationMethod"]["phases"]:
            normalized["persona_insights"]["distillationMethod"]["phases"] = [
                "汇总已确认批次",
                "合并语言风格和心智模型",
                "去重触发反应模式",
                "按证据强度生成统一人设",
            ]
        normalized["persona_insights"]["distillationMethod"]["roleSeparation"] = (
            "目标博主台词作为学习对象，其他角色只作为触发器和场景上下文。"
        )
        return normalized, result

    def _get_distillation_run_row(self, run_id: str) -> dict[str, Any] | None:
        with connect(self.database_url) as conn:
            row = conn.execute("SELECT * FROM persona_distillation_run WHERE run_id = ?", (run_id,)).fetchone()
        return row_to_dict(row)

    def _decode_distillation_run(self, run: dict[str, Any]) -> dict[str, Any]:
        result = loads(run.get("result_json"), {})
        insights = loads(run.get("insights_json"), {})
        stage_detail = loads(run.get("stage_json"), {})
        return {
            "run_id": run.get("run_id", ""),
            "version_id": run.get("version_id", ""),
            "blogger_name": run.get("blogger_name", ""),
            "status": run.get("status", ""),
            "stage": run.get("stage", ""),
            "progress": int(run.get("progress", 0)),
            "source_chars": int(run.get("source_chars", 0)),
            "chunk_count": int(run.get("chunk_count", 0)),
            "model": {"provider": run.get("model_provider", ""), "name": run.get("model", "")},
            "error_message": run.get("error_message", ""),
            "skill_call_id": run.get("skill_call_id", ""),
            "stage_detail": stage_detail if isinstance(stage_detail, dict) else {},
            "persona_result": result if isinstance(result, dict) and result else None,
            "persona_insights": insights if isinstance(insights, dict) and insights else None,
            "created_at": run.get("created_at", ""),
            "updated_at": run.get("updated_at", ""),
            "started_at": run.get("started_at", ""),
            "completed_at": run.get("completed_at", ""),
        }

    def _list_distillation_chunks(self, run_id: str) -> list[dict[str, Any]]:
        with connect(self.database_url) as conn:
            rows = conn.execute(
                """
                SELECT chunk_id, run_id, version_id, source_type, chunk_no, content, checksum,
                       token_estimate, extraction_json, status, created_at, updated_at
                FROM persona_source_chunk
                WHERE run_id = ?
                ORDER BY chunk_no ASC
                """,
                (run_id,),
            ).fetchall()
        chunks = rows_to_dicts(rows)
        for chunk in chunks:
            extraction = loads(chunk.get("extraction_json"), {})
            chunk["extraction"] = extraction if isinstance(extraction, dict) else {}
        return chunks

    def _update_chunk(self, chunk_id: str, status: str, extraction: dict[str, Any]) -> None:
        now = now_iso()
        with connect(self.database_url) as conn:
            conn.execute(
                """
                UPDATE persona_source_chunk
                SET status = ?, extraction_json = ?, updated_at = ?
                WHERE chunk_id = ?
                """,
                (status, dumps(extraction), now, chunk_id),
            )
            conn.commit()

    def _update_run(self, run_id: str, **fields: Any) -> None:
        allowed = {
            "status",
            "stage",
            "progress",
            "result_json",
            "insights_json",
            "stage_json",
            "error_message",
            "skill_call_id",
            "started_at",
            "completed_at",
        }
        updates = []
        values: list[Any] = []
        for key, value in fields.items():
            if key not in allowed:
                continue
            updates.append(f"{key} = ?")
            values.append(dumps(value) if key == "stage_json" and isinstance(value, (dict, list)) else value)
        updates.append("updated_at = ?")
        values.append(now_iso())
        values.append(run_id)
        with connect(self.database_url) as conn:
            conn.execute(f"UPDATE persona_distillation_run SET {', '.join(updates)} WHERE run_id = ?", values)
            conn.commit()

    def save(self, payload: dict[str, Any]) -> dict[str, Any]:
        require_fields(payload, ["blogger_name", "profile", "dialogue_samples", "persona_result", "persona_insights"])
        version = VersionService(self.database_url).active_version()
        version_id = version["version_id"]
        skill_service = SkillService(self.database_url)
        blogger_name = str(payload["blogger_name"]).strip()
        profile = str(payload["profile"]).strip()
        dialogue_samples = str(payload["dialogue_samples"]).strip()
        source_run_id = str(payload.get("source_run_id", "")).strip()
        source_kind = str(payload.get("source_kind", "persona_confirmed")).strip() or "persona_confirmed"
        persona_result = dict(payload["persona_result"]) if isinstance(payload["persona_result"], dict) else payload["persona_result"]
        persona_insights = payload["persona_insights"]
        if not isinstance(persona_result, dict) or not isinstance(persona_insights, dict):
            raise ServiceError(400, "invalid_persona_payload", "人设结果格式不正确")
        daily_candidates = [
            _normalize_daily_persona_candidate(item, index, allow_review_status=True)
            for index, item in enumerate(_as_dict_list(persona_result.get("dailyPersonaCandidates")))
            if str(item.get("trait", "")).strip()
        ]
        persona_result["dailyPersonaCandidates"] = daily_candidates
        persona_result["acceptedDailyPersonaTraits"] = [
            str(item.get("edited_trait") or item.get("trait", "")).strip()
            for item in daily_candidates
            if item.get("status") == "accepted" and str(item.get("edited_trait") or item.get("trait", "")).strip()
        ]

        personas = PersonaService(self.database_url)
        personas.create_persona(
            {
                "version_id": version_id,
                "profile_type": "current_blogger",
                "content": blogger_name,
                "source": "ai_generated:confirmed",
                "confidence": 1.0,
            }
        )
        personas.create_persona(
            {
                "version_id": version_id,
                "profile_type": "basic",
                "content": f"{blogger_name}：{persona_result.get('identity') or profile}",
                "source": "ai_generated:confirmed",
                "confidence": 0.85,
            }
        )
        personas.create_persona(
            {
                "version_id": version_id,
                "profile_type": "language_style",
                "content": dumps(persona_result.get("style", [])),
                "source": "ai_generated:confirmed",
                "confidence": 0.85,
            }
        )
        personas.create_persona(
            {
                "version_id": version_id,
                "profile_type": "generated_result",
                "content": dumps(persona_result),
                "source": "ai_generated:confirmed",
                "confidence": 0.85,
            }
        )
        personas.create_persona(
            {
                "version_id": version_id,
                "profile_type": "generated_insights",
                "content": dumps(persona_insights),
                "source": "ai_generated:confirmed",
                "confidence": 0.85,
            }
        )
        personas.import_corpus(
            {
                "version_id": version_id,
                "source": f"blogger_dialogue:{blogger_name}",
                "content": dialogue_samples,
            }
        )

        memory = MemoryService(self.database_url)
        style_index = memory.ensure_index(version_id, "language_style", "语言风格", "AI generated language style")
        language_style = persona_insights.get("languageStyle", {}) if isinstance(persona_insights.get("languageStyle"), dict) else {}
        style_items = _as_string_list(persona_result.get("style"))
        for label, key in {
            "语气": "tone",
            "表达模式": "patterns",
            "情绪底色": "emotions",
            "禁用表达": "forbidden",
            "标志性表达": "signaturePhrases",
            "风格标签": "styleTags",
        }.items():
            style_items.extend([f"{label}: {value}" for value in _as_string_list(language_style.get(key))])
        if language_style.get("rhythm"):
            style_items.append(f"节奏: {language_style['rhythm']}")
        sentence_fingerprint = (
            language_style.get("sentenceFingerprint")
            if isinstance(language_style.get("sentenceFingerprint"), dict)
            else {}
        )
        for key, title in {
            "avgSentenceLength": "平均句长",
            "questionRatio": "疑问句比例",
            "analogyDensity": "类比密度",
            "firstPersonUsage": "第一人称使用",
            "certaintyLevel": "确定性语气",
            "transitionHabits": "转折习惯",
        }.items():
            if sentence_fingerprint.get(key):
                style_items.append(f"{title}: {sentence_fingerprint[key]}")
        for item in style_items[:20]:
            memory.create_memory_item(
                {
                    "version_id": version_id,
                    "memory_index_id": style_index["memory_index_id"],
                    "category": "style",
                    "topic": "语言风格",
                    "content": str(item),
                    "source_type": "ai_generated",
                    "trust_level": "user_confirmed",
                }
            )
        mental_index = memory.ensure_index(version_id, "mental_models", "心智模型", "AI generated persona thinking patterns")
        for item in _as_dict_list(persona_result.get("mentalModels"))[:7]:
            content = _format_memory_parts(
                [
                    ("模型", item.get("name")),
                    ("说明", item.get("summary")),
                    ("证据", _as_string_list(item.get("evidence"))),
                    ("使用场景", item.get("usage")),
                    ("局限", item.get("limitation")),
                    ("置信度", item.get("confidence")),
                ]
            )
            if content:
                memory.create_memory_item(
                    {
                        "version_id": version_id,
                        "memory_index_id": mental_index["memory_index_id"],
                        "category": "mental_model",
                        "topic": str(item.get("name") or blogger_name),
                        "content": content,
                        "source_type": "ai_generated",
                        "trust_level": "user_confirmed",
                    }
                )
        heuristic_index = memory.ensure_index(version_id, "decision_heuristics", "决策启发式", "AI generated persona judging rules")
        for item in _as_dict_list(persona_result.get("decisionHeuristics"))[:10]:
            content = _format_memory_parts(
                [
                    ("规则", item.get("rule")),
                    ("场景", item.get("scenario")),
                    ("证据", _as_string_list(item.get("evidence"))),
                    ("置信度", item.get("confidence")),
                ]
            )
            if content:
                memory.create_memory_item(
                    {
                        "version_id": version_id,
                        "memory_index_id": heuristic_index["memory_index_id"],
                        "category": "decision_heuristic",
                        "topic": str(item.get("rule") or blogger_name)[:80],
                        "content": content,
                        "source_type": "ai_generated",
                        "trust_level": "user_confirmed",
                    }
                )
        interaction_index = memory.ensure_index(
            version_id,
            "interaction_patterns",
            "触发反应模式",
            "AI generated trigger and response patterns",
        )
        for item in _as_dict_list(persona_result.get("interactionPatterns"))[:12]:
            content = _format_memory_parts(
                [
                    ("关系类型", item.get("relationshipType")),
                    ("触发类型", item.get("triggerType")),
                    ("反应方式", item.get("responseMode")),
                    ("证据", _as_string_list(item.get("evidence"))),
                    ("置信度", item.get("confidence")),
                ]
            )
            if content:
                memory.create_memory_item(
                    {
                        "version_id": version_id,
                        "memory_index_id": interaction_index["memory_index_id"],
                        "category": "interaction_pattern",
                        "topic": str(item.get("triggerType") or blogger_name)[:80],
                        "content": content,
                        "source_type": "ai_generated",
                        "trust_level": "user_confirmed",
                    }
                )
        anti_index = memory.ensure_index(version_id, "persona_boundaries", "反模式与边界", "AI generated anti-patterns, tensions and boundaries")
        boundary_items = [f"反模式: {item}" for item in _as_string_list(persona_result.get("antiPatterns"))]
        boundary_items.extend([f"诚实边界: {item}" for item in _as_string_list(persona_result.get("boundaries"))])
        for item in _as_dict_list(persona_result.get("tensions"))[:8]:
            content = _format_memory_parts(
                [
                    ("张力", item.get("tension")),
                    ("证据", _as_string_list(item.get("evidence"))),
                    ("处理方式", item.get("handling")),
                ]
            )
            if content:
                boundary_items.append(content)
        for item in boundary_items[:20]:
            memory.create_memory_item(
                {
                    "version_id": version_id,
                    "memory_index_id": anti_index["memory_index_id"],
                    "category": "persona_boundary",
                    "topic": blogger_name,
                    "content": str(item),
                    "source_type": "ai_generated",
                    "trust_level": "user_confirmed",
                }
            )
        candidate_index = memory.ensure_index(version_id, "memory_candidates", "记忆候选", "AI generated memory candidates")
        for item in persona_result.get("memoryCandidates", [])[:12]:
            memory.create_memory_item(
                {
                    "version_id": version_id,
                    "memory_index_id": candidate_index["memory_index_id"],
                    "category": "memory_candidate",
                    "topic": blogger_name,
                    "content": str(item),
                    "source_type": "ai_generated",
                    "trust_level": "user_confirmed",
                }
            )
        base_index = memory.ensure_index(version_id, "base_memory", "基础记忆库", "AI generated base memory")
        base_memory = persona_insights.get("baseMemory", {})
        for key, title in {
            "background": "人物背景",
            "domain": "内容领域",
            "interactionStyle": "互动方式",
        }.items():
            if base_memory.get(key):
                memory.create_memory_item(
                    {
                        "version_id": version_id,
                        "memory_index_id": base_index["memory_index_id"],
                        "category": "base_memory",
                        "topic": title,
                        "content": str(base_memory[key]),
                        "source_type": "ai_generated",
                        "trust_level": "user_confirmed",
                    }
                )
        approved_facets = PersonaFacetService(self.database_url).create_from_persona_result(
            version_id,
            blogger_name,
            persona_result,
            persona_insights,
            source_kind=source_kind,
            source_run_id=source_run_id,
            status="approved",
        )
        save_call = skill_service.record_call(
            {
                "version_id": version_id,
                "skill_key": PERSONA_STYLE_SKILL_KEY,
                "caller": "persona.save",
                "input_summary": f"blogger={blogger_name}; confirmed_persona=true",
                "output_summary": "已保存人设、语料、语言风格记忆候选与基础记忆库。",
                "status": "success",
                "trace_id": new_id("skilltrace"),
                "metadata": {
                    "style_count": len(style_items),
                    "mental_model_count": len(persona_result.get("mentalModels", [])),
                    "decision_heuristic_count": len(persona_result.get("decisionHeuristics", [])),
                    "interaction_pattern_count": len(persona_result.get("interactionPatterns", [])),
                    "memory_candidate_count": len(persona_result.get("memoryCandidates", [])),
                    "approved_facet_count": len(approved_facets),
                    "base_memory_keys": [key for key, value in base_memory.items() if value],
                },
            }
        )
        return {
            "ok": True,
            "message": "已保存人设，并生成基础语言风格与记忆候选。",
            "version_id": version_id,
            "persona_result": persona_result,
            "persona_insights": persona_insights,
            "insights": persona_insights,
            "approved_facets": approved_facets,
            "skill_call_id": save_call["skill_call_id"],
        }

    def current(self) -> dict[str, Any]:
        version = VersionService(self.database_url).active_version()
        version_id = version["version_id"]
        personas = PersonaService(self.database_url).list_personas(version_id)
        current_profile = next((p for p in reversed(personas) if p.get("profile_type") == "current_blogger"), None)
        generated_basic = next(
            (
                p
                for p in reversed(personas)
                if p.get("profile_type") == "basic" and str(p.get("source", "")).startswith("ai_generated")
            ),
            None,
        )
        result_profile = next((p for p in reversed(personas) if p.get("profile_type") == "generated_result"), None)
        name = ""
        source = ""
        updated_at = ""
        if current_profile and str(current_profile.get("content", "")).strip():
            name = str(current_profile["content"]).strip()
            source = str(current_profile.get("source", ""))
            updated_at = str(current_profile.get("updated_at", current_profile.get("created_at", "")))
        elif generated_basic:
            name = _extract_blogger_name_from_basic(str(generated_basic.get("content", "")))
            source = str(generated_basic.get("source", ""))
            updated_at = str(generated_basic.get("updated_at", generated_basic.get("created_at", "")))
        persona_result = loads(result_profile.get("content"), {}) if result_profile else {}
        identity = ""
        if isinstance(persona_result, dict):
            identity = str(persona_result.get("identity", ""))
        if not identity and generated_basic:
            identity = str(generated_basic.get("content", ""))
        return {
            "version_id": version_id,
            "configured": bool(name),
            "name": name,
            "identity": identity,
            "source": source,
            "updated_at": updated_at,
        }

    def list_reply_evaluations(self, version_id: str, conversation_id: str | None = None) -> list[dict[str, Any]]:
        with connect(self.database_url) as conn:
            if conversation_id:
                rows = conn.execute(
                    """
                    SELECT * FROM persona_reply_evaluation
                    WHERE version_id = ? AND conversation_id = ?
                    ORDER BY created_at ASC
                    """,
                    (version_id, conversation_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM persona_reply_evaluation
                    WHERE version_id = ?
                    ORDER BY created_at DESC
                    """,
                    (version_id,),
                ).fetchall()
        evaluations = rows_to_dicts(rows)
        for evaluation in evaluations:
            evaluation["rating"] = int(evaluation.get("rating", 0) or 0)
            evaluation["issue_types"] = loads(evaluation.get("issue_types"), [])
        return evaluations

    def conversation_review_detail(self, conversation_id: str) -> dict[str, Any]:
        trace = ConversationService(self.database_url).trace(conversation_id)
        conversation = trace["conversation"]
        evaluations = self.list_reply_evaluations(conversation["version_id"], conversation_id)
        return {**trace, "evaluations": evaluations}

    def upsert_reply_evaluation(self, payload: dict[str, Any]) -> dict[str, Any]:
        require_fields(payload, ["conversation_id", "message_id", "rating"])
        conversation_id = str(payload["conversation_id"]).strip()
        message_id = str(payload["message_id"]).strip()
        rating = int(payload.get("rating", 0) or 0)
        if rating < 1 or rating > 5:
            raise ServiceError(400, "invalid_rating", "评分请填写 1 到 5 之间的数值")
        trace = ConversationService(self.database_url).trace(conversation_id)
        conversation = trace["conversation"]
        message = next(
            (
                item
                for item in trace["messages"]
                if item.get("message_id") == message_id and str(item.get("role", "")) == "assistant"
            ),
            None,
        )
        if not message:
            raise ServiceError(404, "reply_not_found", "未找到可评测的 AI 回复")
        issue_types = _unique_texts(_as_string_list(payload.get("issue_types")))
        now = now_iso()
        evaluation_id = new_id("peval")
        existing = None
        with connect(self.database_url) as conn:
            existing = row_to_dict(
                conn.execute(
                    """
                    SELECT * FROM persona_reply_evaluation
                    WHERE conversation_id = ? AND message_id = ?
                    """,
                    (conversation_id, message_id),
                ).fetchone()
            )
            if existing:
                evaluation_id = str(existing.get("evaluation_id", evaluation_id))
                conn.execute(
                    """
                    UPDATE persona_reply_evaluation
                    SET rating = ?, comment = ?, suggestion = ?, issue_types = ?, trace_id = ?,
                        reply_text = ?, message_role = ?, updated_at = ?
                    WHERE conversation_id = ? AND message_id = ?
                    """,
                    (
                        rating,
                        str(payload.get("comment", "")).strip(),
                        str(payload.get("suggestion", "")).strip(),
                        dumps(issue_types),
                        str(conversation.get("trace_id", "")),
                        str(message.get("content", "")),
                        "assistant",
                        now,
                        conversation_id,
                        message_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO persona_reply_evaluation (
                      evaluation_id, version_id, conversation_id, message_id, trace_id,
                      message_role, reply_text, rating, comment, suggestion, issue_types,
                      created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        evaluation_id,
                        conversation["version_id"],
                        conversation_id,
                        message_id,
                        str(conversation.get("trace_id", "")),
                        "assistant",
                        str(message.get("content", "")),
                        rating,
                        str(payload.get("comment", "")).strip(),
                        str(payload.get("suggestion", "")).strip(),
                        dumps(issue_types),
                        now,
                        now,
                    ),
                )
            row = row_to_dict(
                conn.execute(
                    "SELECT * FROM persona_reply_evaluation WHERE evaluation_id = ?",
                    (evaluation_id,),
                ).fetchone()
            )
            conn.commit()
        if not row:
            raise ServiceError(500, "evaluation_save_failed", "保存评测失败")
        row["rating"] = int(row.get("rating", 0) or 0)
        row["issue_types"] = loads(row.get("issue_types"), [])
        return row

    def create_review_distillation_run(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        require_fields(payload, ["conversation_id"])
        version = VersionService(self.database_url).active_version()
        version_id = version["version_id"]
        skill_service = SkillService(self.database_url)
        skill_service.require_enabled(version_id, PERSONA_STYLE_SKILL_KEY)
        provider = ModelProviderService(
            self.database_url,
            getattr(self.settings, "llm_timeout_seconds", 20) if self.settings else 20,
        ).active_provider()
        if not provider:
            raise ServiceError(400, "model_provider_required", "请先配置并启用大模型后再生成评测沉淀。")

        conversation_id = str(payload["conversation_id"]).strip()
        trace = ConversationService(self.database_url).trace(conversation_id)
        conversation = trace["conversation"]
        evaluations = self.list_reply_evaluations(version_id, conversation_id)
        if not evaluations:
            raise ServiceError(400, "empty_review_source", "请先对至少一条回复完成评测。")
        current = self.current()
        current_insights = self.insights()
        dialogue_samples = "\n".join(
            f"{'用户' if str(message.get('role')) == 'user' else 'AI'}：{message.get('content', '')}"
            for message in trace.get("messages", [])
            if str(message.get("role", "")) in {"user", "assistant"}
        )
        profile_context = dumps(
            {
                "current": current,
                "persona_result": current_insights.get("persona_result", {}),
                "languageStyle": current_insights.get("languageStyle", {}),
                "baseMemory": current_insights.get("baseMemory", {}),
                "review_goal": "根据人工评测建议修订人设，让回复更像目标人物，并保留证据边界。",
            }
        )
        review_blocks: list[dict[str, Any]] = []
        for index, evaluation in enumerate(evaluations, start=1):
            review_blocks.append(
                {
                    "index": index,
                    "message_id": evaluation.get("message_id"),
                    "rating": int(evaluation.get("rating", 0) or 0),
                    "comment": str(evaluation.get("comment", "")),
                    "suggestion": str(evaluation.get("suggestion", "")),
                    "issue_types": evaluation.get("issue_types", []),
                    "reply_text": str(evaluation.get("reply_text", "")),
                }
            )

        run_id = new_id("perrun")
        now = now_iso()
        with connect(self.database_url) as conn:
            conn.execute(
                """
                INSERT INTO persona_distillation_run (
                  run_id, version_id, blogger_name, profile, dialogue_samples, status, stage, progress,
                  source_chars, chunk_count, model_provider, model, result_json, insights_json,
                  stage_json, error_message, skill_call_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'queued', 'queued', 0, ?, ?, ?, ?, '{}', '{}', ?, '', '', ?, ?)
                """,
                (
                    run_id,
                    version_id,
                    str(current.get("name") or conversation.get("channel") or "评测沉淀"),
                    profile_context,
                    dialogue_samples,
                    len(profile_context) + len(dialogue_samples),
                    len(review_blocks),
                    str(provider.get("display_name") or provider.get("provider_type") or ""),
                    str(provider.get("model") or ""),
                    dumps(
                        {
                            "message": "评测沉淀任务已创建，等待汇总人工建议。",
                            "mode": "reply_review_synthesis",
                            "conversation_id": conversation_id,
                            "evaluation_count": len(review_blocks),
                        }
                    ),
                    now,
                    now,
                ),
            )
            for index, evaluation in enumerate(evaluations, start=1):
                issue_types = _unique_texts(_as_string_list(evaluation.get("issue_types")))
                reply_text = str(evaluation.get("reply_text", ""))
                comment = str(evaluation.get("comment", "")).strip()
                suggestion = str(evaluation.get("suggestion", "")).strip()
                chunk_content = (
                    f"[第{index}轮评测]\n"
                    f"回复：{reply_text}\n"
                    f"评分：{evaluation.get('rating', 0)}/5\n"
                    f"评价：{comment or '无'}\n"
                    f"建议：{suggestion or '无'}\n"
                    f"问题类型：{'、'.join(issue_types) if issue_types else '无'}"
                )
                conn.execute(
                    """
                    INSERT INTO persona_source_chunk (
                      chunk_id, run_id, version_id, source_type, chunk_no, content, checksum,
                      token_estimate, extraction_json, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
                    """,
                    (
                        new_id("perchunk"),
                        run_id,
                        version_id,
                        "review_reply",
                        index,
                        chunk_content,
                        checksum_text(chunk_content),
                        max(1, len(chunk_content) // 2),
                        dumps(
                            {
                                "summary": comment or suggestion or reply_text[:180],
                                "review": {
                                    "rating": int(evaluation.get("rating", 0) or 0),
                                    "comment": comment,
                                    "suggestion": suggestion,
                                    "issueTypes": issue_types,
                                },
                                "replyText": reply_text,
                                "conversationId": conversation_id,
                                "messageId": evaluation.get("message_id", ""),
                                "traceId": conversation.get("trace_id", ""),
                            }
                        ),
                        now,
                        now,
                    ),
                )
            conn.commit()
        return self.get_distillation_run(run_id, include_chunks=True)

    def consolidate_reviews(self, payload: dict[str, Any] | None = None, run_async: bool = True) -> dict[str, Any]:
        run = self.create_review_distillation_run(payload or {})
        if run_async:
            self._start_distillation_worker(run["run_id"])
            return run
        return self._process_distillation_run(run["run_id"])

    def insights(self) -> dict[str, Any]:
        version = VersionService(self.database_url).active_version()
        version_id = version["version_id"]
        personas = PersonaService(self.database_url).list_personas(version_id)
        latest_run = self.latest_distillation_run(version_id)
        if latest_run and latest_run.get("status") == "review_ready" and latest_run.get("persona_insights"):
            insights = dict(latest_run["persona_insights"])
            insights["persona_result"] = latest_run.get("persona_result")
            insights["latestRun"] = latest_run
            insights["sourceChunks"] = latest_run.get("source_chunks", [])
            insights["personaFacets"] = PersonaFacetService(self.database_url).list_facets(version_id)
            insights["facetSummary"] = PersonaFacetService(self.database_url).status_summary(version_id)
            return self._with_insights_explanation(insights)
        generated = next((p for p in reversed(personas) if p.get("profile_type") == "generated_insights"), None)
        result_profile = next((p for p in reversed(personas) if p.get("profile_type") == "generated_result"), None)
        if generated:
            insights = loads(generated.get("content"), {})
            if isinstance(insights, dict):
                if result_profile:
                    insights["persona_result"] = loads(result_profile.get("content"), {})
                insights["latestRun"] = latest_run
                insights["sourceChunks"] = latest_run.get("source_chunks", []) if latest_run else []
                insights["personaFacets"] = PersonaFacetService(self.database_url).list_facets(version_id)
                insights["facetSummary"] = PersonaFacetService(self.database_url).status_summary(version_id)
                return self._with_insights_explanation(insights)
        memories = MemoryService(self.database_url)
        indexes = memories.list_indexes(version_id)
        items = memories.list_memory_items(version_id)
        basic = next((p for p in reversed(personas) if p.get("profile_type") == "basic"), {})
        style = next((p for p in reversed(personas) if p.get("profile_type") == "language_style"), {})
        return self._with_insights_explanation({
            "languageStyle": {
                "tone": [style.get("content", "自然、谨慎、口语化")] if style else [],
                "patterns": [],
                "emotions": [],
                "rhythm": "暂无完整节奏分析",
                "forbidden": ["不要编造未提供的事实"],
                "sentenceFingerprint": {
                    "avgSentenceLength": "",
                    "questionRatio": "",
                    "analogyDensity": "",
                    "firstPersonUsage": "",
                    "certaintyLevel": "",
                    "transitionHabits": "",
                },
                "signaturePhrases": [],
                "styleTags": [],
            },
            "memoryIndex": [
                {
                    "category": index.get("title", index.get("index_key", "")),
                    "keywords": [index.get("index_key", "")],
                    "importance": "中",
                    "sourceSummary": index.get("description", ""),
                }
                for index in indexes
            ],
            "baseMemory": {
                "background": basic.get("content", "暂无人设背景"),
                "domain": "",
                "values": [],
                "commonTopics": [item.get("topic", "") for item in items if item.get("topic")][:8],
                "interactionStyle": "",
            },
            "distillationMethod": {
                "sourceMode": "尚未生成",
                "evidenceQuality": "暂无 AI 蒸馏结果",
                "phases": [],
                "tripleVerification": "",
            },
            "qualityChecklist": {
                "mentalModelsCount": "0",
                "evidenceCoverage": "暂无",
                "uncertaintyNotes": ["尚未确认保存 AI 生成人设"],
                "sourceWarnings": [],
            },
            "latestRun": latest_run,
            "sourceChunks": latest_run.get("source_chunks", []) if latest_run else [],
            "personaFacets": PersonaFacetService(self.database_url).list_facets(version_id),
            "facetSummary": PersonaFacetService(self.database_url).status_summary(version_id),
        })

    @staticmethod
    def _with_insights_explanation(insights: dict[str, Any]) -> dict[str, Any]:
        latest_run = insights.get("latestRun") if isinstance(insights.get("latestRun"), dict) else None
        source_chunks = insights.get("sourceChunks") if isinstance(insights.get("sourceChunks"), list) else []
        persona_facets = insights.get("personaFacets") if isinstance(insights.get("personaFacets"), list) else []
        memory_index = insights.get("memoryIndex") if isinstance(insights.get("memoryIndex"), list) else []
        status = str(latest_run.get("status", "")) if latest_run else "none"
        mode = str((latest_run.get("stage_detail") or {}).get("mode", "")) if latest_run else ""
        if status == "review_ready":
            state_text = "预览待审核"
        elif status == "saved":
            state_text = "已确认可调用"
        elif latest_run:
            state_text = f"任务状态：{status}"
        else:
            state_text = "尚未生成人设"
        mode_text = {
            "global_consolidation": "多批已确认结果全局整理",
            "reply_review_synthesis": "评测反馈再蒸馏",
            "persona_distillation": "语料人设沉淀",
        }.get(mode, "当前保存结果" if latest_run else "空白状态")
        insights["explanation"] = {
            "summary": (
                f"{state_text}。当前展示来自{mode_text}，"
                f"包含 {len(source_chunks)} 个来源片段、{len(persona_facets)} 条人设片段、"
                f"{len(memory_index)} 个记忆索引。"
            ),
            "state": state_text,
            "mode": mode_text,
            "source_lineage": [
                {
                    "label": "原始语料",
                    "value": f"{len(source_chunks)} 段",
                    "detail": "只作为证据保留，新语料追加为新批次，不直接覆盖旧结论。",
                },
                {
                    "label": "人设蒸馏",
                    "value": latest_run.get("run_id", "暂无") if latest_run else "暂无",
                    "detail": (latest_run.get("stage_detail") or {}).get("message", "等待生成或确认。") if latest_run else "还没有可追溯的蒸馏任务。",
                },
                {
                    "label": "人设片段",
                    "value": f"{len(persona_facets)} 条",
                    "detail": "确认后的片段会参与后续聊天人设上下文。",
                },
                {
                    "label": "记忆索引",
                    "value": f"{len(memory_index)} 个",
                    "detail": "语言风格、基础记忆、触发反应等会被拆进可调用记忆。",
                },
            ],
        }
        return insights

    def _build_consolidation_source_chunks(
        self,
        version_id: str,
        blogger_name: str,
    ) -> tuple[list[dict[str, str]], dict[str, int]]:
        with connect(self.database_url) as conn:
            run_rows = rows_to_dicts(
                conn.execute(
                    """
                    SELECT run_id FROM persona_distillation_run
                    WHERE version_id = ? AND status = 'saved'
                    ORDER BY created_at ASC
                    """,
                    (version_id,),
                ).fetchall()
            )
            corpus_rows = rows_to_dicts(
                conn.execute(
                    """
                    SELECT source, content, created_at FROM corpus_item
                    WHERE version_id = ?
                    ORDER BY created_at ASC
                    """,
                    (version_id,),
                ).fetchall()
            )
        saved_runs = [self.get_distillation_run(row["run_id"], include_chunks=True) for row in run_rows]
        personas = PersonaService(self.database_url).list_personas(version_id)
        memories = MemoryService(self.database_url).list_memory_items(version_id)
        chunks: list[dict[str, str]] = []

        def add_split(source_type: str, text: str, max_parts: int = 8) -> None:
            for content in _chunk_text_for_distillation(text, 3600, 240)[:max_parts]:
                chunks.append({"source_type": source_type, "content": content})

        run_summaries: list[dict[str, Any]] = []
        evidence_lines: list[str] = []
        for run in saved_runs[-12:]:
            result = run.get("persona_result") or {}
            insights = run.get("persona_insights") or {}
            run_summaries.append(
                {
                    "run_id": run.get("run_id"),
                    "created_at": run.get("created_at"),
                    "source_chars": run.get("source_chars"),
                    "chunk_count": run.get("chunk_count"),
                    "identity": result.get("identity", ""),
                    "character": _as_string_list(result.get("character"))[:8],
                    "style": _as_string_list(result.get("style"))[:10],
                    "mentalModels": _as_dict_list(result.get("mentalModels"))[:6],
                    "decisionHeuristics": _as_dict_list(result.get("decisionHeuristics"))[:8],
                    "interactionPatterns": _as_dict_list(result.get("interactionPatterns"))[:10],
                    "antiPatterns": _as_string_list(result.get("antiPatterns"))[:8],
                    "boundaries": _as_string_list(result.get("boundaries"))[:8],
                    "languageStyle": insights.get("languageStyle", {}) if isinstance(insights, dict) else {},
                    "baseMemory": insights.get("baseMemory", {}) if isinstance(insights, dict) else {},
                    "qualityChecklist": insights.get("qualityChecklist", {}) if isinstance(insights, dict) else {},
                }
            )
            for source_chunk in (run.get("source_chunks") or [])[:10]:
                extraction = source_chunk.get("extraction") or {}
                line = {
                    "run_id": run.get("run_id"),
                    "source_type": source_chunk.get("source_type"),
                    "summary": extraction.get("summary") or str(source_chunk.get("content", ""))[:260],
                    "styleSignals": _as_string_list(extraction.get("styleSignals"))[:4],
                    "personalitySignals": _as_string_list(extraction.get("personalitySignals"))[:4],
                    "interactionPatterns": _as_dict_list(extraction.get("interactionPatterns"))[:4],
                    "targetUtterances": _as_string_list(extraction.get("targetUtterances"))[:4],
                    "triggerResponsePairs": _as_dict_list(extraction.get("triggerResponsePairs"))[:4],
                }
                evidence_lines.append(dumps(line))

        if run_summaries:
            add_split(
                "consolidation_summary",
                "多批已确认人设结果汇总：\n" + dumps(run_summaries),
                max_parts=10,
            )
        if evidence_lines:
            add_split(
                "consolidation_evidence",
                "跨批次语料证据、目标台词与触发反应：\n" + "\n".join(evidence_lines[:120]),
                max_parts=8,
            )

        profile_lines = [
            f"[{item.get('profile_type')}] {item.get('content')}（source={item.get('source')}; confidence={item.get('confidence')}）"
            for item in personas
            if str(item.get("content", "")).strip()
        ]
        if profile_lines:
            add_split("consolidation_profiles", "已保存人设档案：\n" + "\n".join(profile_lines[-80:]), max_parts=5)

        high_value_memories = [
            item
            for item in memories
            if item.get("category") != "imported_corpus"
            and str(item.get("content", "")).strip()
        ]
        imported_memories = [
            item
            for item in memories
            if item.get("category") == "imported_corpus"
            and str(item.get("content", "")).strip()
        ]
        memory_lines = [
            (
                f"[{item.get('category')}/{item.get('topic') or '无主题'}]"
                f" trust={item.get('trust_level')}; {item.get('content')}"
            )
            for item in [*high_value_memories[-140:], *imported_memories[-30:]]
        ]
        if memory_lines:
            add_split("consolidation_memory", "已确认记忆库条目：\n" + "\n".join(memory_lines), max_parts=8)

        corpus_lines = [
            f"[{item.get('created_at')}] {item.get('source')} chars={len(str(item.get('content', '')))} preview={str(item.get('content', ''))[:700]}"
            for item in corpus_rows[-20:]
        ]
        if corpus_lines:
            add_split("consolidation_corpus_index", "原始语料批次索引：\n" + "\n".join(corpus_lines), max_parts=3)

        stats = {
            "saved_runs": len(saved_runs),
            "persona_profiles": len(personas),
            "memory_items": len(memories),
            "source_chunks": sum(len(run.get("source_chunks") or []) for run in saved_runs),
            "corpus_items": len(corpus_rows),
        }
        return chunks[:24], stats

    def _active_client(self) -> OpenAICompatibleClient:
        timeout = getattr(self.settings, "llm_timeout_seconds", 20) if self.settings else 20
        client = ModelProviderService(self.database_url, timeout).active_client()
        if not client:
            raise ServiceError(400, "model_provider_required", "请先配置并启用大模型后再生成人设。")
        return client

    def _active_distillation_client(self) -> OpenAICompatibleClient:
        timeout = getattr(self.settings, "llm_timeout_seconds", 20) if self.settings else 20
        model_service = ModelProviderService(self.database_url, timeout)
        provider = model_service.active_provider()
        if not provider:
            raise ServiceError(400, "model_provider_required", "请先配置并启用大模型后再生成人设。")
        effective_provider = dict(provider)
        # Long persona distillation calls are non-streaming. Some OpenAI-compatible
        # relays close high/xhigh Responses requests before they finish, while the
        # same model remains stable at medium. Chat calls keep the configured effort.
        if (
            effective_provider.get("wire_api") == "responses"
            and effective_provider.get("reasoning_effort") in {"high", "xhigh"}
        ):
            effective_provider["reasoning_effort"] = "medium"
        return model_service.client_for_provider(effective_provider)

    def _normalize_generated_persona(self, parsed: dict[str, Any], blogger_name: str) -> dict[str, Any]:
        raw_persona_result = parsed.get("persona_result") if isinstance(parsed.get("persona_result"), dict) else {}
        persona_insights = parsed.get("persona_insights") if isinstance(parsed.get("persona_insights"), dict) else {}
        persona_result = {
            "identity": _stringify_text_value(raw_persona_result.get("identity")) or f"{blogger_name} 的博主人设",
            "character": _as_string_list(raw_persona_result.get("character")),
            "style": _as_string_list(raw_persona_result.get("style")),
            "preferences": _as_string_list(raw_persona_result.get("preferences")),
            "mentalModels": [
                {
                    "name": str(item.get("name", "")),
                    "summary": str(item.get("summary", "")),
                    "evidence": _as_string_list(item.get("evidence")),
                    "usage": str(item.get("usage", "")),
                    "limitation": str(item.get("limitation", "")),
                    "confidence": _normalize_confidence(item.get("confidence")),
                }
                for item in _as_dict_list(raw_persona_result.get("mentalModels"))
            ],
            "decisionHeuristics": [
                {
                    "rule": str(item.get("rule", "")),
                    "scenario": str(item.get("scenario", "")),
                    "evidence": _as_string_list(item.get("evidence")),
                    "confidence": _normalize_confidence(item.get("confidence")),
                }
                for item in _as_dict_list(raw_persona_result.get("decisionHeuristics"))
            ],
            "interactionPatterns": [
                {
                    "relationshipType": str(item.get("relationshipType", "")),
                    "triggerType": str(item.get("triggerType", "")),
                    "responseMode": str(item.get("responseMode", "")),
                    "evidence": _as_string_list(item.get("evidence")),
                    "confidence": _normalize_confidence(item.get("confidence")),
                }
                for item in _as_dict_list(raw_persona_result.get("interactionPatterns"))
            ],
            "antiPatterns": _as_string_list(raw_persona_result.get("antiPatterns")),
            "tensions": [
                {
                    "tension": str(item.get("tension", "")),
                    "evidence": _as_string_list(item.get("evidence")),
                    "handling": str(item.get("handling", "")),
                }
                for item in _as_dict_list(raw_persona_result.get("tensions"))
            ],
            "boundaries": _as_string_list(raw_persona_result.get("boundaries")),
            "memoryCandidates": _as_string_list(raw_persona_result.get("memoryCandidates")),
        }
        persona_result["publicPersona"] = _normalize_public_persona(raw_persona_result.get("publicPersona"), persona_result)
        persona_result["dailyPersonaCandidates"] = [
            _normalize_daily_persona_candidate(item, index)
            for index, item in enumerate(_as_dict_list(raw_persona_result.get("dailyPersonaCandidates")))
            if str(item.get("trait", "")).strip()
        ]
        language_style = persona_insights.get("languageStyle") if isinstance(persona_insights.get("languageStyle"), dict) else {}
        base_memory = persona_insights.get("baseMemory") if isinstance(persona_insights.get("baseMemory"), dict) else {}
        memory_index = persona_insights.get("memoryIndex") if isinstance(persona_insights.get("memoryIndex"), list) else []
        sentence_fingerprint = (
            language_style.get("sentenceFingerprint")
            if isinstance(language_style.get("sentenceFingerprint"), dict)
            else {}
        )
        distillation_method = (
            persona_insights.get("distillationMethod")
            if isinstance(persona_insights.get("distillationMethod"), dict)
            else {}
        )
        quality_checklist = (
            persona_insights.get("qualityChecklist")
            if isinstance(persona_insights.get("qualityChecklist"), dict)
            else {}
        )
        source_treatment = (
            persona_insights.get("sourceTreatment")
            if isinstance(persona_insights.get("sourceTreatment"), dict)
            else {}
        )
        persona_insights = {
            "languageStyle": {
                "tone": _as_string_list(language_style.get("tone")),
                "patterns": _as_string_list(language_style.get("patterns")),
                "emotions": _as_string_list(language_style.get("emotions")),
                "rhythm": str(language_style.get("rhythm", "")),
                "forbidden": _as_string_list(language_style.get("forbidden")),
                "sentenceFingerprint": {
                    "avgSentenceLength": str(sentence_fingerprint.get("avgSentenceLength", "")),
                    "questionRatio": str(sentence_fingerprint.get("questionRatio", "")),
                    "analogyDensity": str(sentence_fingerprint.get("analogyDensity", "")),
                    "firstPersonUsage": str(sentence_fingerprint.get("firstPersonUsage", "")),
                    "certaintyLevel": str(sentence_fingerprint.get("certaintyLevel", "")),
                    "transitionHabits": str(sentence_fingerprint.get("transitionHabits", "")),
                },
                "signaturePhrases": _as_string_list(language_style.get("signaturePhrases")),
                "styleTags": _as_string_list(language_style.get("styleTags")),
            },
            "memoryIndex": [
                {
                    "category": str(item.get("category", "")),
                    "keywords": _as_string_list(item.get("keywords")),
                    "importance": _normalize_confidence(item.get("importance", "中")),
                    "sourceSummary": str(item.get("sourceSummary", "")),
                }
                for item in memory_index
                if isinstance(item, dict)
            ],
            "baseMemory": {
                "background": str(base_memory.get("background", "")),
                "domain": str(base_memory.get("domain", "")),
                "values": _as_string_list(base_memory.get("values")),
                "commonTopics": _as_string_list(base_memory.get("commonTopics")),
                "interactionStyle": str(base_memory.get("interactionStyle", "")),
            },
            "distillationMethod": {
                "sourceMode": str(distillation_method.get("sourceMode", "用户粘贴资料")),
                "evidenceQuality": str(distillation_method.get("evidenceQuality", "")),
                "phases": _as_string_list(distillation_method.get("phases")),
                "tripleVerification": str(distillation_method.get("tripleVerification", "")),
                "roleSeparation": str(distillation_method.get("roleSeparation", "")),
            },
            "qualityChecklist": {
                "mentalModelsCount": str(quality_checklist.get("mentalModelsCount", "")),
                "evidenceCoverage": str(quality_checklist.get("evidenceCoverage", "")),
                "uncertaintyNotes": _as_string_list(quality_checklist.get("uncertaintyNotes")),
                "sourceWarnings": _as_string_list(quality_checklist.get("sourceWarnings")),
            },
            "sourceTreatment": _normalize_source_treatment(source_treatment),
        }
        return {"persona_result": persona_result, "persona_insights": persona_insights}


def _normalize_public_persona(value: Any, legacy_result: dict[str, Any]) -> dict[str, Any]:
    public_persona = value if isinstance(value, dict) else {}
    return {
        "summary": _stringify_text_value(public_persona.get("summary")) or str(legacy_result.get("identity", "")),
        "style": _as_string_list(public_persona.get("style")) or _as_string_list(legacy_result.get("style")),
        "interactionPatterns": _as_dict_list(public_persona.get("interactionPatterns"))
        or _as_dict_list(legacy_result.get("interactionPatterns")),
        "seriousMode": _as_string_list(public_persona.get("seriousMode")),
        "antiPatterns": _as_string_list(public_persona.get("antiPatterns"))
        or _as_string_list(legacy_result.get("antiPatterns")),
        "boundaries": _as_string_list(public_persona.get("boundaries"))
        or _as_string_list(legacy_result.get("boundaries")),
    }


def _normalize_daily_persona_candidate(
    item: dict[str, Any],
    index: int,
    *,
    allow_review_status: bool = False,
) -> dict[str, Any]:
    status = str(item.get("status", "pending")).strip()
    if not allow_review_status or status not in {"pending", "accepted", "ignored"}:
        status = "pending"
    return {
        "candidate_id": str(item.get("candidate_id") or f"daily_trait_{index + 1}"),
        "trait": str(item.get("trait", "")).strip(),
        "evidence": _as_string_list(item.get("evidence"))[:6],
        "reason": str(item.get("reason", "")).strip(),
        "risk": str(item.get("risk", "")).strip(),
        "confidence": _normalize_confidence(item.get("confidence")),
        "status": status,
        "edited_trait": str(item.get("edited_trait", "")).strip(),
    }


def _normalize_source_treatment(value: dict[str, Any]) -> dict[str, Any]:
    def count(key: str) -> int:
        try:
            return max(0, int(value.get(key, 0) or 0))
        except (TypeError, ValueError):
            return 0

    return {
        "naturalInteractionCount": count("naturalInteractionCount"),
        "cameraPresentationCount": count("cameraPresentationCount"),
        "commercialReadCount": count("commercialReadCount"),
        "coSpeechCount": count("coSpeechCount"),
        "otherRoleCount": count("otherRoleCount"),
        "noiseCount": count("noiseCount"),
        "seriousSceneCount": count("seriousSceneCount"),
        "warnings": _as_string_list(value.get("warnings"))[:10],
    }


_PERSONA_CAMERA_PATTERN = re.compile(r"对镜头|大家|兄弟们|粉丝|观众|屏幕前|视频|频道|弹幕|评论区|一键三连|投币|点赞|分享")
_PERSONA_COMMERCIAL_PATTERN = re.compile(
    r"口播|读产品|专业讲解|产品|品牌|优惠|免费|权益|福袋|赞助|下单|链接|种草|平替|试用|旗舰|Ultra|搜索|一键三连|投币|点赞|分享",
    flags=re.IGNORECASE,
)
_PERSONA_SERIOUS_PATTERN = re.compile(r"纪念馆|历史|战争|国耻|英雄|烈士|受降|庄重|警钟长鸣|勿忘")
_PERSONA_NOISE_PATTERN = re.compile(r"(.)\1{7,}|[?？!！]{5,}|[a-zA-Z0-9]{28,}")


def _summarize_persona_source_treatment(dialogue_samples: str, target_name: str) -> dict[str, Any]:
    turns = _parse_dialogue_turns(dialogue_samples)
    target_turns = [turn for turn in turns if _role_is_target(turn["role"], target_name)]
    other_role_turns = [turn for turn in turns if not _role_is_target(turn["role"], target_name)]
    co_speech_turns = [
        turn
        for turn in target_turns
        if _normalize_role_name(turn["role"]) != _normalize_role_name(target_name)
    ]
    commercial_turns = [
        turn for turn in target_turns if _PERSONA_COMMERCIAL_PATTERN.search(f"{turn['scene']} {turn['content']}")
    ]
    camera_turns = [
        turn for turn in target_turns if _PERSONA_CAMERA_PATTERN.search(f"{turn['scene']} {turn['content']}")
    ]
    noise_turns = [turn for turn in target_turns if _PERSONA_NOISE_PATTERN.search(turn["content"])]
    serious_scenes = {
        turn["scene"]
        for turn in turns
        if turn["scene"] and _PERSONA_SERIOUS_PATTERN.search(f"{turn['scene']} {turn['content']}")
    }
    low_weight_ids = {id(turn) for turn in [*commercial_turns, *camera_turns, *co_speech_turns, *noise_turns]}
    warnings: list[str] = []
    if commercial_turns:
        warnings.append("检测到商业口播或产品参数：仅可学习表达节奏，不得直接沉淀为日常人格。")
    if camera_turns:
        warnings.append("检测到面向镜头表达：需与自然互动分开评估。")
    if co_speech_turns:
        warnings.append("检测到合说台词：仅作为低权重表达证据。")
    if serious_scenes:
        warnings.append("检测到严肃场景：需要保留语气切换，不能套用默认玩笑密度。")
    if noise_turns:
        warnings.append("检测到疑似转写噪声：建议排除或人工复核。")
    return {
        "parsedTurnCount": len(turns),
        "naturalInteractionCount": sum(id(turn) not in low_weight_ids for turn in target_turns),
        "cameraPresentationCount": len(camera_turns),
        "commercialReadCount": len(commercial_turns),
        "coSpeechCount": len(co_speech_turns),
        "otherRoleCount": len(other_role_turns),
        "noiseCount": len(noise_turns),
        "seriousSceneCount": len(serious_scenes),
        "warnings": warnings,
    }


def _merge_source_treatment(model_value: dict[str, Any], detected_value: dict[str, Any]) -> dict[str, Any]:
    model_treatment = _normalize_source_treatment(model_value)
    if not detected_value.get("parsedTurnCount"):
        return model_treatment
    detected_treatment = _normalize_source_treatment(detected_value)
    detected_treatment["warnings"] = list(
        dict.fromkeys([*detected_treatment["warnings"], *model_treatment["warnings"]])
    )[:10]
    return detected_treatment


def _compact_distillation_chunk_for_prompt(chunk: dict[str, Any], preview_limit: int = 220) -> dict[str, Any]:
    extraction = chunk.get("extraction") or loads(chunk.get("extraction_json"), {})
    if not isinstance(extraction, dict):
        extraction = {}
    quality = extraction.get("quality") if isinstance(extraction.get("quality"), dict) else {}
    review = extraction.get("review") if isinstance(extraction.get("review"), dict) else {}
    reply_text = str(extraction.get("replyText", "")).strip()
    preview_text = reply_text or chunk.get("content", "")
    return {
        "source_type": chunk.get("source_type", ""),
        "chunk_no": chunk.get("chunk_no", 0),
        "content_preview": _truncate_text(preview_text, preview_limit),
        "summary": _truncate_text(extraction.get("summary", ""), 180),
        "styleSignals": _as_string_list(extraction.get("styleSignals"))[:4],
        "personalitySignals": _as_string_list(extraction.get("personalitySignals"))[:4],
        "interactionPatterns": [
            {
                "relationshipType": _truncate_text(item.get("relationshipType", ""), 40),
                "triggerType": _truncate_text(item.get("triggerType", ""), 80),
                "responseMode": _truncate_text(item.get("responseMode", ""), 120),
                "evidence": [_truncate_text(evidence, 90) for evidence in _as_string_list(item.get("evidence"))[:2]],
                "confidence": _normalize_confidence(item.get("confidence")),
            }
            for item in _as_dict_list(extraction.get("interactionPatterns"))[:3]
        ],
        "targetUtterances": [_truncate_text(item, 120) for item in _as_string_list(extraction.get("targetUtterances"))[:4]],
        "triggerResponsePairs": [
            {
                "triggerRole": _truncate_text(item.get("triggerRole", ""), 40),
                "relationshipType": _truncate_text(item.get("relationshipType", ""), 40),
                "trigger": _truncate_text(item.get("trigger", ""), 100),
                "response": _truncate_text(item.get("response", ""), 120),
            }
            for item in _as_dict_list(extraction.get("triggerResponsePairs"))[:3]
        ],
        "memoryCandidates": [_truncate_text(item, 120) for item in _as_string_list(extraction.get("memoryCandidates"))[:3]],
        "roleSeparation": _truncate_text(extraction.get("roleSeparation", ""), 120),
        "replyText": _truncate_text(reply_text, preview_limit),
        "review": {
            "rating": int(review.get("rating", 0) or 0),
            "comment": _truncate_text(review.get("comment", ""), 160),
            "suggestion": _truncate_text(review.get("suggestion", ""), 160),
            "issueTypes": _as_string_list(review.get("issueTypes"))[:8],
        }
        if review
        else {},
        "reviewNotes": _as_string_list(extraction.get("reviewNotes"))[:4],
        "conversationId": _truncate_text(extraction.get("conversationId", ""), 64),
        "messageId": _truncate_text(extraction.get("messageId", ""), 64),
        "traceId": _truncate_text(extraction.get("traceId", ""), 64),
        "quality": {
            "score": int(quality.get("score", 0) or 0),
            "level": str(quality.get("level", "")),
            "notes": _as_string_list(quality.get("notes"))[:3],
            "warnings": _as_string_list(quality.get("warnings"))[:3],
            "evidenceCount": int(quality.get("evidenceCount", 0) or 0),
        },
    }


def _extract_json(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if not match:
            raise
        parsed = json.loads(match.group(0))
    if not isinstance(parsed, dict):
        raise ValueError("模型没有返回 JSON 对象")
    return parsed


def _build_persona_source_chunks(profile: str, dialogue_samples: str, target_name: str = "") -> list[dict[str, str]]:
    chunks: list[dict[str, str]] = []
    for content in _chunk_text_for_distillation(profile, 1200, 120):
        chunks.append({"source_type": "profile", "content": content})

    role_chunks = _build_role_separated_dialogue_chunks(dialogue_samples, target_name)
    if role_chunks:
        chunks.extend(role_chunks)
    else:
        for content in _chunk_text_for_distillation(dialogue_samples, 1800, 180):
            chunks.append({"source_type": "dialogue", "content": content})
    return chunks[:24]


def _chunk_text_for_distillation(text: str, max_chars: int, overlap: int) -> list[str]:
    cleaned = text.strip()
    if not cleaned:
        return []
    lines = [line.strip() for line in re.split(r"\n+", cleaned) if line.strip()]
    chunks: list[str] = []
    current = ""
    for line in lines or [cleaned]:
        if len(line) > max_chars:
            if current:
                chunks.append(current.strip())
                current = ""
            start = 0
            while start < len(line):
                chunk = line[start : start + max_chars].strip()
                if chunk:
                    chunks.append(chunk)
                start += max(1, max_chars - overlap)
            continue
        candidate = f"{current}\n{line}".strip() if current else line
        if len(candidate) > max_chars and current:
            chunks.append(current.strip())
            tail = current[-overlap:].strip() if overlap and len(current) > overlap else ""
            current = f"{tail}\n{line}".strip() if tail else line
        else:
            current = candidate
    if current.strip():
        chunks.append(current.strip())
    return chunks


def _build_role_separated_dialogue_chunks(dialogue_samples: str, target_name: str) -> list[dict[str, str]]:
    target = target_name.strip()
    if not dialogue_samples.strip() or not target:
        return []
    turns = _parse_dialogue_turns(dialogue_samples)
    if not any(_role_is_target(turn["role"], target) for turn in turns):
        return []

    target_sections: list[str] = []
    pair_sections: list[str] = []
    scene = ""
    pending_triggers: list[dict[str, str]] = []

    for turn in turns:
        if turn["scene"] != scene:
            scene = turn["scene"]
            if scene:
                target_sections.append(f"场景：{scene}")
                pair_sections.append(f"场景：{scene}")
            pending_triggers = []

        if _role_is_target(turn["role"], target):
            target_sections.append(f"- {target}：{turn['content']}")
            if pending_triggers:
                trigger_text = " / ".join(
                    f"{item['role']}（{_classify_trigger_relationship(item['role'], item['content'])}）：{item['content']}"
                    for item in pending_triggers[-3:]
                )
                pair_sections.append(f"- 触发：{trigger_text}\n  {target}：{turn['content']}")
            pending_triggers = []
        else:
            pending_triggers.append(turn)

    chunks: list[dict[str, str]] = []
    target_text = "\n".join(target_sections).strip()
    trigger_text = "\n".join(pair_sections).strip()
    for content in _chunk_text_for_distillation(target_text, 2200, 120):
        chunks.append({"source_type": "target_dialogue", "content": content})
    for content in _chunk_text_for_distillation(trigger_text, 2400, 160):
        chunks.append({"source_type": "trigger_response", "content": content})
    return chunks


def _parse_dialogue_turns(text: str) -> list[dict[str, str]]:
    scene = ""
    turns: list[dict[str, str]] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line in {"---", "***"}:
            continue
        scene_match = re.match(r"^#{1,6}\s*(.+?)\s*$", line)
        if scene_match:
            scene = re.sub(r"^[【\[]|[】\]]$", "", scene_match.group(1).strip())
            continue
        match = re.match(r"^(?:[-*]\s*)?(?:\*\*)?([^：:\n*]{1,40})(?:\*\*)?\s*[：:]\s*(.+)$", line)
        if not match:
            continue
        role = _normalize_role_name(match.group(1))
        content = match.group(2).strip()
        if role and content:
            turns.append({"scene": scene, "role": role, "content": content})
    return turns


def _normalize_role_name(role: str) -> str:
    cleaned = role.strip().strip("*").strip()
    cleaned = re.sub(r"\s+", "", cleaned)
    return cleaned[:40]


def _role_is_target(role: str, target_name: str) -> bool:
    role_clean = _normalize_role_name(role)
    target_clean = _normalize_role_name(target_name)
    if not role_clean or not target_clean:
        return False
    parts = [part for part in re.split(r"[&＆、/和与]+", role_clean) if part]
    return target_clean in parts or role_clean == target_clean


def _classify_trigger_relationship(role: str, text: str = "") -> str:
    role_clean = _normalize_role_name(role)
    sample = f"{role_clean} {text}"
    if re.search(r"老婆|妻子|女友|媳妇|伴侣|前女友|前妻|老公|男友|孩子|宝宝", sample):
        return "亲密关系"
    if re.search(r"妈妈|爸爸|母亲|父亲|爸妈|老妈|老爸|岳父|岳母|姐姐|弟弟|妹妹|亲戚|家人", sample):
        return "家庭成员"
    if re.search(r"兄弟|哥们|朋友|好友|同学|室友|发小|朋友A|朋友B|兄弟A|兄弟B", sample, flags=re.IGNORECASE):
        return "熟人朋友"
    if re.search(r"粉丝|观众|路人|网友|大哥|姐姐|哥|姐|游客", sample):
        return "公共互动"
    if re.search(r"服务员|导购|店员|工作人员|司机|老板|老师|医生|主持人", sample):
        return "服务场景"
    if re.search(r"AI|导航|地图|夸克|叮当|助手|机器人|系统|工具|产品|品牌", sample, flags=re.IGNORECASE):
        return "产品工具"
    if re.search(r"纪念馆|历史|战争|国耻|英雄|烈士|庄重|严肃", sample):
        return "严肃场景"
    return "其他角色"


def _classify_chat_identity_relationship(identity: str) -> str:
    text = identity.strip()
    if not text or text in {"我", "我自己", "自己", "普通用户"}:
        return "普通用户"
    return _classify_trigger_relationship(text)


def _chat_identity_instruction(relationship: str) -> str:
    instructions = {
        "亲密关系": "面对亲密关系时，可以有嘴硬、解释、被拿捏后的接梗和轻微破防，但不要攻击用户。",
        "家庭成员": "面对家庭成员时，语气要更收敛和尊重；可以嘴硬和开玩笑，但避免粗暴冒犯。",
        "熟人朋友": "面对兄弟朋友时，允许更随意的互怼、自嘲、反差梗和玩笑化反击。",
        "公共互动": "面对粉丝、路人或观众时，保持礼貌和表演感，用现场感接梗，不要过分私人化。",
        "服务场景": "面对服务员、导购或工作人员时，保持礼貌，用现场细节制造轻松互动。",
        "产品工具": "面对品牌方、产品或 AI 工具场景时，先承接体验，再用口语化方式解释或调侃功能点。",
        "严肃场景": "面对历史、公益或纪念场景时，降低玩笑密度，保持庄重和短句收束。",
        "普通用户": "面对普通用户时，保持目标人设的自然聊天感，避免过度表演。",
        "其他角色": "关系不明确时，按普通聊天对象处理，保持目标人设稳定。",
    }
    return instructions.get(relationship, instructions["其他角色"])


def _chat_allows_long_response(user_input: str) -> bool:
    return bool(
        re.search(
            r"详细|展开|分析|解释|总结|复盘|方案|脚本|文案|清单|列出|规划|教程|步骤|长一点|完整|写一段|写.*字",
            user_input,
        )
    )


def _chat_reply_contract(user_input: str, relationship: str) -> str:
    if _chat_allows_long_response(user_input):
        return (
            "用户明确要详细内容时可以适当展开，但仍保持目标博主的口语感；"
            "优先短段落、短句，不要变成官方报告。"
        )
    max_sentences = "4句" if relationship in {"亲密关系", "熟人朋友", "家庭成员"} else "3句"
    return (
        f"默认按真实聊天回，不写小作文；回复 1 到 {max_sentences}，最多约 80 个中文字。"
        "第一句先给即时反应或接梗，第二句给关键理由，必要时第三句短促收尾。"
        "不要多段道歉、不要完整复盘、不要承诺清单、不要客服式安抚。"
        "多用短句、反问、嘴硬、接梗；少解释，别把所有背景讲完。"
    )


def _shape_chat_response(response: str, user_input: str) -> str:
    text = response.strip()
    if not text or _chat_allows_long_response(user_input):
        return text
    compact = "\n".join(line.strip() for line in text.splitlines() if line.strip())
    if len(compact) <= 120 and compact.count("\n") <= 3:
        return compact
    sentence_parts = re.split(r"(?<=[。！？!?])\s*", compact)
    kept: list[str] = []
    total = 0
    for part in sentence_parts:
        sentence = part.strip()
        if not sentence:
            continue
        next_total = total + len(sentence)
        if kept and next_total > 120:
            break
        kept.append(sentence)
        total = next_total
        if len(kept) >= 3:
            break
    if not kept:
        return _truncate_text(compact, 120)
    shaped = "\n".join(kept)
    if len(shaped) > 120:
        shaped = _truncate_text(shaped, 120).rstrip("，、；：")
        if shaped and shaped[-1] not in "。！？!?…":
            shaped += "。"
    return shaped


def _extract_persona_style_terms(persona_text: str) -> list[str]:
    text = normalize_text(persona_text)
    candidates = [
        "不是",
        "等下",
        "听我解释",
        "先说重点",
        "先把结论",
        "懂不懂",
        "哈哈",
        "哎呀",
        "哇",
        "我靠",
        "别端着",
        "别上强度",
        "OK",
        "兄弟",
        "老婆",
        "妈妈",
        "大哥",
        "粉丝",
    ]
    terms = [term for term in candidates if term in text]
    quoted = re.findall(r"[“\"']([^“”\"'\n]{2,12})[”\"']", text)
    terms.extend(quoted)
    return _unique_texts(terms)[:24]


def _evaluate_persona_response(
    user_input: str,
    response: str,
    persona_profiles: list[dict[str, Any]],
    memories: list[dict[str, Any]],
    speaker_relationship: str = "",
) -> dict[str, Any]:
    response_text = normalize_text(response)
    persona_text = "\n".join(str(item.get("content", "")) for item in persona_profiles)
    memory_text = "\n".join(str(item.get("content", "")) for item in memories)
    reference_text = f"{persona_text}\n{memory_text}"
    style_terms = _extract_persona_style_terms(reference_text)
    matched_terms = [term for term in style_terms if term and term in response_text]
    warnings: list[str] = []
    reasons: list[str] = []
    score = 62

    char_count = len(response_text)
    max_chars = 180 if _chat_allows_long_response(user_input) else 120
    if char_count <= max_chars:
        score += 12
        reasons.append("回复长度符合即时聊天")
    elif char_count <= max_chars + 80:
        score -= 8
        warnings.append("回复略长，可能不像即时聊天")
    else:
        score -= 24
        warnings.append("回复过长，容易变成解释文")

    paragraph_count = len([line for line in response.splitlines() if line.strip()])
    if paragraph_count <= 3:
        score += 6
    else:
        score -= 8
        warnings.append("段落过多")

    if matched_terms:
        score += min(16, len(matched_terms) * 4)
        reasons.append(f"命中 {len(matched_terms)} 个已沉淀语言信号")
    elif style_terms:
        score -= 8
        warnings.append("未明显命中已沉淀语言信号")

    formal_markers = ["首先", "其次", "综上", "建议你", "我理解你的感受", "以下是", "我们可以从"]
    matched_formal = [term for term in formal_markers if term in response_text]
    if matched_formal:
        score -= min(18, len(matched_formal) * 6)
        warnings.append("存在偏客服或长文分析表达")

    if speaker_relationship in {"亲密关系", "熟人朋友", "家庭成员"} and any(
        term in response_text for term in ["不是", "等下", "别", "哎", "哈哈"]
    ):
        score += 6
        reasons.append("熟人/亲密身份下保留了接梗或即时反应")

    if not persona_profiles:
        score -= 18
        warnings.append("尚无已保存人设，无法充分评估相似度")

    score = max(0, min(100, score))
    level = "high" if score >= 78 else "medium" if score >= 55 else "low"
    return {
        "score": score,
        "level": level,
        "charCount": char_count,
        "maxSuggestedChars": max_chars,
        "matchedStyleTerms": matched_terms[:8],
        "availableStyleTerms": style_terms[:12],
        "reasons": _unique_texts(reasons)[:6],
        "warnings": _unique_texts(warnings)[:6],
    }


def _extract_chunk_signals(content: str, source_type: str, target_name: str = "") -> dict[str, Any]:
    blocks = split_text_blocks(content)
    compact = normalize_text(content)
    target_utterances = _extract_target_utterances(content, target_name)
    trigger_response_pairs = _extract_trigger_response_pairs(content, target_name)
    target_text = "\n".join(target_utterances) if target_utterances else content
    evidence = target_utterances[:4] or blocks[:4] or [compact[:160]]
    style_signals: list[str] = []
    if re.search(r"哈|笑|哈哈|hhh", target_text, flags=re.IGNORECASE):
        style_signals.append("有轻松、调侃或笑意表达")
    if re.search(r"先|重点|结论|直接|说白", target_text):
        style_signals.append("倾向先给结论或直接表达")
    if re.search(r"但是|不过|其实|问题是|换句话", target_text):
        style_signals.append("常用转折推进观点")
    if re.search(r"我觉得|我认为|我会|我一般", target_text):
        style_signals.append("第一人称判断较明显")
    if re.search(r"我靠|卧槽|他妈|我去", target_text):
        style_signals.append("会使用强烈口语化惊叹表达")
    if re.search(r"不是|没有|等下|听我解释|别瞎说", target_text):
        style_signals.append("被调侃时常先否认、解释或反击")
    if re.search(r"\bOK\b|Thank you|Go go go|Come on", target_text, flags=re.IGNORECASE):
        style_signals.append("会自然夹杂简短英文口头表达")
    if re.search(r"大家|镜头|投币|点赞|粉丝", target_text):
        style_signals.append("有面向观众的互动表达")
    if len(style_signals) == 0:
        style_signals.append("等待模型综合判断的普通表达片段")

    personality_signals: list[str] = []
    if re.search(r"真|实在|诚|别装|别端|普通人", target_text):
        personality_signals.append("重视真实感和普通人视角")
    if re.search(r"效率|重点|别废话|直接", target_text):
        personality_signals.append("偏直接，重视信息密度")
    if re.search(r"焦虑|压力|难受|烦|累", target_text):
        personality_signals.append("会表达压力或负面情绪")
    if re.search(r"哇|帅|好玩|什么原理|为什么", target_text):
        personality_signals.append("对新奇事物会外放惊叹并追问")
    if re.search(r"前女友|老婆|老公|结婚|孩子|妈妈|嫂子", content) and re.search(
        r"不是|没有|等下|解释|哈哈", target_text
    ):
        personality_signals.append("亲密关系调侃中呈现嘴硬、接梗和破防式幽默")

    memory_candidates = []
    for block in (target_utterances or blocks)[:8]:
        if re.search(r"出生|家|家庭|工作|副业|内容|视频|粉丝|账号|经历|喜欢|讨厌", block):
            memory_candidates.append(block[:180])

    facts = []
    if source_type == "profile":
        facts = [block[:180] for block in blocks[:6]] or [compact[:180]]

    interaction_patterns = _infer_interaction_patterns(content, target_text, trigger_response_pairs)
    quality = _build_chunk_quality(
        source_type,
        content,
        target_utterances,
        trigger_response_pairs,
        style_signals,
        personality_signals,
        evidence,
        "role_separated" if source_type in {"target_dialogue", "trigger_response"} else "generic_source",
        facts,
        memory_candidates,
    )

    return {
        "summary": compact[:260],
        "targetName": target_name,
        "styleSignals": style_signals[:6],
        "personalitySignals": personality_signals[:6],
        "interactionPatterns": interaction_patterns[:6],
        "targetUtterances": target_utterances[:12],
        "triggerResponsePairs": trigger_response_pairs[:8],
        "facts": facts[:6],
        "memoryCandidates": memory_candidates[:8],
        "evidence": evidence[:4],
        "sourceType": source_type,
        "quality": quality,
        "roleSeparation": (
            "已按目标人物台词与其他角色触发语分离"
            if source_type in {"target_dialogue", "trigger_response"}
            else "未检测到稳定角色标记，按普通语料处理"
        ),
        "charCount": len(content),
        "targetCharCount": len(target_text),
    }


def _extract_target_utterances(content: str, target_name: str) -> list[str]:
    if not target_name.strip():
        return []
    utterances: list[str] = []
    for turn in _parse_dialogue_turns(content):
        if _role_is_target(turn["role"], target_name):
            utterances.append(turn["content"])
    return utterances


def _extract_trigger_response_pairs(content: str, target_name: str) -> list[dict[str, str]]:
    if not target_name.strip():
        return []
    pairs: list[dict[str, str]] = []
    pending_trigger = ""
    pending_role = ""
    pending_relationship = ""
    for turn in _parse_dialogue_turns(content):
        role = turn["role"]
        if _role_is_target(role, target_name):
            if pending_trigger:
                pairs.append(
                    {
                        "triggerRole": pending_role,
                        "relationshipType": pending_relationship or _classify_trigger_relationship(pending_role, pending_trigger),
                        "trigger": pending_trigger[:220],
                        "response": turn["content"][:260],
                    }
                )
            pending_trigger = ""
            pending_role = ""
            pending_relationship = ""
        else:
            pending_role = _extract_primary_trigger_role(role, turn["content"])
            pending_trigger = turn["content"]
            pending_relationship = _classify_trigger_relationship(pending_role, pending_trigger)
    return pairs


def _clean_trigger_role(role: str) -> str:
    cleaned = _normalize_role_name(role)
    match = re.match(r"触发[（(](.+?)[）)]", cleaned)
    return match.group(1) if match else cleaned


def _extract_primary_trigger_role(role: str, content: str) -> str:
    cleaned = _clean_trigger_role(role)
    if cleaned != "触发":
        return cleaned
    match = re.match(r"([^：:（）()\s]{1,40})(?:[（(][^）)]{1,30}[）)])?\s*[：:]", content.strip())
    return _normalize_role_name(match.group(1)) if match else cleaned


def _infer_interaction_patterns(
    content: str,
    target_text: str,
    pairs: list[dict[str, str]],
) -> list[dict[str, Any]]:
    patterns: list[dict[str, Any]] = []
    pair_text = dumps(pairs)
    relationships = {str(pair.get("relationshipType", "")) for pair in pairs}
    if re.search(r"前女友|老婆|老公|结婚|孩子|妈妈|嫂子", pair_text):
        patterns.append(
            {
                "relationshipType": "亲密关系",
                "triggerType": "亲密关系调侃或灵魂拷问",
                "responseMode": "先否认或解释，再顺着对方节奏接梗，最后用夸张反应制造笑点",
                "evidence": _collect_pattern_evidence(target_text, ["不是", "没有", "等下", "解释", "哈哈"]),
                "confidence": "中",
            }
        )
    if "熟人朋友" in relationships or re.search(r"兄弟|朋友|同学|哥们|室友|发小", pair_text + content):
        patterns.append(
            {
                "relationshipType": "熟人朋友",
                "triggerType": "朋友互怼、起哄或邀约",
                "responseMode": "用嘴硬解释、反差梗或自嘲反击接住熟人调侃，语气更随意",
                "evidence": _collect_pattern_evidence(target_text, ["不是", "懂不懂", "哈哈", "喝", "怂"]),
                "confidence": "中",
            }
        )
    if re.search(r"路人|服务员|粉丝|导购|大哥|嫂子", pair_text + content):
        patterns.append(
            {
                "relationshipType": "公共互动",
                "triggerType": "陌生人或现场人物介入",
                "responseMode": "快速进入表演状态，用称呼错位、重复确认或现场互动放大尴尬感",
                "evidence": _collect_pattern_evidence(target_text, ["嫂子", "大哥", "粉丝", "开心一点", "你好"]),
                "confidence": "中",
            }
        )
    if "服务场景" in relationships:
        patterns.append(
            {
                "relationshipType": "服务场景",
                "triggerType": "服务员、导购或工作人员接话",
                "responseMode": "保持礼貌但会抓住现场称呼、误会或产品细节制造轻松互动",
                "evidence": _collect_pattern_evidence(target_text, ["你好", "谢谢", "这个", "怎么样", "有"]),
                "confidence": "中",
            }
        )
    if re.search(r"AI|导航|夸克|地图|产品|电视|洗衣机|冰箱", pair_text + content, flags=re.IGNORECASE):
        patterns.append(
            {
                "relationshipType": "产品工具",
                "triggerType": "产品体验或 AI 工具介入",
                "responseMode": "先用惊叹和体验感承接，再把功能点转成口语化解释或玩笑",
                "evidence": _collect_pattern_evidence(target_text, ["哇", "这是什么", "好帅", "方便", "OK"]),
                "confidence": "中",
            }
        )
    if re.search(r"景区|纪念馆|打铁花|地铁站|西湖|醋鱼|披萨|美食", pair_text + content):
        patterns.append(
            {
                "relationshipType": "现场环境",
                "triggerType": "旅行、美食或现场体验",
                "responseMode": "强现场反应，先惊叹或吐槽，再补充体验判断，容易转向观众互动",
                "evidence": _collect_pattern_evidence(target_text, ["哇", "好吃", "不推荐", "大家", "走吧"]),
                "confidence": "中",
            }
        )
    if "严肃场景" in relationships or re.search(r"纪念馆|历史|战争|国耻|英雄|烈士|庄重|严肃", pair_text + content):
        patterns.append(
            {
                "relationshipType": "严肃场景",
                "triggerType": "历史、纪念或情绪升华",
                "responseMode": "降低玩笑密度，语速和措辞变庄重，用合声或短句完成情绪收束",
                "evidence": _collect_pattern_evidence(target_text, ["提醒", "警钟", "国耻", "决心", "记录"]),
                "confidence": "中",
            }
        )
    return patterns


def _collect_pattern_evidence(text: str, keywords: list[str]) -> list[str]:
    lines = [line.strip(" -") for line in text.splitlines() if line.strip()]
    evidence = [line[:160] for line in lines if any(keyword in line for keyword in keywords)]
    return evidence[:3]


def _normalize_match_text(value: Any) -> str:
    text = normalize_text(_stringify_text_value(value)).lower()
    return re.sub(r"[^\w]+", "", text)


def _unique_texts(values: list[str]) -> list[str]:
    seen: set[str] = set()
    unique: list[str] = []
    for value in values:
        text = str(value or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        unique.append(text)
    return unique


def _build_chunk_quality(
    source_type: str,
    content: str,
    target_utterances: list[str],
    trigger_response_pairs: list[dict[str, str]],
    style_signals: list[str],
    personality_signals: list[str],
    evidence: list[str],
    role_separation: str,
    facts: list[str],
    memory_candidates: list[str],
) -> dict[str, Any]:
    score = 34
    notes: list[str] = []
    warnings: list[str] = []

    if source_type == "profile":
        score += 10
        notes.append("包含个人资料")
    elif source_type == "target_dialogue":
        score += 16
        notes.append("包含目标博主原话")
    elif source_type == "trigger_response":
        score += 14
        notes.append("包含触发-回应结构")
    else:
        score += 6

    target_count = len(target_utterances)
    trigger_count = len(trigger_response_pairs)
    evidence_count = len([item for item in evidence if str(item).strip()])
    char_count = len(normalize_text(content))

    if target_count:
        score += min(18, target_count * 3)
        notes.append(f"{target_count} 条目标台词")
    else:
        warnings.append("未识别到目标博主台词")

    if trigger_count:
        score += min(12, trigger_count * 4)
        notes.append(f"{trigger_count} 组触发-回应")

    if style_signals:
        score += min(10, len(style_signals) * 2)
        notes.append(f"{len(style_signals)} 个语言风格信号")

    if personality_signals:
        score += min(10, len(personality_signals) * 2)
        notes.append(f"{len(personality_signals)} 个性格信号")

    if evidence_count:
        score += min(10, evidence_count * 2)
        notes.append(f"{evidence_count} 条原始证据")

    if facts:
        score += min(6, len(facts) * 2)

    if memory_candidates:
        score += min(6, len(memory_candidates) * 2)

    if "role_separated" in role_separation or "已按" in role_separation or "分离" in role_separation:
        score += 8
        notes.append("已完成角色分离")

    if char_count < 80:
        score -= 15
        warnings.append("片段过短")
    elif char_count < 160:
        score -= 6
    elif char_count > 700:
        score += 4
        notes.append("信息密度较高")

    if source_type == "profile" and not facts:
        warnings.append("个人资料缺少结构化事实")
    if source_type in {"target_dialogue", "trigger_response"} and not target_count:
        warnings.append("对话片段缺少可识别的目标台词")

    score = max(0, min(100, score))
    level = "high" if score >= 75 else "medium" if score >= 50 else "low"
    return {
        "score": score,
        "level": level,
        "notes": _unique_texts(notes)[:6],
        "warnings": _unique_texts(warnings)[:6],
        "evidenceCount": evidence_count,
        "targetUtteranceCount": target_count,
        "triggerPairCount": trigger_count,
        "charCount": char_count,
    }


def _score_chunk_evidence_match(candidate_texts: list[str], chunk: dict[str, Any]) -> tuple[int, list[str]]:
    extraction = chunk.get("extraction") or loads(chunk.get("extraction_json"), {})
    if not isinstance(extraction, dict):
        extraction = {}
    quality = extraction.get("quality") if isinstance(extraction.get("quality"), dict) else {}
    haystack_parts: list[str] = [
        str(chunk.get("content", "")),
        str(extraction.get("summary", "")),
        str(extraction.get("roleSeparation", "")),
    ]
    for key in ("styleSignals", "personalitySignals", "targetUtterances", "memoryCandidates", "facts", "evidence"):
        haystack_parts.extend(_as_string_list(extraction.get(key)))
    for item in _as_dict_list(extraction.get("interactionPatterns")):
        haystack_parts.extend(
            _as_string_list(
                [
                    item.get("relationshipType", ""),
                    item.get("triggerType", ""),
                    item.get("responseMode", ""),
                ]
            )
        )
    for item in _as_dict_list(extraction.get("triggerResponsePairs")):
        haystack_parts.extend(
            _as_string_list(
                [
                    item.get("triggerRole", ""),
                    item.get("relationshipType", ""),
                    item.get("trigger", ""),
                    item.get("response", ""),
                ]
            )
        )
    haystack = _normalize_match_text(" ".join(haystack_parts))

    matched: list[str] = []
    score = int(quality.get("score", 0) or 0) // 20
    for candidate in candidate_texts:
        needle = _normalize_match_text(candidate)
        if not needle:
            continue
        if needle in haystack:
            matched.append(candidate)
            score += 8 if len(needle) >= 12 else 5
            continue
        pieces = [piece.strip() for piece in re.split(r"[\s、,，；;:：/|·]+", candidate) if len(piece.strip()) >= 2]
        for piece in pieces:
            piece_needle = _normalize_match_text(piece)
            if piece_needle and piece_needle in haystack:
                matched.append(piece)
                score += 3
                break
    return score, _unique_texts(matched)[:4]


def _binding_display_text(section: str, item: dict[str, Any]) -> tuple[str, str]:
    if section == "mentalModels":
        title = str(item.get("name", "")).strip() or "心智模型"
        summary = str(item.get("summary", "")).strip() or str(item.get("usage", "")).strip() or title
    elif section == "decisionHeuristics":
        title = str(item.get("rule", "")).strip() or "决策规则"
        summary = str(item.get("scenario", "")).strip() or str(item.get("confidence", "")).strip() or title
    elif section == "interactionPatterns":
        title = str(item.get("relationshipType", "")).strip() or "互动模式"
        summary = str(item.get("responseMode", "")).strip() or str(item.get("triggerType", "")).strip() or title
    elif section == "tensions":
        title = str(item.get("tension", "")).strip() or "张力"
        summary = str(item.get("handling", "")).strip() or title
    else:
        title = str(item.get("summary", "")).strip() or "记忆候选"
        summary = str(item.get("summary", "")).strip() or title
    return title, summary


def _build_evidence_refs_for_item(
    item: dict[str, Any],
    chunks: list[dict[str, Any]],
    text_fields: list[str],
) -> list[dict[str, Any]]:
    candidate_texts = _as_string_list(item.get("evidence"))
    for field in text_fields:
        candidate_texts.extend(_as_string_list(item.get(field)))
    candidate_texts = _unique_texts(candidate_texts)
    refs: list[dict[str, Any]] = []
    for chunk in chunks:
        score, matched = _score_chunk_evidence_match(candidate_texts, chunk)
        if score <= 0:
            continue
        extraction = chunk.get("extraction") or loads(chunk.get("extraction_json"), {})
        if not isinstance(extraction, dict):
            extraction = {}
        quality = extraction.get("quality") if isinstance(extraction.get("quality"), dict) else {}
        refs.append(
            {
                "chunkId": str(chunk.get("chunk_id", "")),
                "chunkNo": int(chunk.get("chunk_no", 0) or 0),
                "sourceType": str(chunk.get("source_type", "")),
                "score": int(score),
                "qualityScore": int(quality.get("score", 0) or 0),
                "qualityLevel": str(quality.get("level", "")),
                "matchedEvidence": matched,
                "summary": _truncate_text(extraction.get("summary") or chunk.get("content", ""), 180),
            }
        )
    refs.sort(key=lambda ref: (ref["score"], ref["qualityScore"], ref["chunkNo"]), reverse=True)
    return refs[:3]


def _bind_persona_evidence_refs(persona_result: dict[str, Any], chunks: list[dict[str, Any]]) -> dict[str, Any]:
    if not isinstance(persona_result, dict):
        return {}
    bound = dict(persona_result)
    evidence_bindings: list[dict[str, Any]] = []

    section_specs: list[tuple[str, list[str]]] = [
        ("mentalModels", ["name", "summary", "usage", "limitation"]),
        ("decisionHeuristics", ["rule", "scenario"]),
        ("interactionPatterns", ["relationshipType", "triggerType", "responseMode"]),
        ("tensions", ["tension", "handling"]),
    ]
    for section, fields in section_specs:
        items: list[dict[str, Any]] = []
        for item in _as_dict_list(bound.get(section)):
            refs = _build_evidence_refs_for_item(item, chunks, fields)
            enriched = dict(item)
            enriched["evidenceRefs"] = refs
            items.append(enriched)
            if refs:
                title, summary = _binding_display_text(section, enriched)
                evidence_bindings.append(
                    {
                        "section": section,
                        "title": title,
                        "summary": summary,
                        "evidenceRefs": refs,
                    }
                )
        bound[section] = items

    memory_candidates = _as_string_list(bound.get("memoryCandidates"))
    bound["memoryCandidates"] = memory_candidates
    for candidate in memory_candidates:
        refs = _build_evidence_refs_for_item({"summary": candidate, "name": candidate}, chunks, ["summary", "name"])
        if refs:
            evidence_bindings.append(
                {
                    "section": "memoryCandidates",
                    "title": _truncate_text(candidate, 42),
                    "summary": candidate,
                    "evidenceRefs": refs,
                }
            )

    evidence_bindings.sort(
        key=lambda item: item.get("evidenceRefs", [{}])[0].get("score", 0) if isinstance(item.get("evidenceRefs"), list) else 0,
        reverse=True,
    )
    bound["evidenceBindings"] = evidence_bindings[:24]
    return bound


def _summarize_source_quality(chunks: list[dict[str, Any]]) -> dict[str, Any]:
    if not chunks:
        return {
            "averageScore": 0.0,
            "highestScore": 0,
            "lowestScore": 0,
            "chunkCount": 0,
            "highQualityCount": 0,
            "mediumQualityCount": 0,
            "lowQualityCount": 0,
            "bindingCount": 0,
            "warnings": [],
            "bySourceType": {},
        }

    scores: list[int] = []
    source_stats: dict[str, dict[str, int]] = {}
    warnings: list[str] = []
    high = medium = low = 0

    for chunk in chunks:
        extraction = chunk.get("extraction") or loads(chunk.get("extraction_json"), {})
        if not isinstance(extraction, dict):
            extraction = {}
        quality = extraction.get("quality") if isinstance(extraction.get("quality"), dict) else {}
        score = int(quality.get("score", 0) or 0)
        scores.append(score)
        if score >= 75:
            high += 1
        elif score >= 50:
            medium += 1
        else:
            low += 1
        source_type = str(chunk.get("source_type", "") or "unknown")
        stat = source_stats.setdefault(source_type, {"count": 0, "totalScore": 0})
        stat["count"] += 1
        stat["totalScore"] += score
        warnings.extend(_as_string_list(quality.get("warnings")))

    average_score = round(sum(scores) / len(scores), 1)
    if low:
        warnings.append(f"{low} 个片段质量偏低")
    if average_score < 55:
        warnings.append("整体语料质量偏低，建议补充更多原话或长对话")

    by_source_type = {
        source_type: {
            "count": stat["count"],
            "averageScore": round(stat["totalScore"] / max(1, stat["count"]), 1),
        }
        for source_type, stat in source_stats.items()
    }
    return {
        "averageScore": average_score,
        "highestScore": max(scores),
        "lowestScore": min(scores),
        "chunkCount": len(scores),
        "highQualityCount": high,
        "mediumQualityCount": medium,
        "lowQualityCount": low,
        "bindingCount": 0,
        "warnings": _unique_texts(warnings)[:6],
        "bySourceType": by_source_type,
    }


def _attach_distillation_explanations(
    generated: dict[str, Any],
    chunks: list[dict[str, Any]],
) -> dict[str, Any]:
    if not isinstance(generated, dict):
        return generated
    persona_result = generated.get("persona_result")
    persona_insights = generated.get("persona_insights")
    if not isinstance(persona_result, dict) or not isinstance(persona_insights, dict):
        return generated

    bound_result = _bind_persona_evidence_refs(persona_result, chunks)
    source_quality = _summarize_source_quality(chunks)
    source_quality["bindingCount"] = len(bound_result.get("evidenceBindings", [])) if isinstance(
        bound_result.get("evidenceBindings"), list
    ) else 0

    quality_checklist = dict(persona_insights.get("qualityChecklist") or {})
    existing_warnings = _as_string_list(quality_checklist.get("sourceWarnings"))
    quality_checklist["sourceWarnings"] = _unique_texts(existing_warnings + source_quality["warnings"])

    distillation_method = dict(persona_insights.get("distillationMethod") or {})
    if not str(distillation_method.get("evidenceQuality", "")).strip():
        distillation_method["evidenceQuality"] = (
            f"平均分 {source_quality['averageScore']}，{source_quality['bindingCount']} 条证据绑定"
        )

    enriched_insights = dict(persona_insights)
    enriched_insights["qualityChecklist"] = quality_checklist
    enriched_insights["distillationMethod"] = distillation_method
    enriched_insights["sourceQuality"] = source_quality

    enriched = dict(generated)
    enriched["persona_result"] = bound_result
    enriched["persona_insights"] = enriched_insights
    return enriched


def _truncate_text(value: Any, limit: int) -> str:
    text = str(value or "").strip()
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + "…"


def _stringify_text_value(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        for key in ("content", "summary", "text", "name", "rule", "responseMode", "sourceSummary"):
            if str(value.get(key, "")).strip():
                return str(value[key]).strip()
        return dumps(value)
    if isinstance(value, list):
        return "；".join(_as_string_list(value)[:4])
    if value is None:
        return ""
    return str(value).strip()


def _as_string_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [text for text in (_stringify_text_value(item) for item in value) if text]
    if isinstance(value, dict):
        text = _stringify_text_value(value)
        return [text] if text else []
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def _as_dict_list(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _normalize_confidence(value: Any) -> str:
    text = str(value or "中").strip()
    if text in {"高", "中", "低"}:
        return text
    lowered = text.lower()
    if lowered in {"high", "strong"}:
        return "高"
    if lowered in {"low", "weak"}:
        return "低"
    return "中"


def _confidence_score(value: Any, default: float = 0.72) -> float:
    text = str(value or "").strip().lower()
    if text in {"高", "强", "high", "strong", "楂?"}:
        return 0.9
    if text in {"低", "弱", "low", "weak", "浣?"}:
        return 0.45
    if text in {"中", "medium", "涓?"}:
        return 0.68
    try:
        return max(0.0, min(1.0, float(text)))
    except (TypeError, ValueError):
        return default


def _facet_source_ref(source_kind: str, source_run_id: str, group: str, index: int, content: str) -> str:
    source = source_run_id or source_kind or "manual"
    return f"{source}:{group}:{index}:{checksum_text(content)[:12]}"


def _build_persona_facets(
    version_id: str,
    blogger_name: str,
    persona_result: dict[str, Any],
    persona_insights: dict[str, Any],
    *,
    source_kind: str,
    source_run_id: str = "",
    status: str = "review_ready",
) -> list[dict[str, Any]]:
    facets: list[dict[str, Any]] = []

    def add(
        group: str,
        title: str,
        content: Any,
        *,
        confidence: float = 0.72,
        priority: int = 50,
        evidence: Any = None,
        index: int = 0,
    ) -> None:
        text = _stringify_text_value(content)
        if not text:
            return
        source_ref = _facet_source_ref(source_kind, source_run_id, group, index or len(facets) + 1, text)
        facets.append(
            {
                "version_id": version_id,
                "facet_group": group,
                "title": title or group,
                "content": text,
                "status": status,
                "source_kind": source_kind,
                "source_ref": source_ref,
                "source_run_id": source_run_id,
                "confidence": confidence,
                "priority": priority,
                "evidence": evidence or {},
            }
        )

    add("identity", "身份摘要", persona_result.get("identity"), confidence=0.9, priority=100, index=1)

    for index, item in enumerate(_as_string_list(persona_result.get("character"))[:12], start=1):
        add("character", "性格与表达特征", item, confidence=0.72, priority=86, index=index)

    language_style = persona_insights.get("languageStyle", {}) if isinstance(persona_insights.get("languageStyle"), dict) else {}
    style_items = _as_string_list(persona_result.get("style"))
    for label, key in {
        "语气": "tone",
        "表达模式": "patterns",
        "情绪底色": "emotions",
        "少用表达": "forbidden",
        "标志表达": "signaturePhrases",
        "风格标签": "styleTags",
    }.items():
        style_items.extend([f"{label}: {value}" for value in _as_string_list(language_style.get(key))])
    if language_style.get("rhythm"):
        style_items.append(f"节奏: {language_style['rhythm']}")
    sentence_fingerprint = (
        language_style.get("sentenceFingerprint")
        if isinstance(language_style.get("sentenceFingerprint"), dict)
        else {}
    )
    for key, title in {
        "avgSentenceLength": "平均句长",
        "questionRatio": "疑问句比例",
        "analogyDensity": "类比密度",
        "firstPersonUsage": "第一人称使用",
        "certaintyLevel": "确定性语气",
        "transitionHabits": "转折习惯",
    }.items():
        if sentence_fingerprint.get(key):
            style_items.append(f"{title}: {sentence_fingerprint[key]}")
    for index, item in enumerate(_unique_texts(style_items)[:24], start=1):
        add("language_style", "语言风格", item, confidence=0.76, priority=92, index=index)

    for index, item in enumerate(_as_dict_list(persona_result.get("mentalModels"))[:12], start=1):
        content = _format_memory_parts(
            [
                ("模型", item.get("name")),
                ("说明", item.get("summary")),
                ("证据", _as_string_list(item.get("evidence"))),
                ("使用场景", item.get("usage")),
                ("局限", item.get("limitation")),
                ("置信度", item.get("confidence")),
            ]
        )
        add(
            "mental_model",
            str(item.get("name") or "心智模型")[:80],
            content,
            confidence=_confidence_score(item.get("confidence"), 0.78),
            priority=88,
            evidence={"evidence": _as_string_list(item.get("evidence")), "evidenceRefs": item.get("evidenceRefs", [])},
            index=index,
        )

    for index, item in enumerate(_as_dict_list(persona_result.get("decisionHeuristics"))[:16], start=1):
        content = _format_memory_parts(
            [
                ("规则", item.get("rule")),
                ("场景", item.get("scenario")),
                ("证据", _as_string_list(item.get("evidence"))),
                ("置信度", item.get("confidence")),
            ]
        )
        add(
            "decision_heuristic",
            str(item.get("rule") or "判断规则")[:80],
            content,
            confidence=_confidence_score(item.get("confidence"), 0.68),
            priority=80,
            evidence={"evidence": _as_string_list(item.get("evidence")), "evidenceRefs": item.get("evidenceRefs", [])},
            index=index,
        )

    for index, item in enumerate(_as_dict_list(persona_result.get("interactionPatterns"))[:18], start=1):
        content = _format_memory_parts(
            [
                ("关系类型", item.get("relationshipType")),
                ("触发类型", item.get("triggerType")),
                ("反应方式", item.get("responseMode")),
                ("证据", _as_string_list(item.get("evidence"))),
                ("置信度", item.get("confidence")),
            ]
        )
        title = str(item.get("triggerType") or item.get("relationshipType") or "触发反应")[:80]
        add(
            "interaction_pattern",
            title,
            content,
            confidence=_confidence_score(item.get("confidence"), 0.72),
            priority=90,
            evidence={"evidence": _as_string_list(item.get("evidence")), "evidenceRefs": item.get("evidenceRefs", [])},
            index=index,
        )

    boundary_items = [f"反模式: {item}" for item in _as_string_list(persona_result.get("antiPatterns"))]
    boundary_items.extend([f"诚实边界: {item}" for item in _as_string_list(persona_result.get("boundaries"))])
    for item in _as_dict_list(persona_result.get("tensions"))[:12]:
        content = _format_memory_parts(
            [
                ("张力", item.get("tension")),
                ("证据", _as_string_list(item.get("evidence"))),
                ("处理方式", item.get("handling")),
            ]
        )
        if content:
            boundary_items.append(content)
    for index, item in enumerate(_unique_texts(boundary_items)[:24], start=1):
        add("persona_boundary", "反模式与边界", item, confidence=0.78, priority=84, index=index)

    for index, item in enumerate(_as_string_list(persona_result.get("memoryCandidates"))[:18], start=1):
        add("memory_candidate", "记忆候选", item, confidence=0.62, priority=58, index=index)

    base_memory = persona_insights.get("baseMemory", {}) if isinstance(persona_insights.get("baseMemory"), dict) else {}
    for index, (key, title) in enumerate(
        {
            "background": "人物背景",
            "domain": "内容领域",
            "interactionStyle": "互动方式",
        }.items(),
        start=1,
    ):
        if base_memory.get(key):
            add("base_memory", title, base_memory[key], confidence=0.82, priority=76, index=index)
    for index, item in enumerate(_as_string_list(base_memory.get("values"))[:8], start=1):
        add("base_memory", "价值观", item, confidence=0.72, priority=74, index=10 + index)
    for index, item in enumerate(_as_string_list(base_memory.get("commonTopics"))[:12], start=1):
        add("base_memory", "常见话题", item, confidence=0.66, priority=64, index=30 + index)

    for facet in facets:
        evidence = facet.get("evidence") if isinstance(facet.get("evidence"), dict) else {}
        facet["evidence"] = {**({"bloggerName": blogger_name} if blogger_name else {}), **evidence}
    return facets


def _format_memory_parts(parts: list[tuple[str, Any]]) -> str:
    chunks: list[str] = []
    for label, value in parts:
        if isinstance(value, list):
            cleaned = _as_string_list(value)
            if cleaned:
                chunks.append(f"{label}: {'; '.join(cleaned)}")
        elif value is not None and str(value).strip():
            chunks.append(f"{label}: {str(value).strip()}")
    return "\n".join(chunks)


def _extract_blogger_name_from_basic(content: str) -> str:
    text = content.strip()
    for separator in ("：", ":"):
        if separator in text:
            prefix = text.split(separator, 1)[0].strip()
            if prefix and not prefix.startswith("V1.0"):
                return prefix
    return ""


class DreamWorkerService:
    def __init__(self, database_url: str, settings: Any | None = None) -> None:
        self.database_url = database_url
        self.settings = settings

    @staticmethod
    def _dream_artifact_definitions() -> dict[str, str]:
        return {
            "memory_candidate": "AI 压缩后的短记忆点，只保留以后会用到的稳定信息，不复述原文。",
            "persona_adjustment": "先判断这轮场景是否需要修正人设；需要时才输出建议。",
            "knowledge_gap": "当前证据不足以稳定回答、但补上后会明显提升后续对话质量的问题。",
            "skill_candidate": "独立、可复用、可测试的行为能力，需要说明是什么、为什么加、有什么用、怎么测。",
        }

    def _dream_organization_client(self) -> OpenAICompatibleClient | None:
        provider_service = ModelProviderService(self.database_url, self._dream_timeout_seconds())
        provider = provider_service.active_provider()
        if not provider:
            return None
        effective_provider = dict(provider)
        if effective_provider.get("wire_api") == "responses":
            effective_provider["reasoning_effort"] = self._dream_reasoning_effort(effective_provider)
            effective_provider["disable_response_storage"] = True
        return provider_service.client_for_provider(effective_provider)

    def _dream_timeout_seconds(self) -> int:
        raw = os.getenv("DREAM_LLM_TIMEOUT_SECONDS", "").strip()
        if raw:
            try:
                return max(30, int(raw))
            except ValueError:
                pass
        configured = getattr(self.settings, "llm_timeout_seconds", 300) if self.settings else 300
        try:
            return max(60, int(configured or 300))
        except (TypeError, ValueError):
            return 300

    @staticmethod
    def _dream_reasoning_effort(provider: dict[str, Any]) -> str:
        valid = {"none", "low", "medium", "high", "xhigh"}
        configured = os.getenv("DREAM_REASONING_EFFORT", "low").strip().lower()
        if configured in valid:
            return configured
        current = str(provider.get("reasoning_effort") or "medium").strip().lower()
        if current in {"high", "xhigh", "medium"}:
            return "low"
        return current if current in valid else "low"

    def _dream_organization_skill(self) -> dict[str, Any]:
        return self._dream_memory_skill()

    @staticmethod
    def _dream_memory_skill() -> dict[str, Any]:
        return {
            "skill_key": DREAM_MEMORY_ORGANIZATION_SKILL_KEY,
            "name": "新记忆点压缩",
            "goal": "把做梦阶段抽出的同步对话信号，压成几个短记忆点，而不是把原文重新贴一遍。",
            "input": ["signals", "input_candidates", "curator_note"],
            "rules": [
                "只基于本轮输入证据，不新增事实，不脑补背景。",
                "修正明显错别字、口水话和转写噪声，但保留真实语气线索。",
                "只输出几个短记忆点，不要把原始聊天又复述一遍。",
                "记忆点必须像事件记录：哪天、谁/什么关系、说了什么或做了什么、是否形成了约定或后续提醒。",
                "不要把记忆点写成泛化规则，例如“熟人朋友场景要轻松回复”；规则类内容应交给人设修正或 Skill 候选。",
                "重复信号要合并，冲突信号要降低置信度或写进 reason。",
                "每个记忆点都要说明以后什么时候会用。",
            ],
            "output": ["memory_points", "brief_memory_points", "organization"],
        }

    @staticmethod
    def _dream_persona_judge_skill() -> dict[str, Any]:
        return {
            "skill_key": DREAM_PERSONA_JUDGE_SKILL_KEY,
            "name": "人设修正判断",
            "goal": "根据场景、关系和聊天对话，判断这轮需不需要进行人设修正。",
            "input": ["signals", "persona_context", "curator_note", "memory_points"],
            "rules": [
                "只根据当前场景、对话和关系信号判断，不要泛化到别的场景。",
                "如果没有明显偏差或明确建议，needs_adjustment 必须为 false。",
                "needs_adjustment 为 false 时，persona_adjustments 返回空数组。",
                "如果需要修正，修正点要说明为什么是这轮场景需要修。",
            ],
            "output": ["needs_adjustment", "persona_judge_reason", "persona_adjustments", "organization"],
        }

    @staticmethod
    def _dream_skill_generator_skill() -> dict[str, Any]:
        return {
            "skill_key": DREAM_SKILL_CANDIDATE_SKILL_KEY,
            "name": "Skill 候选生成",
            "goal": "把可复用、可测试的行为能力单独抽成 Skill 候选，并说明其价值。",
            "input": ["signals", "memory_points", "persona_judge_reason", "curator_note"],
            "rules": [
                "只输出真正可复用的能力，不要把一次性建议当 Skill。",
                "每个候选必须说清楚是什么、为什么新增、有什么用、怎么测。",
                "Skill 候选需要说明触发条件和测试方式。",
                "不要把候选写成长段复盘，要写成后续能执行的能力说明。",
            ],
            "output": ["skill_candidates", "organization"],
        }

    @staticmethod
    def _dream_ai_json(
        client: OpenAICompatibleClient | None,
        task_name: str,
        safety_label: str,
        messages: list[dict[str, str]],
        error_code: str,
        unavailable_message: str,
    ) -> tuple[dict[str, Any], Any]:
        if not client:
            raise ServiceError(422, "model_required", unavailable_message)
        try:
            result = client.complete(messages, classify_safety(safety_label))
            parsed = _extract_json(result.content)
        except Exception as exc:
            raise ServiceError(502, error_code, f"{task_name}失败：{exc}") from exc
        return parsed, result

    @staticmethod
    def _dream_skill_organization(skill_key: str, skill_name: str, result: dict[str, Any], result_mode: str = "ai") -> dict[str, Any]:
        return {
            "required": True,
            "trigger": "start_memory_processing",
            "mode": result_mode,
            "enabled": True,
            "skill_key": skill_key,
            "skill_name": skill_name,
            "reason": str(result.get("reason", "")) if isinstance(result, dict) else "",
        }

    @staticmethod
    def _short_dream_memory_point_text(value: Any, limit: int = 96) -> str:
        text = re.sub(r"\s+", " ", str(value or "").strip())
        if not text:
            return ""

        relationship_match = re.search(r"(?:触发关系(?:有)?|比较明显的触发关系有)[：:]\s*([^。\n]+)", text)
        relationship = ""
        if relationship_match:
            relationship = re.sub(r"[，,；;].*$", "", relationship_match.group(1)).strip()

        has_raw_dialogue = any(
            marker in text
            for marker in ("用户触发", "AI回应", "可保留的聊天印象", "/ AI回应", "原文")
        )
        if has_raw_dialogue:
            user_match = re.search(r"用户触发[：:]\s*([^/。\n]+)", text)
            ai_match = re.search(r"AI回应[：:]\s*([^。\n]+)", text)
            user_text = user_match.group(1).strip() if user_match else ""
            ai_text = ai_match.group(1).strip() if ai_match else ""
            if user_text or ai_text:
                parts = []
                if relationship:
                    parts.append(f"{relationship}互动")
                if user_text:
                    parts.append(f"用户说「{_truncate_text(user_text, 24)}」")
                if ai_text:
                    parts.append(f"AI回应「{_truncate_text(ai_text, 28)}」")
                return _truncate_text("，".join(parts) + "。", limit)
            text = re.split(r"可保留的聊天印象|用户触发|AI回应|原文", text, maxsplit=1)[0].strip()

        text = re.sub(r"^\d{4}-\d{2}-\d{2}\s*做梦整理[：:]\s*", "", text).strip()
        text = re.split(r"可保留的聊天印象|用户触发|AI回应|原文", text, maxsplit=1)[0].strip()
        return _truncate_text(text, limit)

    @staticmethod
    def _normalize_dream_memory_changes(items: Any, fallback: list[dict[str, Any]]) -> list[dict[str, Any]]:
        normalized: list[dict[str, Any]] = []
        for item in _as_dict_list(items):
            title = _truncate_text(str(item.get("title") or item.get("topic") or "").strip(), 80)
            content = DreamWorkerService._short_dream_memory_point_text(
                item.get("memory_point")
                or item.get("content")
                or DreamWorkerService._event_memory_point_from_item(item),
                96,
            )
            reason = _truncate_text(str(item.get("reason") or item.get("why_it_matters") or "").strip(), 240)
            if not title or not content or not reason:
                continue
            normalized.append(
                {
                    "change_type": "add_memory",
                    "category": str(item.get("category") or "dream_daily_summary").strip() or "dream_daily_summary",
                    "topic": title,
                    "title": title,
                    "content": content,
                    "memory_point": content,
                    "event_date": str(item.get("event_date") or "").strip(),
                    "who": _truncate_text(str(item.get("who") or item.get("relationship") or "").strip(), 80),
                    "what_happened": _truncate_text(str(item.get("what_happened") or "").strip(), 160),
                    "said_or_agreed": _truncate_text(str(item.get("said_or_agreed") or "").strip(), 160),
                    "reason": reason,
                    "usage": _truncate_text(str(item.get("usage", "")).strip(), 180),
                    "confidence": float(item.get("confidence", 0.6) or 0.6),
                    "source_signal_ids": _as_string_list(item.get("source_signal_ids") or item.get("source_ids")),
                    "write_target": str(item.get("write_target") or "memory_item:dream_consolidated"),
                    "review_status": str(item.get("review_status") or "pending"),
                }
            )
        return normalized or fallback

    @staticmethod
    def _event_memory_point_from_item(item: dict[str, Any]) -> str:
        event_date = str(item.get("event_date") or "").strip()
        who = str(item.get("who") or item.get("relationship") or "").strip()
        what_happened = str(item.get("what_happened") or "").strip()
        said_or_agreed = str(item.get("said_or_agreed") or "").strip()
        parts = []
        if event_date:
            parts.append(event_date)
        if who:
            parts.append(who)
        if what_happened:
            parts.append(what_happened)
        if said_or_agreed:
            parts.append(said_or_agreed)
        return "，".join(parts)

    @staticmethod
    def _normalize_dream_skill_candidates(items: Any, fallback: list[dict[str, Any]]) -> list[dict[str, Any]]:
        normalized: list[dict[str, Any]] = []
        for item in _as_dict_list(items):
            skill_key = str(item.get("skill_key", "")).strip()
            name = _truncate_text(str(item.get("name") or item.get("display_name") or "").strip(), 80)
            content = _truncate_text(
                str(item.get("what_is_skill") or item.get("content") or item.get("description") or "").strip(),
                220,
            )
            reason = _truncate_text(str(item.get("reason") or item.get("why_this_skill") or "").strip(), 240)
            if not skill_key or not name or not content or not reason:
                continue
            eval_cases: list[dict[str, Any]] = []
            for case in _as_dict_list(item.get("eval_cases")):
                title = _truncate_text(str(case.get("title") or "").strip(), 60)
                input_text = _truncate_text(str(case.get("input") or "").strip(), 220)
                if not title or not input_text:
                    continue
                eval_cases.append(
                    {
                        "case_id": str(case.get("case_id") or new_id("case")),
                        "title": title,
                        "speaker_identity": _truncate_text(str(case.get("speaker_identity") or "朋友").strip(), 40),
                        "relationship": _truncate_text(str(case.get("relationship") or "其他角色").strip(), 40),
                        "input": input_text,
                    }
                )
            source_relationships = _as_string_list(item.get("source_relationships"))
            normalized.append(
                {
                    "change_type": "add_skill_candidate",
                    "skill_key": skill_key,
                    "name": name,
                    "content": content,
                    "reason": reason,
                    "confidence": float(item.get("confidence", 0.6) or 0.6),
                    "why_this_skill": _truncate_text(str(item.get("why_this_skill") or reason).strip(), 280),
                    "usage": _truncate_text(str(item.get("usage", "")).strip(), 280),
                    "application_scenarios": _as_string_list(
                        item.get("application_scenarios")
                        or item.get("usage_scenarios")
                        or item.get("scenarios")
                    ),
                    "skill_purpose": _truncate_text(str(item.get("skill_purpose", "")).strip(), 260),
                    "skill_test_plan": _truncate_text(
                        str(item.get("skill_test_plan") or item.get("test_plan") or "").strip(),
                        260,
                    ),
                    "trigger_rule": _truncate_text(str(item.get("trigger_rule", "")).strip(), 280),
                    "test_plan": _truncate_text(str(item.get("test_plan") or item.get("skill_test_plan") or "").strip(), 280),
                    "source_relationships": source_relationships,
                    "eval_cases": eval_cases,
                    "write_target": str(item.get("write_target") or "skill_candidate:sandbox"),
                    "review_status": str(item.get("review_status") or "pending"),
                }
            )
        return normalized or fallback

    @staticmethod
    def _normalize_dream_persona_adjustments(items: Any, fallback: list[dict[str, Any]]) -> list[dict[str, Any]]:
        normalized: list[dict[str, Any]] = []
        for item in _as_dict_list(items):
            title = _truncate_text(str(item.get("title") or item.get("name") or "").strip(), 80)
            content = _truncate_text(str(item.get("content", "")).strip(), 360)
            if not title or not content:
                continue
            normalized.append(
                {
                    "change_type": "adjust_persona",
                    "title": title,
                    "content": content,
                    "evidence_count": int(item.get("evidence_count", 0) or 0),
                    "confidence": float(item.get("confidence", 0.6) or 0.6),
                    "why_it_matters": _truncate_text(str(item.get("why_it_matters", "")).strip(), 240),
                    "write_target": str(item.get("write_target") or "persona_facets:pending_review"),
                    "review_status": str(item.get("review_status") or "pending"),
                }
            )
        return normalized if normalized else fallback

    @staticmethod
    def _normalize_dream_knowledge_gaps(items: Any, fallback: list[dict[str, Any]]) -> list[dict[str, Any]]:
        normalized: list[dict[str, Any]] = []
        for item in _as_dict_list(items):
            title = _truncate_text(str(item.get("title", "")).strip(), 80)
            content = _truncate_text(str(item.get("content", "")).strip(), 280)
            if not title or not content:
                continue
            normalized.append(
                {
                    "title": title,
                    "content": content,
                    "source_id": str(item.get("source_id", "")).strip(),
                    "why_it_matters": _truncate_text(str(item.get("why_it_matters", "")).strip(), 220),
                    "next_action": _truncate_text(str(item.get("next_action", "")).strip(), 220),
                }
            )
        return normalized or fallback

    @staticmethod
    def _with_review_metadata(items: list[dict[str, Any]], write_target: str) -> list[dict[str, Any]]:
        enriched: list[dict[str, Any]] = []
        for item in items:
            next_item = dict(item)
            next_item.setdefault("write_target", write_target)
            next_item.setdefault("review_status", "pending")
            enriched.append(next_item)
        return enriched

    def _organize_dream_artifacts(
        self,
        run: dict[str, Any],
        signals: list[dict[str, Any]],
        memory_changes: list[dict[str, Any]],
        skill_candidates: list[dict[str, Any]],
        persona_adjustments: list[dict[str, Any]],
        knowledge_gaps: list[dict[str, Any]],
        curator_note: str = "",
    ) -> dict[str, Any]:
        client = self._dream_organization_client()
        if not client:
            raise ServiceError(
                422,
                "model_required",
                "开始记忆处理需要先配置并启用真实模型，用于 AI 提取短记忆点、人设修正判断和 Skill 候选生成。",
            )

        current_persona = PersonaAIService(self.database_url).current()
        current_insights = PersonaAIService(self.database_url).insights()
        signal_briefs = [
            {
                "signal_type": signal.get("signal_type", ""),
                "title": signal.get("title", ""),
                "summary": signal.get("summary", ""),
                "source_id": signal.get("source_id", ""),
                "source_type": signal.get("source_type", ""),
                "relationship": (signal.get("evidence", {}) or {}).get("relationship", ""),
                "strength": signal.get("strength", 0),
                "evidence": {
                    "user": (signal.get("evidence", {}) or {}).get("user", ""),
                    "assistant": (signal.get("evidence", {}) or {}).get("assistant", ""),
                    "content": (signal.get("evidence", {}) or {}).get("content", ""),
                },
            }
            for signal in signals[:12]
        ]
        persona_context = {
            "current": current_persona,
            "insights": {
                "languageStyle": current_insights.get("languageStyle", {}),
                "memoryIndex": (current_insights.get("memoryIndex") or [])[:8],
                "baseMemory": current_insights.get("baseMemory", {}),
                "distillationMethod": current_insights.get("distillationMethod", {}),
                "qualityChecklist": current_insights.get("qualityChecklist", {}),
                "facetSummary": current_insights.get("facetSummary", {}),
            },
        }

        memory_prompt_payload = {
            "run": {
                "run_id": run["run_id"],
                "run_date": run["run_date"],
                "direction": run["direction"],
            },
            "definitions": self._dream_artifact_definitions(),
            "skill": self._dream_memory_skill(),
            "skill_context": GenerationSkillService().prompt_payload(DREAM_MEMORY_ORGANIZATION_SKILL_KEY),
            "curator_note": curator_note,
            "signals": signal_briefs,
            "input_candidates": {"memory_change_hints": memory_changes[:8]},
        }
        memory_messages = [
            {
                "role": "system",
                "content": (
                    "优先遵守输入 JSON 里的 dream-memory-point-condensation Skill 文件；如果 Skill 未加载，再使用本条内置规则兜底。"
                    "你正在执行 dream_memory_point_condensation skill：把做梦阶段的信号压缩成少量短记忆点。"
                    "你只能基于输入证据工作，不能新增事实、不能把原文重新贴一遍、不能写成长段复盘。"
                    "每个记忆点必须是具体事件记忆：哪天、谁/什么关系、说了什么或做了什么、是否形成约定或后续提醒。"
                    "不要把记忆点写成泛化互动规则；规则类内容交给人设修正或 Skill 候选。只输出 JSON。"
                ),
            },
            {
                "role": "user",
                "content": (
                    "请把下面输入压成几条短记忆点。\n"
                    "规则：\n"
                    "1. 只保留以后值得调用的具体事件信息，不要复述原文，不要保留乱码问号。\n"
                    "2. 每条记忆点都要包含标题、短句记忆点、事件日期、对象/关系、发生了什么、说过什么或形成了什么约定、用途、证据引用和置信度。\n"
                    "3. 如果多个信号重复，合并成一条；如果证据不稳，降低置信度。\n"
                    "4. 记忆点要像“2026-05-27，熟人朋友随口问在干嘛，AI用玩笑语气回应并顺势反问安排”这种事件记录，而不是“熟人朋友场景要轻松回复”这种规则。\n"
                    "5. 记忆点要尽量短，最好一两句就说完。\n\n"
                    f"输入 JSON:\n{dumps(memory_prompt_payload)}\n\n"
                    "返回 JSON 形状：\n"
                    "{"
                    '"memory_points":[{"title":"","content":"","memory_point":"","event_date":"","who":"","what_happened":"","said_or_agreed":"","usage":"","source_signal_ids":[],"confidence":0.0,"category":"","topic":"","reason":"","write_target":"memory_item:dream_consolidated","review_status":"pending"}],'
                    '"brief_memory_points":[""],'
                    '"organization":{"required":true,"trigger":"start_memory_processing","mode":"ai","enabled":true,"skill_key":"dream_memory_organization","skill_name":"新记忆点压缩","reason":""}'
                    "}"
                ),
            },
        ]
        memory_parsed, memory_result = self._dream_ai_json(
            client,
            "短记忆点压缩",
            "做梦记忆点压缩",
            memory_messages,
            "dream_memory_point_condensation_failed",
            "开始记忆处理需要先配置并启用真实模型，用于 AI 提取短记忆点、人设修正判断和 Skill 候选生成。",
        )
        refined_memory_changes = self._normalize_dream_memory_changes(
            memory_parsed.get("memory_points") or memory_parsed.get("memory_changes"),
            memory_changes,
        )
        if signals and not refined_memory_changes:
            raise ServiceError(502, "dream_memory_point_condensation_invalid", "AI 记忆整理没有返回可用的短记忆点")
        brief_memory_points = []
        for item in _as_string_list(memory_parsed.get("brief_memory_points")):
            brief_point = self._short_dream_memory_point_text(item, 80)
            if brief_point:
                brief_memory_points.append(brief_point)
        brief_memory_points = _unique_texts(brief_memory_points)
        if not brief_memory_points:
            for item in refined_memory_changes:
                brief_point = self._short_dream_memory_point_text(item.get("content") or item.get("reason") or "", 80)
                if brief_point:
                    brief_memory_points.append(brief_point)
        memory_changes = self._with_review_metadata(refined_memory_changes, "memory_item:dream_consolidated")
        memory_organization = self._dream_skill_organization(
            DREAM_MEMORY_ORGANIZATION_SKILL_KEY,
            self._dream_memory_skill()["name"],
            {"reason": f"已压缩出 {len(memory_changes)} 条短记忆点"},
            "ai",
        )
        memory_organization.update(
            {
                "step_key": "memory_point_condensation",
                "step_label": "整理短记忆点",
                "prompt_brief": "输入 run / definitions / skill / curator_note / signals / memory_change_hints；规则是只保留具体事件，不复述原文，记忆点必须短、可追溯、可回写。",
                "provider": getattr(memory_result, "provider", ""),
                "model": getattr(memory_result, "model", ""),
                "latency_ms": getattr(memory_result, "latency_ms", 0),
            }
        )

        persona_prompt_payload = {
            "run": {
                "run_id": run["run_id"],
                "run_date": run["run_date"],
                "direction": run["direction"],
            },
            "definitions": self._dream_artifact_definitions(),
            "skill": self._dream_persona_judge_skill(),
            "skill_context": GenerationSkillService().prompt_payload(DREAM_PERSONA_JUDGE_SKILL_KEY),
            "curator_note": curator_note,
            "signals": signal_briefs,
            "memory_points": memory_changes[:8],
            "persona_context": persona_context,
        }
        persona_messages = [
            {
                "role": "system",
                "content": (
                    "优先遵守输入 JSON 里的 dream-persona-correction-judge Skill 文件；如果 Skill 未加载，再使用本条内置规则兜底。"
                    "你正在执行 dream_persona_correction_judge skill：根据场景、关系和聊天对话，判断这轮需不需要修正人设。"
                    "如果没有明显偏差，needs_adjustment 必须为 false，persona_adjustments 也必须为空。"
                    "如果需要修正，只输出待确认建议，不要直接改正式人设。只输出 JSON。"
                ),
            },
            {
                "role": "user",
                "content": (
                    "请根据当前场景判断是否需要人设修正。\n"
                    "规则：\n"
                    "1. 只根据当前场景、对话、关系信号和当前人设摘要判断，不要泛化到别的场景。\n"
                    "2. 只有确实需要修正时才输出建议；不需要时请明确返回 false，并让 persona_adjustments 为空数组。\n"
                    "3. 如果需要修正，每条建议都要说明为什么是这轮场景需要修。\n"
                    "4. 这层以后要复用到养成人设流程，所以输出必须稳定、结构化、可追溯。\n\n"
                    f"输入 JSON:\n{dumps(persona_prompt_payload)}\n\n"
                    "返回 JSON 形状：\n"
                    "{"
                    '"needs_adjustment":false,'
                    '"persona_judge_reason":"",'
                    '"persona_adjustments":[{"change_type":"adjust_persona","title":"","content":"","evidence_count":0,"confidence":0.0,"why_it_matters":"","write_target":"persona_facets:pending_review","review_status":"pending"}],'
                    '"organization":{"required":true,"trigger":"start_memory_processing","mode":"ai","enabled":true,"skill_key":"dream_persona_correction_judge","skill_name":"人设修正判断","reason":""}'
                    "}"
                ),
            },
        ]
        persona_parsed, persona_result = self._dream_ai_json(
            client,
            "人设修正判断",
            "做梦人设修正判断",
            persona_messages,
            "dream_persona_correction_judge_failed",
            "开始记忆处理需要先配置并启用真实模型，用于 AI 提取短记忆点、人设修正判断和 Skill 候选生成。",
        )
        needs_adjustment = bool(persona_parsed.get("needs_adjustment") or persona_parsed.get("needs_persona_adjustment"))
        persona_judge_reason = _truncate_text(
            str(persona_parsed.get("persona_judge_reason") or persona_parsed.get("reason") or "").strip(),
            240,
        )
        refined_persona_adjustments = self._normalize_dream_persona_adjustments(
            persona_parsed.get("persona_adjustments"),
            persona_adjustments,
        )
        if needs_adjustment and not refined_persona_adjustments:
            refined_persona_adjustments = self._normalize_dream_persona_adjustments(persona_adjustments, [])
        if not needs_adjustment:
            refined_persona_adjustments = []
            if not persona_judge_reason:
                persona_judge_reason = "这轮场景没有出现稳定的人设偏差，先不做修正。"
        refined_persona_adjustments = self._with_review_metadata(
            refined_persona_adjustments,
            "persona_facets:pending_review",
        )
        persona_organization = self._dream_skill_organization(
            DREAM_PERSONA_JUDGE_SKILL_KEY,
            self._dream_persona_judge_skill()["name"],
            {"reason": persona_judge_reason or ("需要修正" if needs_adjustment else "暂不需要修正")},
            "ai",
        )
        persona_organization.update(
            {
                "step_key": "persona_correction_judge",
                "step_label": "判断人设修正",
                "prompt_brief": "输入 run / definitions / skill / curator_note / signals / memory_points / persona_context；规则是先判断这轮需不需要修正人设，不需要就返回 false 和空数组，需要才给待确认建议。",
                "provider": getattr(persona_result, "provider", ""),
                "model": getattr(persona_result, "model", ""),
                "latency_ms": getattr(persona_result, "latency_ms", 0),
                "needs_adjustment": needs_adjustment,
            }
        )

        skill_prompt_payload = {
            "run": {
                "run_id": run["run_id"],
                "run_date": run["run_date"],
                "direction": run["direction"],
            },
            "definitions": self._dream_artifact_definitions(),
            "skill": self._dream_skill_generator_skill(),
            "skill_context": GenerationSkillService().prompt_payload(DREAM_SKILL_CANDIDATE_SKILL_KEY),
            "curator_note": curator_note,
            "signals": signal_briefs,
            "memory_points": memory_changes[:8],
            "needs_persona_adjustment": needs_adjustment,
            "persona_judge_reason": persona_judge_reason,
            "persona_adjustments": refined_persona_adjustments[:6],
            "persona_context": persona_context,
        }
        skill_messages = [
            {
                "role": "system",
                "content": (
                    "优先遵守输入 JSON 里的 dream-skill-candidate-generator Skill 文件；如果 Skill 未加载，再使用本条内置规则兜底。"
                    "你正在执行 dream_skill_candidate_generator skill：先判断这轮是否需要新增 Skill，再把可复用、可测试的行为能力单独抽成 Skill 候选。"
                    "如果不需要新增，直接返回 needs_new_skill=false 和空数组，不要硬塞候选。"
                    "如果需要新增，每个候选都必须说明是什么、为什么新增、应用场景是什么、怎么测。"
                    "不要把一次性建议当 Skill，也不要写成长段复盘。只输出 JSON。"
                ),
            },
            {
                "role": "user",
                "content": (
                    "请根据下面的场景和人设判断结果，先判断是否需要新增 Skill，再决定是否生成 Skill 候选。\n"
                    "规则：\n"
                    "1. 先判断是否需要新增 Skill，输出 needs_new_skill 和 skill_judge_reason。\n"
                    "2. 如果不需要，skill_candidates 必须是空数组，直接说明本次做梦没有生成 skill。\n"
                    "3. 如果需要，只输出真正可复用、可测试、可独立调用的行为能力。\n"
                    "4. 每个候选必须说明 skill 是什么、为什么新增、应用场景是什么、触发条件、测试方式。\n"
                    "5. 应用场景要写成可直接理解的短句或短列表，测试方式要能直接落到成长页 Sandbox 的 eval_cases。\n"
                    "6. 不要把一次性建议硬塞成 Skill。\n\n"
                    f"输入 JSON:\n{dumps(skill_prompt_payload)}\n\n"
                    "返回 JSON 形状：\n"
                    "{"
                    '"needs_new_skill":true,'
                    '"skill_judge_reason":"",'
                    '"skill_purpose":"",'
                    '"skill_test_plan":"",'
                    '"skill_candidates":[{"change_type":"add_skill_candidate","skill_key":"","name":"","content":"","reason":"","confidence":0.0,"why_this_skill":"","usage":"","application_scenarios":[""],"skill_purpose":"","skill_test_plan":"","trigger_rule":"","test_plan":"","source_relationships":[],"eval_cases":[{"case_id":"","title":"","speaker_identity":"","relationship":"","input":""}],"write_target":"skill_candidate:sandbox","review_status":"pending"}],'
                    '"organization":{"required":true,"trigger":"start_memory_processing","mode":"ai","enabled":true,"skill_key":"dream_skill_candidate_generator","skill_name":"Skill 候选生成","reason":""}'
                    "}"
                ),
            },
        ]
        skill_candidate_seed_items = self._skill_candidates(signals, curator_note)
        skill_generation_error = ""
        skill_parsed: dict[str, Any] = {}
        skill_result: Any = None
        try:
            skill_parsed, skill_result = self._dream_ai_json(
                client,
                "Skill 候选生成",
                "做梦 Skill 候选生成",
                skill_messages,
                "dream_skill_candidate_generator_failed",
                "开始记忆处理需要先配置并启用真实模型，用于 AI 提取短记忆点、人设修正判断和 Skill 候选生成。",
            )
        except ServiceError as exc:
            skill_generation_error = exc.message
        refined_skill_candidates = self._normalize_dream_skill_candidates(
            skill_parsed.get("skill_candidates") if skill_parsed else None,
            skill_candidate_seed_items,
        )
        needs_new_skill_raw = skill_parsed.get("needs_new_skill") if skill_parsed else None
        if isinstance(needs_new_skill_raw, bool):
            needs_new_skill = needs_new_skill_raw
        elif isinstance(needs_new_skill_raw, (int, float)):
            needs_new_skill = bool(needs_new_skill_raw)
        else:
            needs_new_skill_text = str(needs_new_skill_raw or "").strip().lower()
            if needs_new_skill_text in {"1", "true", "yes", "on"}:
                needs_new_skill = True
            elif needs_new_skill_text in {"0", "false", "no", "off", ""}:
                needs_new_skill = False
            else:
                needs_new_skill = bool(refined_skill_candidates)
        skill_judge_reason = _truncate_text(
            str((skill_parsed.get("skill_judge_reason") if skill_parsed else "") or (skill_parsed.get("reason") if skill_parsed else "") or "").strip(),
            240,
        )
        if skill_generation_error:
            refined_skill_candidates = self._normalize_dream_skill_candidates(skill_candidate_seed_items, [])
            needs_new_skill = bool(refined_skill_candidates)
            if needs_new_skill:
                skill_judge_reason = _truncate_text(f"{skill_generation_error}；已降级为本地候选。", 240)
            else:
                skill_judge_reason = _truncate_text(f"{skill_generation_error}；本轮先不生成 Skill。", 240)
        if needs_new_skill and not refined_skill_candidates and signals:
            refined_skill_candidates = self._normalize_dream_skill_candidates(skill_candidate_seed_items, [])
        if not needs_new_skill:
            refined_skill_candidates = []
        if not needs_new_skill and not skill_judge_reason:
            skill_judge_reason = "本次做梦没有生成 Skill。"
        if needs_new_skill and not skill_judge_reason:
            skill_judge_reason = "AI 判断本轮有可复用、可测试的行为模式，适合新增 Skill。"
        refined_skill_candidates = self._with_review_metadata(
            refined_skill_candidates,
            "skill_candidate:sandbox",
        )
        skill_purpose = _truncate_text(
            str(
                skill_parsed.get("skill_purpose")
                or (refined_skill_candidates[0].get("skill_purpose") if refined_skill_candidates else "")
                or (refined_skill_candidates[0].get("usage") if refined_skill_candidates else "")
                or "",
            ).strip(),
            240,
        )
        skill_test_plan = _truncate_text(
            str(
                skill_parsed.get("skill_test_plan")
                or (refined_skill_candidates[0].get("skill_test_plan") if refined_skill_candidates else "")
                or (refined_skill_candidates[0].get("test_plan") if refined_skill_candidates else "")
                or "",
            ).strip(),
            240,
        )
        if not skill_purpose and refined_skill_candidates:
            skill_purpose = _truncate_text(
                str(refined_skill_candidates[0].get("why_this_skill") or refined_skill_candidates[0].get("reason") or "").strip(),
                240,
            )
        if not skill_test_plan and refined_skill_candidates:
            skill_test_plan = _truncate_text(str(refined_skill_candidates[0].get("test_plan") or "").strip(), 240)
        skill_organization = self._dream_skill_organization(
            DREAM_SKILL_CANDIDATE_SKILL_KEY,
            self._dream_skill_generator_skill()["name"],
            {
                "reason": (
                    skill_judge_reason
                    or (skill_purpose or f"已生成 {len(refined_skill_candidates)} 个可测试 Skill 候选")
                    if needs_new_skill
                    else "本轮 AI 判断不需要新增 Skill"
                ),
            },
            "fallback" if skill_generation_error else "ai",
        )
        skill_organization.update(
            {
                "step_key": "skill_candidate_generator",
                "step_label": "判断是否新增 Skill",
                "prompt_brief": "输入 run / definitions / skill / curator_note / signals / memory_points / persona_judge_reason / persona_adjustments / persona_context；规则是先判断是否需要新增 Skill，再说明是什么、为什么新增、有什么用、怎么测。",
                "provider": getattr(skill_result, "provider", ""),
                "model": getattr(skill_result, "model", ""),
                "latency_ms": getattr(skill_result, "latency_ms", 0),
                "fallback_reason": skill_generation_error,
            }
        )
        refined_knowledge_gaps = self._normalize_dream_knowledge_gaps(knowledge_gaps, [])
        task_lineage = [memory_organization, persona_organization, skill_organization]
        total_latency_ms = sum(int(item.get("latency_ms", 0) or 0) for item in task_lineage)
        return {
            "memory_points": memory_changes,
            "brief_memory_points": brief_memory_points,
            "memory_changes": memory_changes,
            "skill_candidates": refined_skill_candidates,
            "persona_adjustments": refined_persona_adjustments,
            "needs_persona_adjustment": needs_adjustment,
            "persona_judge_reason": persona_judge_reason,
            "needs_new_skill": needs_new_skill,
            "skill_judge_reason": skill_judge_reason,
            "skill_purpose": skill_purpose,
            "skill_test_plan": skill_test_plan,
            "knowledge_gaps": refined_knowledge_gaps,
            "organization": {
                **memory_organization,
                "total_latency_ms": total_latency_ms,
                "task_lineage": task_lineage,
            },
        }

    def start_scheduler(self, interval_seconds: int = 60) -> dict[str, Any]:
        global _DREAM_SCHEDULER_STARTED
        with _DREAM_SCHEDULER_LOCK:
            if _DREAM_SCHEDULER_STARTED:
                return {"enabled": True, "already_started": True, "interval_seconds": interval_seconds}
            _DREAM_SCHEDULER_STARTED = True
            thread = threading.Thread(
                target=self._scheduler_loop,
                args=(interval_seconds,),
                name="dream-worker-scheduler",
                daemon=True,
            )
            thread.start()
        return {"enabled": True, "already_started": False, "interval_seconds": interval_seconds}

    def _scheduler_loop(self, interval_seconds: int) -> None:
        while True:
            try:
                self.run_due_daily()
            except Exception as exc:
                print(f"[dream-worker] daily check failed: {exc}")
            time.sleep(max(30, interval_seconds))

    def run_due_daily(self) -> dict[str, Any]:
        local_now = datetime.now(DREAM_TIMEZONE)
        if local_now.hour == 0 and local_now.minute < 5:
            return {"created": False, "reason": "wait_until_after_midnight"}
        target_date = (local_now.date() - timedelta(days=1)).isoformat()
        run_key = f"daily:{target_date}"
        existing = self._get_run_by_key(run_key)
        if existing:
            return {"created": False, "run": existing, "reason": "already_exists"}
        run = self.create_run({"run_date": target_date, "trigger_type": "daily", "direction": "daily_memory"})
        return {"created": True, "run": run}

    def list_runs(self, limit: int = 30) -> list[dict[str, Any]]:
        with connect(self.database_url) as conn:
            rows = conn.execute(
                """
                SELECT * FROM dream_run
                ORDER BY run_date DESC, created_at DESC
                LIMIT ?
                """,
                (max(1, min(limit, 100)),),
            ).fetchall()
        return [self._decode_run(row) for row in rows_to_dicts(rows)]

    def list_sources(self, run_date: str | None = None, include_processed: bool = True) -> dict[str, Any]:
        version = VersionService(self.database_url).active_version()
        normalized_date = self._normalize_run_date(str(run_date or ""))
        source_start, source_end = self._day_window_utc(normalized_date)
        processed_clause = "" if include_processed else "AND o.processed_by_dream = 0"
        with connect(self.database_url) as conn:
            rows = rows_to_dicts(
                conn.execute(
                    f"""
                    SELECT
                      o.*,
                      c.context_sync_enabled,
                      c.memory_capture_status,
                      c.created_at AS conversation_created_at,
                      c.updated_at AS conversation_updated_at
                    FROM observation_log o
                    LEFT JOIN conversation_record c ON c.conversation_id = o.conversation_id
                    WHERE o.version_id = ?
                      AND o.created_at >= ?
                      AND o.created_at < ?
                      AND COALESCE(c.context_sync_enabled, 1) = 1
                      {processed_clause}
                    ORDER BY o.created_at ASC
                    """,
                    (version["version_id"], source_start, source_end),
                ).fetchall()
            )
        conversations: dict[str, dict[str, Any]] = {}
        for row in rows:
            row["used_skills"] = loads(row.get("used_skills"), [])
            row["retrieved_memory_ids"] = loads(row.get("retrieved_memory_ids"), [])
            row["processed_by_dream"] = bool(row.get("processed_by_dream"))
            row["context_sync_enabled"] = bool(row.get("context_sync_enabled", 1))
            conversation_id = row.get("conversation_id") or "unknown"
            notes = str(row.get("notes") or "")
            relationship = "普通聊天对象"
            match = re.search(r"关系=([^；;]+)", notes)
            if match:
                relationship = match.group(1).strip()
            if conversation_id not in conversations:
                title = _truncate_text(str(row.get("user_input") or row.get("ai_response") or "同步对话"), 34)
                conversations[conversation_id] = {
                    "conversation_id": conversation_id,
                    "title": title,
                    "preview": _truncate_text(str(row.get("ai_response") or row.get("user_input") or ""), 96),
                    "relationship": relationship,
                    "context_sync_enabled": row["context_sync_enabled"],
                    "memory_capture_status": row.get("memory_capture_status") or "captured",
                    "created_at": row.get("conversation_created_at") or row.get("created_at"),
                    "updated_at": row.get("conversation_updated_at") or row.get("created_at"),
                    "observation_count": 0,
                    "processed_count": 0,
                    "observations": [],
                }
            item = conversations[conversation_id]
            item["observation_count"] += 1
            if row["processed_by_dream"]:
                item["processed_count"] += 1
            item["observations"].append(
                {
                    "observation_id": row.get("observation_id"),
                    "message_id": row.get("message_id"),
                    "created_at": row.get("created_at"),
                    "user_input": row.get("user_input") or "",
                    "ai_response": row.get("ai_response") or "",
                    "event_type": row.get("event_type") or "",
                    "risk_level": row.get("risk_level") or "low",
                    "relationship": relationship,
                    "processed_by_dream": row["processed_by_dream"],
                    "notes": notes,
                }
            )
        conversation_list = list(conversations.values())
        selected_ids = [
            obs["observation_id"]
            for conversation in conversation_list
            for obs in conversation["observations"]
            if obs.get("observation_id") and not obs.get("processed_by_dream")
        ]
        return {
            "run_date": normalized_date,
            "source_start_at": source_start,
            "source_end_at": source_end,
            "conversations": conversation_list,
            "total_observations": sum(item["observation_count"] for item in conversation_list),
            "processed_observations": sum(item["processed_count"] for item in conversation_list),
            "default_selected_observation_ids": selected_ids,
        }

    def get_run(self, run_id: str) -> dict[str, Any]:
        with connect(self.database_url) as conn:
            run = row_to_dict(conn.execute("SELECT * FROM dream_run WHERE run_id = ?", (run_id,)).fetchone())
        if not run:
            raise ServiceError(404, "dream_run_not_found", "做梦记录不存在")
        decoded = self._decode_run(run)
        if decoded.get("patch_id"):
            decoded["patch"] = self.get_patch(decoded["patch_id"])
        return decoded

    def create_run(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        version = VersionService(self.database_url).active_version()
        run_date = self._normalize_run_date(str(payload.get("run_date") or payload.get("target_date") or ""))
        trigger_type = str(payload.get("trigger_type") or "manual").strip() or "manual"
        direction = str(payload.get("direction") or "daily_memory").strip() or "daily_memory"
        run_key = str(payload.get("run_key") or "").strip()
        if not run_key:
            run_key = f"daily:{run_date}" if trigger_type == "daily" else f"manual:{run_date}:{new_id('dreamkey')}"
        existing = self._get_run_by_key(run_key)
        if existing:
            return existing
        run_id = new_id("dream")
        source_start, source_end = self._day_window_utc(run_date)
        now = now_iso()
        try:
            with connect(self.database_url) as conn:
                conn.execute(
                    """
                    INSERT INTO dream_run (
                      run_id, run_key, version_id, run_date, trigger_type, direction,
                      status, stage, progress, source_start_at, source_end_at,
                      summary_json, created_at, updated_at, started_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 'running', 'orient', 8, ?, ?, '{}', ?, ?, ?)
                    """,
                    (
                        run_id,
                        run_key,
                        version["version_id"],
                        run_date,
                        trigger_type,
                        direction,
                        source_start,
                        source_end,
                        now,
                        now,
                        now,
                    ),
                )
                conn.commit()
        except sqlite3.IntegrityError:
            existing = self._get_run_by_key(run_key)
            if existing:
                return existing
            raise
        selected_observation_ids = [
            str(item).strip()
            for item in payload.get("selected_observation_ids", [])
            if str(item).strip()
        ] if isinstance(payload.get("selected_observation_ids", []), list) else []
        curator_note = str(payload.get("curator_note") or payload.get("guidance") or "").strip()[:1200]
        include_processed = bool(payload.get("include_processed", False))
        return self._process_run(
            run_id,
            include_processed=include_processed,
            selected_observation_ids=selected_observation_ids,
            curator_note=curator_note,
        )

    def get_patch(self, patch_id: str) -> dict[str, Any]:
        with connect(self.database_url) as conn:
            patch = row_to_dict(conn.execute("SELECT * FROM dream_patch WHERE patch_id = ?", (patch_id,)).fetchone())
        if not patch:
            raise ServiceError(404, "dream_patch_not_found", "做梦结果不存在")
        return self._decode_patch(patch)

    def list_patches(self, limit: int = 30) -> list[dict[str, Any]]:
        with connect(self.database_url) as conn:
            rows = conn.execute(
                "SELECT * FROM dream_patch ORDER BY created_at DESC LIMIT ?",
                (max(1, min(limit, 100)),),
            ).fetchall()
        return [self._decode_patch(row) for row in rows_to_dicts(rows)]

    def apply_patch(self, patch_id: str) -> dict[str, Any]:
        patch = self.get_patch(patch_id)
        if patch["status"] == "applied":
            return patch
        if patch["status"] in {"skipped", "rollbacked", "rolled_back", "archived"}:
            raise ServiceError(409, "dream_patch_not_applicable", "这个做梦结果已经跳过或归档，不能再写入记忆库")
        patch_json = patch.get("patch") or {}
        changes = []
        if isinstance(patch_json, dict):
            changes = patch_json.get("memory_changes") or patch_json.get("memory_points") or []
        if not isinstance(changes, list):
            changes = []
        memory_index = MemoryService(self.database_url).ensure_index(
            patch["version_id"],
            "dream_consolidated",
            "做梦整理",
            "Dream Worker 每日整理后，等待或已经写入的长期记忆。",
        )
        now = now_iso()
        created: list[dict[str, Any]] = []
        with connect(self.database_url) as conn:
            for change in changes:
                if not isinstance(change, dict) or change.get("change_type") != "add_memory":
                    continue
                content = str(change.get("content", "")).strip()
                if not content:
                    continue
                memory_id = new_id("mem")
                conn.execute(
                    """
                    INSERT INTO memory_item (
                      memory_id, version_id, memory_index_id, category, topic, content,
                      source_type, trust_level, status, source_trace_id, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 'dream_worker', 'dream_consolidated', 'active', ?, ?)
                    """,
                    (
                        memory_id,
                        patch["version_id"],
                        memory_index.get("memory_index_id"),
                        str(change.get("category") or "dream_daily_summary"),
                        str(change.get("topic") or patch.get("title") or "每日做梦整理")[:120],
                        content,
                        patch_id,
                        now,
                    ),
                )
                created.append({"memory_id": memory_id, "content": content})
            source_observation_ids = patch.get("source_observation_ids") or []
            for observation_id in source_observation_ids:
                conn.execute(
                    "UPDATE observation_log SET processed_by_dream = 1 WHERE observation_id = ?",
                    (observation_id,),
                )
            if isinstance(patch_json, dict):
                patch_json["rollback"] = {
                    "can_rollback": True,
                    "reason": "本次写入的记忆已经用 patch_id 标记，可以从做梦结果页回滚。",
                    "created_memory_ids": [item["memory_id"] for item in created],
                }
            conn.execute(
                """
                UPDATE dream_patch
                SET status = 'applied', patch_json = ?, applied_at = ?, updated_at = ?
                WHERE patch_id = ?
                """,
                (dumps(patch_json), now, now, patch_id),
            )
            conn.execute(
                """
                UPDATE dream_run
                SET status = 'applied', stage = 'applied', progress = 100, updated_at = ?
                WHERE run_id = ?
                """,
                (now, patch["run_id"]),
            )
            conn.commit()
        applied = self.get_patch(patch_id)
        applied["created_memory_items"] = created
        return applied

    def skip_patch(self, patch_id: str) -> dict[str, Any]:
        patch = self.get_patch(patch_id)
        if patch["status"] == "applied":
            raise ServiceError(409, "dream_patch_already_applied", "这个做梦结果已经写入记忆库，不能跳过")
        now = now_iso()
        with connect(self.database_url) as conn:
            conn.execute(
                "UPDATE dream_patch SET status = 'skipped', updated_at = ? WHERE patch_id = ?",
                (now, patch_id),
            )
            conn.execute(
                "UPDATE dream_run SET status = 'skipped', stage = 'skipped', updated_at = ? WHERE run_id = ?",
                (now, patch["run_id"]),
            )
            conn.commit()
        return self.get_patch(patch_id)

    def rollback_patch(self, patch_id: str) -> dict[str, Any]:
        patch = self.get_patch(patch_id)
        if patch["status"] != "applied":
            raise ServiceError(409, "dream_patch_not_applied", "只有已经应用的做梦结果可以回滚")
        now = now_iso()
        with connect(self.database_url) as conn:
            deleted = conn.execute(
                "DELETE FROM memory_item WHERE source_type = 'dream_worker' AND source_trace_id = ?",
                (patch_id,),
            ).rowcount
            patch_json = patch.get("patch") if isinstance(patch.get("patch"), dict) else {}
            patch_json["rollback"] = {
                "can_rollback": False,
                "rolled_back": True,
                "rolled_back_memory_count": deleted,
                "rolled_back_at": now,
            }
            conn.execute(
                """
                UPDATE dream_patch
                SET status = 'rolled_back', patch_json = ?, updated_at = ?
                WHERE patch_id = ?
                """,
                (dumps(patch_json), now, patch_id),
            )
            conn.execute(
                """
                UPDATE dream_run
                SET status = 'ready', stage = 'rolled_back', updated_at = ?
                WHERE run_id = ?
                """,
                (now, patch["run_id"]),
            )
            conn.commit()
        rolled_back = self.get_patch(patch_id)
        rolled_back["rolled_back_memory_count"] = deleted
        return rolled_back

    def scheduler_status(self) -> dict[str, Any]:
        return {"enabled": _DREAM_SCHEDULER_STARTED, "timezone": str(DREAM_TIMEZONE), "daily_after": "00:05"}

    def _process_run(
        self,
        run_id: str,
        include_processed: bool = False,
        selected_observation_ids: list[str] | None = None,
        curator_note: str = "",
    ) -> dict[str, Any]:
        run: dict[str, Any] | None = None
        try:
            run = self.get_run(run_id)
            self._update_run(run_id, stage="orient", progress=18)
            sources = self._collect_sources(
                run,
                include_processed=include_processed,
                selected_observation_ids=selected_observation_ids or [],
            )
            if not sources["observations"]:
                self._skip_run_without_new_observations(run, sources)
                return self.get_run(run_id)
            self._update_run(
                run_id,
                stage="gather_signal",
                progress=45,
                source_observation_count=len(sources["observations"]),
                source_memory_count=len(sources["memories"]),
            )
            signals = self._gather_signals(sources)
            self._update_run(run_id, stage="consolidate", progress=72, signal_count=len(signals))
            memory_changes = self._consolidate_signals(run, signals, curator_note)
            self._update_run(run_id, stage="prune_index", progress=88, memory_change_count=len(memory_changes))
            patch = self._create_patch(run, sources, signals, memory_changes, curator_note)
            organized_memory_changes = (
                patch.get("patch", {}).get("memory_changes", memory_changes)
                if isinstance(patch.get("patch"), dict)
                else memory_changes
            )
            summary = self._build_summary(run, sources, signals, organized_memory_changes, patch, curator_note)
            self._mark_observations_processed(
                [item.get("observation_id", "") for item in sources.get("observations", []) if item.get("observation_id")]
            )
            patch_data = patch.get("patch", {}) if isinstance(patch.get("patch"), dict) else {}
            trace_payload = {
                "trace_type": "dream_run",
                "run_id": run["run_id"],
                "version_id": run["version_id"],
                "run_date": run["run_date"],
                "direction": run["direction"],
                "status": "ready",
                "stage": "ready",
                "patch_id": patch["patch_id"],
                "patch_status": patch["status"],
                "source_observation_ids": [
                    item.get("observation_id", "") for item in sources.get("observations", []) if item.get("observation_id")
                ],
                "source_memory_ids": [
                    item.get("memory_id", "") for item in sources.get("memories", []) if item.get("memory_id")
                ],
                "signal_count": len(signals),
                "memory_change_count": len(organized_memory_changes),
                "brief_memory_points": _as_string_list(patch_data.get("brief_memory_points")),
                "needs_persona_adjustment": bool(patch_data.get("needs_persona_adjustment")),
                "persona_judge_reason": str(patch_data.get("persona_judge_reason", "")).strip(),
                "needs_new_skill": bool(patch_data.get("needs_new_skill")),
                "skill_judge_reason": str(patch_data.get("skill_judge_reason", "")).strip(),
                "skill_purpose": str(patch_data.get("skill_purpose", "")).strip(),
                "skill_test_plan": str(patch_data.get("skill_test_plan", "")).strip(),
                "task_lineage": patch_data.get("organization", {}).get("task_lineage", [])
                if isinstance(patch_data.get("organization"), dict)
                else [],
                "total_latency_ms": int(patch_data.get("organization", {}).get("total_latency_ms", 0) or 0)
                if isinstance(patch_data.get("organization"), dict)
                else 0,
                "summary": summary,
                "curator_note": curator_note,
            }
            self._finish_run(
                run_id,
                patch["patch_id"],
                summary,
                len(signals),
                len(organized_memory_changes),
                trace_payload,
            )
            return self.get_run(run_id)
        except Exception as exc:
            message = exc.message if isinstance(exc, ServiceError) else str(exc)
            self._fail_run(run_id, message, run)
            if isinstance(exc, ServiceError):
                raise
            return self.get_run(run_id)

    def _collect_sources(
        self,
        run: dict[str, Any],
        include_processed: bool = False,
        selected_observation_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        processed_clause = "" if include_processed else "AND processed_by_dream = 0"
        selected_observation_ids = selected_observation_ids or []
        with connect(self.database_url) as conn:
            if selected_observation_ids:
                placeholders = ",".join("?" for _ in selected_observation_ids)
                observations = rows_to_dicts(
                    conn.execute(
                        f"""
                        SELECT * FROM observation_log
                        WHERE version_id = ?
                          AND observation_id IN ({placeholders})
                          AND conversation_id IN (
                            SELECT conversation_id FROM conversation_record WHERE context_sync_enabled = 1
                          )
                          {processed_clause}
                        ORDER BY created_at ASC
                        """,
                        [run["version_id"], *selected_observation_ids],
                    ).fetchall()
                )
            else:
                observations = rows_to_dicts(
                    conn.execute(
                        f"""
                        SELECT * FROM observation_log
                        WHERE version_id = ?
                          AND created_at >= ?
                          AND created_at < ?
                          AND conversation_id IN (
                            SELECT conversation_id FROM conversation_record WHERE context_sync_enabled = 1
                          )
                          {processed_clause}
                        ORDER BY created_at ASC
                        """,
                        (run["version_id"], run["source_start_at"], run["source_end_at"]),
                    ).fetchall()
                )
            memories = rows_to_dicts(
                conn.execute(
                    """
                    SELECT * FROM memory_item
                    WHERE version_id = ?
                      AND category = 'conversation_context'
                      AND source_type = 'conversation_sync'
                      AND created_at >= ?
                      AND created_at < ?
                    ORDER BY created_at ASC
                    """,
                    (run["version_id"], run["source_start_at"], run["source_end_at"]),
                ).fetchall()
            )
        for observation in observations:
            observation["used_skills"] = loads(observation.get("used_skills"), [])
            observation["retrieved_memory_ids"] = loads(observation.get("retrieved_memory_ids"), [])
            observation["processed_by_dream"] = bool(observation.get("processed_by_dream"))
        return {"observations": observations, "memories": memories}

    def _mark_observations_processed(self, observation_ids: list[str]) -> None:
        unique_ids = _unique_texts([str(item).strip() for item in observation_ids if str(item).strip()])
        if not unique_ids:
            return
        with connect(self.database_url) as conn:
            conn.executemany(
                "UPDATE observation_log SET processed_by_dream = 1 WHERE observation_id = ?",
                [(observation_id,) for observation_id in unique_ids],
            )
            conn.commit()

    def _gather_signals(self, sources: dict[str, Any]) -> list[dict[str, Any]]:
        signals: list[dict[str, Any]] = []
        for observation in sources.get("observations", []):
            user_input = str(observation.get("user_input", "")).strip()
            ai_response = str(observation.get("ai_response", "")).strip()
            if not user_input and not ai_response:
                continue
            notes = str(observation.get("notes", ""))
            relationship = "普通聊天对象"
            match = re.search(r"关系=([^；;]+)", notes)
            if match:
                relationship = match.group(1).strip()
            title = _truncate_text(user_input or ai_response, 42)
            signals.append(
                {
                    "signal_type": "synced_dialogue",
                    "title": title or "一次同步对话",
                    "summary": f"{relationship}触发下的一次真实互动。",
                    "evidence": {
                        "user": _truncate_text(user_input, 120),
                        "assistant": _truncate_text(ai_response, 160),
                        "relationship": relationship,
                    },
                    "source_id": observation.get("observation_id", ""),
                    "source_type": "observation_log",
                    "strength": 0.78 if ai_response else 0.52,
                }
            )
        if not signals:
            for memory in sources.get("memories", [])[:12]:
                content = str(memory.get("content", "")).strip()
                if not content:
                    continue
                signals.append(
                    {
                        "signal_type": "synced_memory",
                        "title": _truncate_text(memory.get("topic") or content, 42),
                        "summary": "来自已同步上下文的一条记忆片段。",
                        "evidence": {"content": _truncate_text(content, 220)},
                        "source_id": memory.get("memory_id", ""),
                        "source_type": "memory_item",
                        "strength": 0.62,
                    }
                )
        return signals[:24]

    def _consolidate_signals(
        self,
        run: dict[str, Any],
        signals: list[dict[str, Any]],
        curator_note: str = "",
    ) -> list[dict[str, Any]]:
        if not signals:
            return []
        ordered_signals = sorted(signals, key=lambda signal: float(signal.get("strength", 0) or 0), reverse=True)
        changes: list[dict[str, Any]] = []
        for signal in ordered_signals[:3]:
            evidence = signal.get("evidence", {}) if isinstance(signal.get("evidence"), dict) else {}
            relationship = str(evidence.get("relationship") or "").strip()
            title = _truncate_text(str(signal.get("title") or "同步互动").strip(), 42) or "同步互动"
            date_text = str(run.get("run_date") or "").strip()
            user_text = _truncate_text(str(evidence.get("user") or "").strip(), 36)
            assistant_text = _truncate_text(str(evidence.get("assistant") or "").strip(), 44)
            scene_label = relationship if relationship and relationship != "普通聊天对象" else "这次对话"
            short_parts = []
            if date_text:
                short_parts.append(date_text)
            short_parts.append(f"{scene_label}里")
            if user_text:
                short_parts.append(f"用户说「{user_text}」")
            if assistant_text:
                short_parts.append(f"AI回应「{assistant_text}」")
            short_point = "，".join(short_parts) + "。"
            if not user_text and not assistant_text:
                short_point = f"{date_text or '本次'}，{scene_label}中的互动值得留作后续记忆。"
            changes.append(
                {
                    "change_type": "add_memory",
                    "category": "dream_signal_memory",
                    "topic": title,
                    "content": _truncate_text(short_point, 160),
                    "reason": "这条信号在本轮里足够稳定，适合留作具体事件记忆。",
                    "usage": _truncate_text(f"以后遇到{relationship or '类似场景'}时，可回看这次具体互动。", 180),
                    "confidence": float(signal.get("strength", 0.68) or 0.68),
                    "source_signal_ids": [str(signal.get("source_id", "")).strip()] if str(signal.get("source_id", "")).strip() else [],
                    "write_target": "memory_item:dream_consolidated",
                    "review_status": "pending",
                }
            )
        return changes[:4]

    def _create_patch(
        self,
        run: dict[str, Any],
        sources: dict[str, Any],
        signals: list[dict[str, Any]],
        memory_changes: list[dict[str, Any]],
        curator_note: str = "",
    ) -> dict[str, Any]:
        patch_id = new_id("dpatch")
        now = now_iso()
        version = VersionService(self.database_url).get_version(run["version_id"])
        source_observation_ids = [item.get("observation_id", "") for item in sources.get("observations", []) if item.get("observation_id")]
        source_memory_ids = [item.get("memory_id", "") for item in sources.get("memories", []) if item.get("memory_id")]
        skill_candidate_seed_items = self._skill_candidates(signals, curator_note)
        persona_adjustments = self._persona_adjustments(signals, curator_note)
        knowledge_gaps = self._knowledge_gaps(signals)
        organization = self._organize_dream_artifacts(
            run,
            signals,
            memory_changes,
            skill_candidate_seed_items,
            persona_adjustments,
            knowledge_gaps,
            curator_note,
        )
        memory_points = organization.get("memory_points", memory_changes)
        brief_memory_points = organization.get("brief_memory_points", [])
        memory_changes = organization.get("memory_changes", memory_points)
        skill_candidate_seed_items = organization.get("skill_candidates", skill_candidate_seed_items)
        persona_adjustments = organization.get("persona_adjustments", persona_adjustments)
        knowledge_gaps = organization.get("knowledge_gaps", knowledge_gaps)
        needs_persona_adjustment = bool(organization.get("needs_persona_adjustment", len(persona_adjustments) > 0))
        persona_judge_reason = str(organization.get("persona_judge_reason", "")).strip()
        needs_new_skill = bool(organization.get("needs_new_skill", len(skill_candidate_seed_items) > 0))
        skill_judge_reason = str(organization.get("skill_judge_reason", "")).strip()
        skill_purpose = str(organization.get("skill_purpose", "")).strip()
        skill_test_plan = str(organization.get("skill_test_plan", "")).strip()
        skill_candidates: list[dict[str, Any]] = []
        for proposal in skill_candidate_seed_items:
            persisted = SkillCandidateService(self.database_url).create_from_dream(
                run["version_id"], run["run_id"], patch_id, proposal
            )
            if persisted is None:
                continue
            if persisted.get("candidate_id"):
                skill_candidates.append(
                    {
                        **proposal,
                        "candidate_id": persisted["candidate_id"],
                        "status": persisted["status"],
                        "source_patch_id": patch_id,
                    }
                )
            else:
                skill_candidates.append(proposal)
        strengths = self._strength_items(signals, memory_changes, persona_adjustments)
        weaknesses = self._weakness_items(signals, knowledge_gaps)
        review_plan = {
            "summary": "Dream Patch 只做人工确认和路由：短记忆点确认后写入长期记忆库，人设修正点只作待确认建议，Skill 候选先去成长页 Sandbox 验证。",
            "memory": {
                "title": "新记忆候选",
                "target": "memory_item / dream_consolidated",
                "action": "点击应用后写入长期记忆库，后续对话可召回。",
                "requires_review": True,
                "count": len(memory_changes),
            },
            "persona": {
                "title": "人设修正点",
                "target": "persona_facets / pending_review",
                "action": "本次只作为人设修正建议展示，后续再决定是否回写。",
                "requires_review": needs_persona_adjustment,
                "count": len(persona_adjustments),
            },
            "skill": {
                "title": "是否需要新增 Skill",
                "target": "skill_candidate / sandbox",
                "action": skill_judge_reason
                or ("AI 判断需要新增，先看 Skill 是什么和应用场景，再去成长页做 Sandbox 验证。" if needs_new_skill else "本次做梦没有生成 Skill。"),
                "requires_review": needs_new_skill,
                "count": len(skill_candidates),
            },
            "knowledge_gap": {
                "title": "知识缺口",
                "target": "补料提示",
                "action": "不写入正式库，用来提示后续应该补什么语料。",
                "requires_review": False,
                "count": len(knowledge_gaps),
            },
        }
        patch_json = {
            "run_id": run["run_id"],
            "run_date": run["run_date"],
            "direction": run["direction"],
            "curator_note": curator_note,
            "definitions": self._dream_artifact_definitions(),
            "review_plan": review_plan,
            "stages": self._stage_cards(len(source_observation_ids), len(signals), len(memory_changes), False),
            "signals": signals,
            "memory_points": memory_points,
            "brief_memory_points": brief_memory_points,
            "memory_changes": memory_changes,
            "new_memory_candidates": memory_changes,
            "new_skill_candidates": skill_candidates,
            "persona_adjustments": persona_adjustments,
            "needs_persona_adjustment": needs_persona_adjustment,
            "persona_judge_reason": persona_judge_reason,
            "needs_new_skill": needs_new_skill,
            "skill_judge_reason": skill_judge_reason,
            "skill_purpose": skill_purpose,
            "skill_test_plan": skill_test_plan,
            "knowledge_gaps": knowledge_gaps,
            "added": memory_changes + skill_candidates,
            "modified": persona_adjustments,
            "deleted": [],
            "strengths": strengths,
            "weaknesses": weaknesses,
            "rollback": {
                "can_rollback": False,
                "reason": "应用后会记录本次写入的记忆来源，届时可以回滚。",
            },
            "source": {
                "observation_count": len(source_observation_ids),
                "memory_count": len(source_memory_ids),
                "source_start_at": run["source_start_at"],
                "source_end_at": run["source_end_at"],
            },
            "organization": organization.get(
                "organization",
                {
                    "required": True,
                    "trigger": "start_memory_processing",
                    "mode": "local",
                    "enabled": True,
                    "skill_key": DREAM_MEMORY_ORGANIZATION_SKILL_KEY,
                    "skill_name": self._dream_organization_skill()["name"],
                },
            ),
            "likeness": self._likeness_items(signals, memory_changes),
        }
        title = f"{run['run_date']} AI 做梦结果"
        summary = (
            f"它读取了 {len(source_observation_ids)} 条同步对话，先压缩出 {len(memory_changes)} 条短记忆点，"
            f"再判断人设修正和 Skill 候选。"
            if signals
            else "这一天没有新的同步对话，暂时没有需要沉淀的记忆。"
        )
        with connect(self.database_url) as conn:
            conn.execute(
                """
                INSERT INTO dream_patch (
                  patch_id, run_id, version_id, target_version_no, status, title, summary,
                  patch_json, source_observation_ids, source_memory_ids, risk_level, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'generated', ?, ?, ?, ?, ?, 'low', ?, ?)
                """,
                (
                    patch_id,
                    run["run_id"],
                    run["version_id"],
                    version.get("version_no", ""),
                    title,
                    summary,
                    dumps(patch_json),
                    dumps(source_observation_ids),
                    dumps(source_memory_ids),
                    now,
                    now,
                ),
            )
            conn.commit()
        return self.get_patch(patch_id)

    def _build_summary(
        self,
        run: dict[str, Any],
        sources: dict[str, Any],
        signals: list[dict[str, Any]],
        memory_changes: list[dict[str, Any]],
        patch: dict[str, Any],
        curator_note: str = "",
    ) -> dict[str, Any]:
        observation_count = len(sources.get("observations", []))
        memory_count = len(sources.get("memories", []))
        patch_data = patch.get("patch", {}) if isinstance(patch.get("patch"), dict) else {}
        brief_memory_points = _as_string_list(patch_data.get("brief_memory_points"))
        needs_persona_adjustment = bool(patch_data.get("needs_persona_adjustment"))
        persona_judge_reason = str(patch_data.get("persona_judge_reason", "")).strip()
        skill_purpose = str(patch_data.get("skill_purpose", "")).strip()
        skill_test_plan = str(patch_data.get("skill_test_plan", "")).strip()
        needs_new_skill = bool(patch_data.get("needs_new_skill", len(patch_data.get("new_skill_candidates", [])) > 0))
        skill_judge_reason = str(patch_data.get("skill_judge_reason", "")).strip()
        return {
            "headline": "AI 已整理出本次的短记忆点" if signals else "这一天没有新的同步记忆",
            "run_date": run["run_date"],
            "feed": {
                "title": "今天喂给它什么",
                "description": f"{observation_count} 条同步对话，{memory_count} 条上下文片段。",
                "observation_count": observation_count,
                "memory_count": memory_count,
            },
            "remembered": {
                "title": "它记住了什么",
                "description": f"准备写入 {len(memory_changes)} 条短记忆候选；人设修正和 Skill 候选会先走各自确认/测试流。",
                "memory_change_count": len(memory_changes),
            },
            "likeness": {
                "title": "它变得更像了吗",
                "description": "看它有没有捕捉到更稳定的口吻、关系反应和聊天节奏。",
                "items": self._likeness_items(signals, memory_changes),
            },
            "stages": self._stage_cards(observation_count, len(signals), len(memory_changes), patch["status"] == "applied"),
            "signals": signals,
            "memory_changes": memory_changes,
            "memory_points": patch_data.get("memory_points", memory_changes),
            "brief_memory_points": brief_memory_points,
            "needs_persona_adjustment": needs_persona_adjustment,
            "persona_judge_reason": persona_judge_reason,
            "needs_new_skill": needs_new_skill,
            "skill_judge_reason": skill_judge_reason,
            "skill_purpose": skill_purpose,
            "skill_test_plan": skill_test_plan,
            "patch_id": patch["patch_id"],
            "patch_status": patch["status"],
            "curator_note": curator_note,
            "explanation": {
                "summary": "你点下第一步“开始记忆处理”后，后台会先把信号压成短记忆点，再判断这轮要不要修人设，最后生成可去成长页测试的 Skill 候选；Dream Patch 只负责确认和路由。",
                "source_lineage": [
                    {
                        "label": "同步对话",
                        "value": f"{observation_count} 条",
                        "detail": "来自用户允许同步上下文的真实互动。",
                    },
                    {
                        "label": "短记忆点",
                        "value": f"{len(memory_changes)} 条",
                        "detail": "只保留会在后续对话中反复用到的短句记忆，不复写原文。",
                    },
                    {
                        "label": "人设判断",
                        "value": "需要修正" if needs_persona_adjustment else "暂不修正",
                        "detail": persona_judge_reason or "这轮场景没有出现稳定的人设偏差。",
                    },
                    {
                        "label": "是否需要新增 Skill",
                        "value": "需要" if needs_new_skill else "不需要",
                        "detail": skill_judge_reason or (skill_purpose or skill_test_plan or "本次做梦没有生成 Skill。"),
                    },
                ],
            },
            "new_skill_count": len(patch.get("patch", {}).get("new_skill_candidates", [])) if isinstance(patch.get("patch"), dict) else 0,
            "needs_new_skill": needs_new_skill,
            "skill_judge_reason": skill_judge_reason,
            "persona_adjustment_count": len(patch.get("patch", {}).get("persona_adjustments", [])) if isinstance(patch.get("patch"), dict) else 0,
            "knowledge_gap_count": len(patch.get("patch", {}).get("knowledge_gaps", [])) if isinstance(patch.get("patch"), dict) else 0,
        }

    def _skill_candidates(self, signals: list[dict[str, Any]], curator_note: str = "") -> list[dict[str, Any]]:
        if not signals:
            return []
        relationships = []
        for signal in signals:
            evidence = signal.get("evidence", {}) if isinstance(signal.get("evidence"), dict) else {}
            relationship = str(evidence.get("relationship") or "").strip()
            if relationship and relationship != "普通聊天对象":
                relationships.append(relationship)
        unique_relationships = _unique_texts(relationships)
        candidates = [
            {
                "change_type": "add_skill_candidate",
                "skill_key": "persona_context_reply",
                "name": "关系场景口吻适配",
                "content": "根据聊天对象身份，调整贱笑的认怂、调侃、解释、反问节奏。",
                "reason": "同一类关系场景会反复出现，把关系触发封成 Skill 才能在对话里稳定复用。",
                "why_this_skill": "这是可重复、可测试、可在 Sandbox 中验证的行为模式，不是一次性知识。",
                "confidence": 0.68,
            }
        ]
        if unique_relationships:
            candidates.append(
                {
                    "change_type": "add_skill_candidate",
                    "skill_key": "relationship_trigger_memory",
                    "name": "关系触发记忆调用",
                    "content": f"优先识别这些关系触发：{'、'.join(unique_relationships[:6])}，再调用对应语气。",
                    "reason": "不同对话人会触发不同的人设反应，值得单独做成可复用的关系调用能力。",
                    "why_this_skill": "如果不拆开，后续对话会把所有关系都说成同一种口吻，失去可控性。",
                    "confidence": 0.64,
                }
            )
        return candidates

    def _persona_adjustments(self, signals: list[dict[str, Any]], curator_note: str = "") -> list[dict[str, Any]]:
        if not signals:
            return []
        if not curator_note.strip():
            return []
        return [
            {
                "change_type": "adjust_persona",
                "title": "吸收人工建议",
                "content": _truncate_text(curator_note, 220),
                "evidence_count": len(signals),
                "confidence": 0.74,
                "why_it_matters": "整理员明确指出了本轮最该修的地方，直接回写能减少人设偏航。",
            }
        ]

    def _knowledge_gaps(self, signals: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not signals:
            return []
        gaps = []
        for signal in signals:
            evidence = signal.get("evidence", {}) if isinstance(signal.get("evidence"), dict) else {}
            user_text = str(evidence.get("user") or "").strip()
            assistant_text = str(evidence.get("assistant") or "").strip()
            if any(keyword in user_text for keyword in ["为什么", "怎么", "能不能", "是什么"]) and len(assistant_text) < 20:
                gaps.append(
                    {
                        "title": _truncate_text(user_text, 42),
                        "content": "这类问题的背景知识不足，后续需要更多语料或人工补充。",
                        "source_id": signal.get("source_id", ""),
                        "why_it_matters": "如果不补充，这类问题后面还是只能靠猜，回复会不稳定。",
                        "next_action": "补充针对该问题的语料、事实说明或人工结论。",
                    }
                )
        return gaps[:6]

    def _strength_items(
        self,
        signals: list[dict[str, Any]],
        memory_changes: list[dict[str, Any]],
        persona_adjustments: list[dict[str, Any]],
    ) -> list[str]:
        strengths = []
        if signals:
            strengths.append(f"新增 {len(signals)} 条可追溯的真实对话信号。")
        if memory_changes:
            strengths.append(f"形成 {len(memory_changes)} 条可审核的记忆候选。")
        if persona_adjustments:
            strengths.append(f"提炼 {len(persona_adjustments)} 个人设修正点。")
        return strengths or ["无"]

    def _weakness_items(self, signals: list[dict[str, Any]], knowledge_gaps: list[dict[str, Any]]) -> list[str]:
        weaknesses = []
        if not signals:
            weaknesses.append("当天没有可用同步对话，本次不会让人设明显变强。")
        if knowledge_gaps:
            weaknesses.append(f"发现 {len(knowledge_gaps)} 个知识缺口，需要后续语料补齐。")
        if len(signals) < 3:
            weaknesses.append("语料偏少，结论置信度有限。")
        return weaknesses or ["无明显变差点"]

    def _likeness_items(self, signals: list[dict[str, Any]], memory_changes: list[dict[str, Any]]) -> list[str]:
        if not signals:
            return ["今天没有新的同步对话，所以它没有新增可学习的性格或口吻变化。"]
        items = [
            f"它从 {len(signals)} 次互动里保留了可复盘的真实聊天证据。",
            "这些证据以后可以帮助它区分不同身份带来的语气变化。",
        ]
        if memory_changes:
            items.append(f"有 {len(memory_changes)} 条内容已经整理成可放入记忆库的候选记忆。")
        return items

    def _stage_cards(self, observation_count: int, signal_count: int, memory_change_count: int, applied: bool) -> list[dict[str, Any]]:
        return [
            {
                "key": "orient",
                "label": "读一读",
                "summary": f"先看这一天开启同步记忆的聊天，共 {observation_count} 条。",
                "done": True,
            },
            {
                "key": "gather_signal",
                "label": "挑一挑",
                "summary": f"从里面挑出 {signal_count} 个值得留下的信号。",
                "done": True,
            },
            {
                "key": "consolidate",
                "label": "AI整理",
                "summary": f"点击开始后先把 {memory_change_count} 条候选记忆整理得更可读。",
                "done": True,
            },
            {
                "key": "prune_index",
                "label": "放进记忆库",
                "summary": "已写入长期记忆库。" if applied else "等待你确认后再写入记忆库。",
                "done": applied,
            },
        ]

    def _finish_run(
        self,
        run_id: str,
        patch_id: str,
        summary: dict[str, Any],
        signal_count: int,
        memory_change_count: int,
        trace_payload: dict[str, Any] | None = None,
    ) -> None:
        now = now_iso()
        with connect(self.database_url) as conn:
            conn.execute(
                """
                UPDATE dream_run
                SET status = 'ready',
                    stage = 'ready',
                    progress = 100,
                    signal_count = ?,
                    memory_change_count = ?,
                    patch_id = ?,
                    summary_json = ?,
                    updated_at = ?,
                    completed_at = ?
                WHERE run_id = ?
                """,
                (signal_count, memory_change_count, patch_id, dumps(summary), now, now, run_id),
            )
            conn.commit()
        if trace_payload:
            _append_dream_trace_log(trace_payload)

    def _skip_run_without_new_observations(self, run: dict[str, Any], sources: dict[str, Any]) -> None:
        now = now_iso()
        memory_count = len(sources.get("memories", []))
        summary = {
            "headline": "没有新增聊天记录，本次没有重新处理",
            "run_date": run["run_date"],
            "feed": {
                "title": "没有新增聊天记录",
                "description": "已处理过的聊天不会再次送进 AI，避免重复消耗模型资源。",
                "observation_count": 0,
                "memory_count": memory_count,
            },
            "remembered": {
                "title": "没有生成新记忆候选",
                "description": "等有新的同步聊天后再开始记忆处理。",
                "memory_change_count": 0,
            },
            "needs_persona_adjustment": False,
            "needs_new_skill": False,
            "skill_judge_reason": "没有新增聊天记录，不生成新的 Skill 候选。",
            "patch_status": "skipped",
            "explanation": {
                "summary": "本次没有发现未处理的新聊天记录，所以没有调用 AI，也没有生成 Dream Patch。",
                "source_lineage": [],
            },
        }
        with connect(self.database_url) as conn:
            conn.execute(
                """
                UPDATE dream_run
                SET status = 'skipped',
                    stage = 'no_new_observations',
                    progress = 100,
                    source_observation_count = 0,
                    source_memory_count = ?,
                    signal_count = 0,
                    memory_change_count = 0,
                    summary_json = ?,
                    updated_at = ?,
                    completed_at = ?
                WHERE run_id = ?
                """,
                (memory_count, dumps(summary), now, now, run["run_id"]),
            )
            conn.commit()
        _append_dream_trace_log(
            {
                "trace_type": "dream_run",
                "run_id": run["run_id"],
                "version_id": run["version_id"],
                "run_date": run["run_date"],
                "direction": run["direction"],
                "status": "skipped",
                "stage": "no_new_observations",
                "reason": "no_new_observations",
                "source_observation_count": 0,
                "source_memory_count": memory_count,
                "summary": summary,
            }
        )

    def _fail_run(self, run_id: str, message: str, run: dict[str, Any] | None = None) -> None:
        now = now_iso()
        with connect(self.database_url) as conn:
            conn.execute(
                """
                UPDATE dream_run
                SET status = 'failed', stage = 'failed', error_message = ?, updated_at = ?, completed_at = ?
                WHERE run_id = ?
                """,
                (message, now, now, run_id),
            )
            conn.commit()
        payload = {
            "trace_type": "dream_run",
            "run_id": run_id,
            "status": "failed",
            "stage": "failed",
            "error_message": message,
        }
        if run:
            payload.update(
                {
                    "version_id": run.get("version_id", ""),
                    "run_date": run.get("run_date", ""),
                    "direction": run.get("direction", ""),
                }
            )
        _append_dream_trace_log(payload)

    def _update_run(self, run_id: str, **values: Any) -> None:
        if not values:
            return
        values["updated_at"] = now_iso()
        assignments = ", ".join(f"{key} = ?" for key in values)
        params = list(values.values()) + [run_id]
        with connect(self.database_url) as conn:
            conn.execute(f"UPDATE dream_run SET {assignments} WHERE run_id = ?", params)
            conn.commit()

    def _get_run_by_key(self, run_key: str) -> dict[str, Any] | None:
        with connect(self.database_url) as conn:
            row = conn.execute("SELECT * FROM dream_run WHERE run_key = ?", (run_key,)).fetchone()
        run = row_to_dict(row)
        return self._decode_run(run) if run else None

    def _decode_run(self, run: dict[str, Any]) -> dict[str, Any]:
        run["summary"] = loads(run.get("summary_json"), {})
        return run

    def _decode_patch(self, patch: dict[str, Any]) -> dict[str, Any]:
        patch["patch"] = loads(patch.get("patch_json"), {})
        patch["source_observation_ids"] = loads(patch.get("source_observation_ids"), [])
        patch["source_memory_ids"] = loads(patch.get("source_memory_ids"), [])
        return patch

    def _normalize_run_date(self, raw: str) -> str:
        if raw:
            try:
                return datetime.fromisoformat(raw[:10]).date().isoformat()
            except ValueError as exc:
                raise ServiceError(400, "invalid_run_date", "日期格式应为 YYYY-MM-DD") from exc
        return datetime.now(DREAM_TIMEZONE).date().isoformat()

    def _day_window_utc(self, run_date: str) -> tuple[str, str]:
        day = datetime.fromisoformat(run_date).date()
        start_local = datetime(day.year, day.month, day.day, tzinfo=DREAM_TIMEZONE)
        today = datetime.now(DREAM_TIMEZONE).date()
        if day == today:
            end_local = datetime.now(DREAM_TIMEZONE) + timedelta(seconds=5)
        else:
            end_local = start_local + timedelta(days=1)
        return (
            start_local.astimezone(ZoneInfo("UTC")).isoformat(timespec="seconds"),
            end_local.astimezone(ZoneInfo("UTC")).isoformat(timespec="seconds"),
        )


class ConversationService:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def list_conversations(self, version_id: str | None = None) -> list[dict[str, Any]]:
        with connect(self.database_url) as conn:
            if version_id:
                rows = conn.execute(
                    "SELECT * FROM conversation_record WHERE version_id = ? ORDER BY created_at DESC",
                    (version_id,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM conversation_record ORDER BY created_at DESC").fetchall()
        return [self._decode_conversation(row) for row in rows_to_dicts(rows)]

    def trace(self, conversation_id: str) -> dict[str, Any]:
        with connect(self.database_url) as conn:
            conv = row_to_dict(
                conn.execute("SELECT * FROM conversation_record WHERE conversation_id = ?", (conversation_id,)).fetchone()
            )
            if not conv:
                raise ServiceError(404, "conversation_not_found", "Conversation not found")
            messages = rows_to_dicts(
                conn.execute(
                    "SELECT * FROM conversation_message WHERE conversation_id = ? ORDER BY created_at ASC",
                    (conversation_id,),
                ).fetchall()
            )
            traces = rows_to_dicts(
                conn.execute(
                    "SELECT * FROM model_trace WHERE conversation_id = ? ORDER BY created_at ASC",
                    (conversation_id,),
                ).fetchall()
            )
            retrievals = rows_to_dicts(
                conn.execute(
                    "SELECT * FROM retrieval_log WHERE conversation_id = ? ORDER BY created_at ASC",
                    (conversation_id,),
                ).fetchall()
            )
            observations = rows_to_dicts(
                conn.execute(
                    "SELECT * FROM observation_log WHERE conversation_id = ? ORDER BY created_at ASC",
                    (conversation_id,),
                ).fetchall()
            )
        for trace in traces:
            trace["request_json"] = loads(trace.get("request_json"), {})
            trace["response_json"] = loads(trace.get("response_json"), {})
            trace["token_usage"] = loads(trace.get("token_usage"), {})
            trace["is_stub"] = bool(trace.get("is_stub"))
        for ret in retrievals:
            ret["retrieved_memory_ids"] = loads(ret.get("retrieved_memory_ids"), [])
            ret["scores"] = loads(ret.get("scores"), {})
        for obs in observations:
            obs["used_skills"] = loads(obs.get("used_skills"), [])
            obs["retrieved_memory_ids"] = loads(obs.get("retrieved_memory_ids"), [])
            obs["processed_by_dream"] = bool(obs.get("processed_by_dream"))
        return {
            "conversation": self._decode_conversation(conv),
            "messages": messages,
            "model_traces": traces,
            "retrieval_logs": retrievals,
            "observation_logs": observations,
        }

    def delete_conversation(self, conversation_id: str) -> dict[str, Any]:
        with connect(self.database_url) as conn:
            conv = row_to_dict(
                conn.execute("SELECT * FROM conversation_record WHERE conversation_id = ?", (conversation_id,)).fetchone()
            )
            if not conv:
                raise ServiceError(404, "conversation_not_found", "对话不存在或已被删除")
            memory_deleted = conn.execute(
                "DELETE FROM memory_item WHERE source_conversation_id = ?",
                (conversation_id,),
            ).rowcount
            conn.execute("DELETE FROM observation_log WHERE conversation_id = ?", (conversation_id,))
            conn.execute("DELETE FROM conversation_record WHERE conversation_id = ?", (conversation_id,))
            conn.commit()
        return {
            "deleted": True,
            "conversation_id": conversation_id,
            "memory_items_deleted": memory_deleted,
        }

    def _decode_conversation(self, conversation: dict[str, Any] | None) -> dict[str, Any]:
        if not conversation:
            return {}
        conversation["context_sync_enabled"] = bool(conversation.get("context_sync_enabled", 1))
        conversation["memory_capture_status"] = conversation.get("memory_capture_status") or "captured"
        return conversation


class ObservationService:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def create_observation(self, payload: dict[str, Any]) -> dict[str, Any]:
        require_fields(payload, ["conversation_id", "event_type", "notes"])
        trace = ConversationService(self.database_url).trace(payload["conversation_id"])
        conv = trace["conversation"]
        last_message = next((m for m in reversed(trace["messages"]) if m["role"] == "assistant"), None)
        first_user = next((m for m in trace["messages"] if m["role"] == "user"), None)
        observation_id = new_id("obs")
        now = now_iso()
        with connect(self.database_url) as conn:
            conn.execute(
                """
                INSERT INTO observation_log (
                  observation_id, version_id, conversation_id, message_id, user_input, ai_response,
                  event_type, risk_level, used_skills, retrieved_memory_ids, trace_id, processed_by_dream, notes, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '[]', '[]', ?, 0, ?, ?)
                """,
                (
                    observation_id,
                    conv["version_id"],
                    payload["conversation_id"],
                    last_message["message_id"] if last_message else None,
                    first_user["content"] if first_user else "",
                    last_message["content"] if last_message else "",
                    payload["event_type"],
                    payload.get("risk_level", conv["risk_level"]),
                    conv["trace_id"],
                    payload["notes"],
                    now,
                ),
            )
            if payload["event_type"] in {"hallucination", "risk_case", "style_issue"}:
                conn.execute(
                    """
                    INSERT INTO hallucination_case (
                      hallucination_case_id, version_id, conversation_id, message_id, event_type, risk_level, notes, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        new_id("hall"),
                        conv["version_id"],
                        payload["conversation_id"],
                        last_message["message_id"] if last_message else None,
                        payload["event_type"],
                        payload.get("risk_level", conv["risk_level"]),
                        payload["notes"],
                        now,
                    ),
                )
            row = conn.execute("SELECT * FROM observation_log WHERE observation_id = ?", (observation_id,)).fetchone()
            conn.commit()
        return row_to_dict(row) or {}

