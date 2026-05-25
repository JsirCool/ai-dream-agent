from __future__ import annotations

import re
import sqlite3
import time
import json
import threading
from dataclasses import asdict
from typing import Any

from .database import connect, row_to_dict, rows_to_dicts
from .model_client import ModelClient, OpenAIChatConfig, OpenAICompatibleClient
from .safety import classify_safety, enforce_high_risk_boundary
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
DISTILLATION_ACTIVE_STATUSES = {"queued", "extracting", "synthesizing"}
_DISTILLATION_WORKERS: set[str] = set()
_DISTILLATION_WORKERS_LOCK = threading.Lock()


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
        persona = PersonaService(self.database_url).list_personas(version_id)
        prompts = PromptService(self.database_url).list_prompts(version_id)
        memory_indexes = MemoryService(self.database_url).list_indexes(version_id)
        memory_items = MemoryService(self.database_url).list_memory_items(version_id)
        skills = SkillService(self.database_url).list_skills(version_id)
        return {
            "version": self.get_version(version_id),
            "persona_profiles": persona,
            "prompts": prompts,
            "memory_indexes": memory_indexes,
            "memory_items": memory_items,
            "skill_registry": skills,
            "scope": "V1.0 baseline before Dream Worker",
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
                  source_type, trust_level, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
        items = self.list_memory_items(version_id)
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

    def _decode_skill(self, skill: dict[str, Any]) -> dict[str, Any]:
        skill["config"] = loads(skill.get("config_json"), {})
        return skill

    def _decode_call(self, call: dict[str, Any]) -> dict[str, Any]:
        call["metadata"] = loads(call.get("metadata_json"), {})
        return call


def _tokens(text: str) -> list[str]:
    parts = re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]{1,4}", text.lower())
    return [part for part in parts if len(part.strip()) >= 1]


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
                      context_sync_enabled, memory_capture_status, trace_id, created_at, updated_at
                    ) VALUES (?, ?, ?, 'created', ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        conversation_id,
                        payload["version_id"],
                        payload["channel"],
                        safety.risk_level,
                        int(context_sync_enabled),
                        "pending" if context_sync_enabled else "skipped",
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
        retrieved = MemoryService(self.database_url).retrieve(payload["version_id"], retrieval_query, top_k=6)
        speaker_context = {
            "identity": speaker_identity,
            "relationship": speaker_relationship,
            "instruction": _chat_identity_instruction(speaker_relationship),
        }
        prompt_parts = self._build_messages(version, user_input, retrieved, safety, history, speaker_context)
        prompt_checksum = checksum_json(prompt_parts)
        model_trace_id = new_id("mtrace")
        status = "success"
        error_message = ""
        raw_response: dict[str, Any] = {}
        try:
            model_client = self._model_client(require_active_provider=frontend_payload)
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
            response = "模型调用失败，已记录 Trace。请检查 LLM 配置或启用本地开发 stub。"

        ai_message_id = new_id("msg")
        retrieved_ids = [item["memory_id"] for item in retrieved]
        score_map = {item["memory_id"]: item.get("score", 0) for item in retrieved}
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
                    dumps({"messages": prompt_parts, "safety": asdict(safety), "speaker_context": speaker_context}),
                    dumps(raw_response),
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
                        dumps([]),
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
                      source_message_id, source_trace_id, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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

        if status != "success":
            raise ServiceError(502, "model_call_failed", error_message or "Model call failed")
        return {
            "conversation_id": conversation_id,
            "message_id": ai_message_id,
            "response": response,
            "reply": response,
            "used_skills": [],
            "retrieved_memory_ids": retrieved_ids,
            "risk_level": safety.risk_level,
            "trace_id": trace_id,
            "context_sync_enabled": context_sync_enabled,
            "memory_capture_status": capture_status,
            "captured_memory_id": captured_memory_id,
            "speaker_identity": speaker_identity,
            "speaker_relationship": speaker_relationship,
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

    def _build_messages(
        self,
        version: dict[str, Any],
        user_input: str,
        memories: list[dict[str, Any]],
        safety: Any,
        history: list[dict[str, Any]] | None = None,
        speaker_context: dict[str, str] | None = None,
    ) -> list[dict[str, str]]:
        prompts = PromptService(self.database_url).list_prompts(version["version_id"])
        persona = PersonaService(self.database_url).list_personas(version["version_id"])
        prompt_text = "\n\n".join(f"[{p['prompt_type']}]\n{p['content']}" for p in prompts)
        persona_text = self._build_chat_persona_context(version["version_id"], persona)
        memory_text = "\n".join(f"- {m['topic'] or m['category']}: {m['content']}" for m in memories)
        speaker = speaker_context or {"identity": "我自己", "relationship": "其他角色", "instruction": ""}
        speaker_text = (
            f"当前对话者身份：{speaker.get('identity', '我自己')}\n"
            f"关系类型：{speaker.get('relationship', '其他角色')}\n"
            f"回应策略：{speaker.get('instruction', '') or '按普通聊天对象处理，保持目标人设稳定。'}"
        )
        system = (
            "你是 AI Dream Agent V1.0 的受控基础人设智能体。"
            "必须遵守安全边界，不要编造用户未提供的事实，不要自动写记忆或启用 Skill。"
            f"\n版本：{version['version_no']} {version['version_name']}"
            f"\n安全决策：domain={safety.domain}; risk={safety.risk_level}; answer_mode={safety.answer_mode}; reason={safety.reason}"
            "\n高风险医疗、药品、法律、金融问题不得给确定性专业结论。"
            "\n如果已有人设，请以当前人设回应；当前对话者身份只影响互动方式，不要把对话者口吻学成目标人设。"
            "\n回复长度和节奏必须优先遵守训练语料：像即时聊天，不像客服解释或长文总结。"
        )
        reply_contract = _chat_reply_contract(user_input, speaker.get("relationship", "其他角色"))
        context = (
            f"Prompt 片段：\n{prompt_text or '无'}\n\n"
            f"短版人设卡片：\n{persona_text or '无'}\n\n"
            f"当前身份：\n{speaker_text}\n\n"
            f"聊天回复规则：\n{reply_contract}\n\n"
            f"命中记忆：\n{memory_text or '无'}"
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

    def confirm_distillation_run(self, run_id: str) -> dict[str, Any]:
        run = self._get_distillation_run_row(run_id)
        if not run:
            raise ServiceError(404, "persona_distillation_run_not_found", "人设沉淀任务不存在")
        decoded = self._decode_distillation_run(run)
        if decoded["status"] == "saved":
            decoded["source_chunks"] = self._list_distillation_chunks(run_id)
            return decoded
        if decoded["status"] != "review_ready":
            raise ServiceError(409, "persona_distillation_not_ready", "人设沉淀任务尚未生成可保存的预览。")
        persona_result = decoded.get("persona_result")
        persona_insights = decoded.get("persona_insights")
        if not isinstance(persona_result, dict) or not isinstance(persona_insights, dict):
            raise ServiceError(409, "persona_distillation_result_missing", "人设沉淀结果缺失，请重新生成。")
        saved = self.save(
            {
                "blogger_name": run["blogger_name"],
                "profile": run["profile"],
                "dialogue_samples": run["dialogue_samples"],
                "persona_result": persona_result,
                "persona_insights": persona_insights,
            }
        )
        now = now_iso()
        with connect(self.database_url) as conn:
            conn.execute(
                """
                UPDATE persona_distillation_run
                SET status = 'saved', stage = 'saved', progress = 100, skill_call_id = ?,
                    stage_json = ?, updated_at = ?, completed_at = ?
                WHERE run_id = ?
                """,
                (
                    saved.get("skill_call_id", ""),
                    dumps({"message": "用户已确认保存，人设、语料和记忆索引已写入后端。"}),
                    now,
                    now,
                    run_id,
                ),
            )
            conn.commit()
        confirmed = self.get_distillation_run(run_id, include_chunks=True)
        confirmed["save_result"] = saved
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
            raise ServiceError(404, "persona_distillation_run_not_found", "人设沉淀任务不存在")
        if run["status"] in {"review_ready", "saved"}:
            return self.get_distillation_run(run_id, include_chunks=True)
        version_id = run["version_id"]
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
            stage_json={"message": "正在切分语料并提取表达特征。"},
        )
        try:
            chunks = self._list_distillation_chunks(run_id)
            extracted = []
            total = max(len(chunks), 1)
            for index, chunk in enumerate(chunks, start=1):
                extraction = _extract_chunk_signals(chunk["content"], chunk["source_type"], run["blogger_name"])
                extracted.append({**chunk, "extraction": extraction})
                self._update_chunk(chunk["chunk_id"], "extracted", extraction)
                self._update_run(
                    run_id,
                    status="extracting",
                    stage="extracting",
                    progress=min(60, 10 + int(index / total * 50)),
                    stage_json={"message": f"已提取 {index}/{total} 个语料片段。"},
                )

            self._update_run(
                run_id,
                status="synthesizing",
                stage="synthesizing",
                progress=70,
                stage_json={"message": "正在调用当前启用模型综合人设预览。"},
            )
            generated, model_result = self._generate_from_distillation_run(run, extracted)
            call = skill_service.record_call(
                {
                    "version_id": version_id,
                    "skill_key": PERSONA_STYLE_SKILL_KEY,
                    "caller": "persona.distillation.run",
                    "input_summary": (
                        f"run={run_id}; blogger={run['blogger_name']}; chunks={len(chunks)}; "
                        f"source_chars={run['source_chars']}"
                    ),
                    "output_summary": (
                        f"style={len(generated['persona_result'].get('style', []))}; "
                        f"mental_models={len(generated['persona_result'].get('mentalModels', []))}; "
                        f"heuristics={len(generated['persona_result'].get('decisionHeuristics', []))}; "
                        f"memory_candidates={len(generated['persona_result'].get('memoryCandidates', []))}; "
                        f"memory_index={len(generated['persona_insights'].get('memoryIndex', []))}"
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
                        dumps({"message": "人设预览已生成，等待用户确认保存。"}),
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
                    "caller": "persona.distillation.run",
                    "input_summary": f"run={run_id}; blogger={run['blogger_name']}",
                    "output_summary": exc.message,
                    "status": "failed",
                    "trace_id": trace_id,
                    "latency_ms": elapsed_ms(start),
                    "metadata": {"run_id": run_id, "error": exc.code},
                }
            )
            self._update_run(
                run_id,
                status="failed",
                stage="failed",
                progress=100,
                error_message=exc.message,
                completed_at=now_iso(),
                stage_json={"message": exc.message},
            )
            raise
        except Exception as exc:
            skill_service.record_call(
                {
                    "version_id": version_id,
                    "skill_key": PERSONA_STYLE_SKILL_KEY,
                    "caller": "persona.distillation.run",
                    "input_summary": f"run={run_id}; blogger={run['blogger_name']}",
                    "output_summary": str(exc),
                    "status": "failed",
                    "trace_id": trace_id,
                    "latency_ms": elapsed_ms(start),
                    "metadata": {"run_id": run_id, "error": str(exc)},
                }
            )
            self._update_run(
                run_id,
                status="failed",
                stage="failed",
                progress=100,
                error_message=f"人设沉淀失败：{exc}",
                completed_at=now_iso(),
                stage_json={"message": f"人设沉淀失败：{exc}"},
            )
            raise ServiceError(502, "persona_distillation_failed", f"人设沉淀失败：{exc}") from exc

    def _generate_from_distillation_run(
        self,
        run: dict[str, Any],
        chunks: list[dict[str, Any]],
    ) -> tuple[dict[str, Any], Any]:
        stage_detail = loads(run.get("stage_json"), {})
        if isinstance(stage_detail, dict) and stage_detail.get("mode") == "global_consolidation":
            return self._generate_from_consolidation_run(run, chunks)

        client = self._active_distillation_client()
        blogger_name = str(run["blogger_name"]).strip()
        extracted_briefs = []
        for chunk in chunks[:18]:
            extracted_briefs.append(_compact_distillation_chunk_for_prompt(chunk))
        messages = [
            {
                "role": "system",
                "content": (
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
                    f"博主名称：{blogger_name}\n\n"
                    f"博主个人信息：\n{run['profile'][:1800]}\n\n"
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
                    "请返回如下 JSON，字段必须完整："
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
                    '"values":[],"commonTopics":[],"interactionStyle":""},"distillationMethod":{"sourceMode":"用户粘贴资料",'
                    '"evidenceQuality":"","phases":[],"tripleVerification":"","roleSeparation":""},'
                    '"qualityChecklist":{"mentalModelsCount":"","evidenceCoverage":"","uncertaintyNotes":[],"sourceWarnings":[]}}}'
                ),
            },
        ]
        result = client.complete(messages, classify_safety("人设沉淀"))
        parsed = _extract_json(result.content)
        return self._normalize_generated_persona(parsed, blogger_name), result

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
        messages = [
            {
                "role": "system",
                "content": (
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
            chunk.pop("extraction_json", None)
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
        persona_result = payload["persona_result"]
        persona_insights = payload["persona_insights"]
        if not isinstance(persona_result, dict) or not isinstance(persona_insights, dict):
            raise ServiceError(400, "invalid_persona_payload", "人设结果格式不正确")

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
            return insights
        generated = next((p for p in reversed(personas) if p.get("profile_type") == "generated_insights"), None)
        result_profile = next((p for p in reversed(personas) if p.get("profile_type") == "generated_result"), None)
        if generated:
            insights = loads(generated.get("content"), {})
            if isinstance(insights, dict):
                if result_profile:
                    insights["persona_result"] = loads(result_profile.get("content"), {})
                insights["latestRun"] = latest_run
                insights["sourceChunks"] = latest_run.get("source_chunks", []) if latest_run else []
                return insights
        memories = MemoryService(self.database_url)
        indexes = memories.list_indexes(version_id)
        items = memories.list_memory_items(version_id)
        basic = next((p for p in reversed(personas) if p.get("profile_type") == "basic"), {})
        style = next((p for p in reversed(personas) if p.get("profile_type") == "language_style"), {})
        return {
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
        }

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
        persona_result = parsed.get("persona_result") if isinstance(parsed.get("persona_result"), dict) else {}
        persona_insights = parsed.get("persona_insights") if isinstance(parsed.get("persona_insights"), dict) else {}
        persona_result = {
            "identity": _stringify_text_value(persona_result.get("identity")) or f"{blogger_name} 的博主人设",
            "character": _as_string_list(persona_result.get("character")),
            "style": _as_string_list(persona_result.get("style")),
            "preferences": _as_string_list(persona_result.get("preferences")),
            "mentalModels": [
                {
                    "name": str(item.get("name", "")),
                    "summary": str(item.get("summary", "")),
                    "evidence": _as_string_list(item.get("evidence")),
                    "usage": str(item.get("usage", "")),
                    "limitation": str(item.get("limitation", "")),
                    "confidence": _normalize_confidence(item.get("confidence")),
                }
                for item in _as_dict_list(persona_result.get("mentalModels"))
            ],
            "decisionHeuristics": [
                {
                    "rule": str(item.get("rule", "")),
                    "scenario": str(item.get("scenario", "")),
                    "evidence": _as_string_list(item.get("evidence")),
                    "confidence": _normalize_confidence(item.get("confidence")),
                }
                for item in _as_dict_list(persona_result.get("decisionHeuristics"))
            ],
            "interactionPatterns": [
                {
                    "relationshipType": str(item.get("relationshipType", "")),
                    "triggerType": str(item.get("triggerType", "")),
                    "responseMode": str(item.get("responseMode", "")),
                    "evidence": _as_string_list(item.get("evidence")),
                    "confidence": _normalize_confidence(item.get("confidence")),
                }
                for item in _as_dict_list(persona_result.get("interactionPatterns"))
            ],
            "antiPatterns": _as_string_list(persona_result.get("antiPatterns")),
            "tensions": [
                {
                    "tension": str(item.get("tension", "")),
                    "evidence": _as_string_list(item.get("evidence")),
                    "handling": str(item.get("handling", "")),
                }
                for item in _as_dict_list(persona_result.get("tensions"))
            ],
            "boundaries": _as_string_list(persona_result.get("boundaries")),
            "memoryCandidates": _as_string_list(persona_result.get("memoryCandidates")),
        }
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
        }
        return {"persona_result": persona_result, "persona_insights": persona_insights}


def _compact_distillation_chunk_for_prompt(chunk: dict[str, Any], preview_limit: int = 220) -> dict[str, Any]:
    extraction = chunk.get("extraction") or loads(chunk.get("extraction_json"), {})
    if not isinstance(extraction, dict):
        extraction = {}
    return {
        "source_type": chunk.get("source_type", ""),
        "chunk_no": chunk.get("chunk_no", 0),
        "content_preview": _truncate_text(chunk.get("content", ""), preview_limit),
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
