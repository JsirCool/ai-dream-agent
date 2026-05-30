from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .config import project_root
from .database import connect, row_to_dict, rows_to_dicts
from .life_services import LifeTreeService
from .safety import SafetyDecision
from .services import ModelProviderService, ServiceError, VersionService, _tokens
from .skill_content import SkillContentService
from .utils import checksum_json, checksum_text, dumps, loads, new_id, now_iso, split_text_blocks
from .vector_store import VectorStore, build_vector_store


class KnowledgeDefinitionTemplateService:
    def __init__(self, template_dir: Path | None = None) -> None:
        self.template_dir = template_dir or project_root() / "data" / "knowledge_templates"

    def list_templates(self) -> list[dict[str, Any]]:
        if not self.template_dir.exists():
            return []
        return [loads(path.read_text(encoding="utf-8"), {}) for path in sorted(self.template_dir.glob("*.json"))]

    def get_template(self, template_id: str) -> dict[str, Any]:
        for template in self.list_templates():
            if template.get("template_id") == template_id:
                return template
        raise ServiceError(404, "knowledge_template_not_found", "知识包规则模板不存在")


class KnowledgePackService:
    def __init__(
        self,
        database_url: str,
        allow_internal_status: bool = False,
        vector_store: VectorStore | None = None,
        qdrant_url: str | None = None,
        qdrant_collection: str | None = None,
    ) -> None:
        self.database_url = database_url
        self.allow_internal_status = allow_internal_status
        self.qdrant_url = os.getenv("QDRANT_URL", "").strip() if qdrant_url is None else qdrant_url.strip()
        self.qdrant_collection = (
            os.getenv("QDRANT_COLLECTION", "ai_dream_knowledge").strip()
            if qdrant_collection is None
            else qdrant_collection.strip()
        ) or "ai_dream_knowledge"
        self.vector_store = vector_store or build_vector_store(self.qdrant_url)

    def create_pack(self, payload: dict[str, Any]) -> dict[str, Any]:
        version_id = str(payload.get("version_id", "")).strip()
        pack_key = str(payload.get("pack_key", "")).strip()
        pack_type = str(payload.get("pack_type", "")).strip()
        display_name = str(payload.get("display_name", "")).strip()
        if not version_id or not pack_key or not pack_type or not display_name:
            raise ServiceError(400, "invalid_knowledge_pack", "知识包缺少必要字段")
        VersionService(self.database_url).get_version(version_id)
        pack_id = new_id("kpack")
        now = now_iso()
        allowed_statuses = {"draft", "review", "published", "archived"}
        status = "draft"
        if self.allow_internal_status:
            requested_status = str(payload.get("status") or "draft").strip()
            status = requested_status if requested_status in allowed_statuses else "draft"
        risk_level = str(payload.get("risk_level", "low")).strip() or "low"
        if status == "published" and risk_level in {"high", "medical", "legal", "finance", "psychology"}:
            status = "draft"
        with connect(self.database_url) as conn:
            conn.execute(
                """
                INSERT INTO knowledge_pack (
                  pack_id, version_id, pack_key, pack_type, display_name,
                  stage_key, domain_key, risk_level, template_id, unlock_policy_json,
                  boundary_policy_json, manifest_json, prerequisite_pack_ids, status,
                  created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pack_id,
                    version_id,
                    pack_key,
                    pack_type,
                    display_name,
                    str(payload.get("stage_key", "")),
                    str(payload.get("domain_key", "")),
                    risk_level,
                    str(payload.get("template_id", "")),
                    dumps(payload.get("unlock_policy") if isinstance(payload.get("unlock_policy"), dict) else {}),
                    dumps(payload.get("boundary_policy") if isinstance(payload.get("boundary_policy"), dict) else {}),
                    dumps(payload.get("manifest") if isinstance(payload.get("manifest"), dict) else {}),
                    dumps(payload.get("prerequisite_pack_ids") if isinstance(payload.get("prerequisite_pack_ids"), list) else []),
                    status,
                    now,
                    now,
                ),
            )
            conn.commit()
        return self.get_pack(pack_id)

    def publish_pack(self, pack_id: str) -> dict[str, Any]:
        now = now_iso()
        with connect(self.database_url) as conn:
            pack = row_to_dict(conn.execute("SELECT * FROM knowledge_pack WHERE pack_id = ?", (pack_id,)).fetchone())
            if not pack:
                raise ServiceError(404, "knowledge_pack_not_found", "知识包不存在")
            boundary = loads(pack.get("boundary_policy_json") or "{}", {})
            if pack.get("risk_level") in {"high", "medical", "legal", "finance", "psychology"}:
                if not boundary.get("allowed_scope") or not boundary.get("disallowed_scope"):
                    raise ServiceError(
                        400,
                        "knowledge_boundary_required",
                        "高风险知识包发布前必须定义允许和禁止边界",
                    )
            conn.execute("UPDATE knowledge_pack SET status = 'published', updated_at = ? WHERE pack_id = ?", (now, pack_id))
            conn.commit()
        return self.get_pack(pack_id)

    def list_packs(self, version_id: str) -> list[dict[str, Any]]:
        with connect(self.database_url) as conn:
            rows = conn.execute(
                "SELECT * FROM knowledge_pack WHERE version_id = ? ORDER BY created_at ASC",
                (version_id,),
            ).fetchall()
        return [self._decode_pack(row) for row in rows_to_dicts(rows)]

    def get_pack(self, pack_id: str) -> dict[str, Any]:
        with connect(self.database_url) as conn:
            row = conn.execute("SELECT * FROM knowledge_pack WHERE pack_id = ?", (pack_id,)).fetchone()
        pack = row_to_dict(row)
        if not pack:
            raise ServiceError(404, "knowledge_pack_not_found", "知识包不存在")
        return self._decode_pack(pack)

    def import_source(self, pack_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        source = KnowledgeSourceService(
            self.database_url,
            vector_store=self.vector_store,
            qdrant_collection=self.qdrant_collection,
        ).create_source(pack_id, payload)
        return source

    def bind_pack(self, payload: dict[str, Any]) -> dict[str, Any]:
        tree_id = str(payload.get("tree_id", "")).strip()
        pack_id = str(payload.get("pack_id", "")).strip()
        if not tree_id or not pack_id:
            raise ServiceError(400, "invalid_knowledge_binding", "知识包绑定缺少 tree_id 或 pack_id")
        binding_id = new_id("kbind")
        now = now_iso()
        with connect(self.database_url) as conn:
            conn.execute(
                """
                INSERT INTO knowledge_pack_binding (
                  binding_id, tree_id, branch_id, node_id, pack_id, effect_type,
                  weight, state_rule_json, unlocked_by_event_id, unlock_reason,
                  mastery_tier, mastery_reason, binding_source, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(tree_id, branch_id, node_id, pack_id) DO UPDATE SET
                  effect_type = excluded.effect_type,
                  weight = excluded.weight,
                  state_rule_json = excluded.state_rule_json,
                  unlocked_by_event_id = excluded.unlocked_by_event_id,
                  unlock_reason = excluded.unlock_reason,
                  mastery_tier = excluded.mastery_tier,
                  mastery_reason = excluded.mastery_reason,
                  binding_source = excluded.binding_source
                """,
                (
                    binding_id,
                    tree_id,
                    str(payload.get("branch_id", "")),
                    str(payload.get("node_id", "")),
                    pack_id,
                    str(payload.get("effect_type", "inherit")),
                    float(payload.get("weight", 1.0)),
                    dumps(payload.get("state_rule") if isinstance(payload.get("state_rule"), dict) else {}),
                    str(payload.get("unlocked_by_event_id", "")),
                    str(payload.get("unlock_reason", "")),
                    int(payload.get("mastery_tier", 25) or 25),
                    str(payload.get("mastery_reason", "")),
                    str(payload.get("binding_source", "manual")),
                    now,
                ),
            )
            conn.commit()
        return self.get_binding(tree_id, str(payload.get("branch_id", "")), str(payload.get("node_id", "")), pack_id)

    def get_binding(self, tree_id: str, branch_id: str, node_id: str, pack_id: str) -> dict[str, Any]:
        with connect(self.database_url) as conn:
            row = conn.execute(
                """
                SELECT * FROM knowledge_pack_binding
                WHERE tree_id = ? AND branch_id = ? AND node_id = ? AND pack_id = ?
                """,
                (tree_id, branch_id, node_id, pack_id),
            ).fetchone()
        binding = row_to_dict(row)
        if not binding:
            raise ServiceError(404, "knowledge_binding_not_found", "知识包绑定不存在")
        return binding

    def _decode_pack(self, pack: dict[str, Any]) -> dict[str, Any]:
        pack["unlock_policy"] = loads(pack.pop("unlock_policy_json"), {})
        pack["boundary_policy"] = loads(pack.pop("boundary_policy_json"), {})
        pack["manifest"] = loads(pack.pop("manifest_json", "{}"), {})
        pack["prerequisite_pack_ids"] = loads(pack.pop("prerequisite_pack_ids"), [])
        return pack


class KnowledgeSourceService:
    def __init__(
        self,
        database_url: str,
        vector_store: VectorStore | None = None,
        qdrant_url: str | None = None,
        qdrant_collection: str | None = None,
    ) -> None:
        self.database_url = database_url
        qdrant_url_value = os.getenv("QDRANT_URL", "").strip() if qdrant_url is None else qdrant_url.strip()
        self.qdrant_collection = (
            os.getenv("QDRANT_COLLECTION", "ai_dream_knowledge").strip()
            if qdrant_collection is None
            else qdrant_collection.strip()
        ) or "ai_dream_knowledge"
        self.vector_store = vector_store or build_vector_store(qdrant_url_value)

    def create_source(self, pack_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        pack = KnowledgePackService(self.database_url).get_pack(pack_id)
        title = str(payload.get("title", "")).strip()
        content = str(payload.get("content", "")).strip()
        if not title or not content:
            raise ServiceError(400, "invalid_knowledge_source", "知识源标题和内容不能为空")
        source_id = new_id("ksrc")
        now = now_iso()
        metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
        source_type = str(payload.get("source_type", "manual")).strip() or "manual"
        try:
            available_from_age = int(payload.get("available_from_age", 0) or 0)
        except (TypeError, ValueError):
            available_from_age = 0
        available_from_age = max(0, available_from_age)
        available_from_node_id = str(payload.get("available_from_node_id", "")).strip()
        chunks = self._chunk_payloads(payload, content, available_from_age, available_from_node_id)
        vector_points: list[dict[str, Any]] = []
        with connect(self.database_url) as conn:
            conn.execute(
                """
                INSERT INTO knowledge_source (
                  source_id, pack_id, version_id, source_type, title, content,
                  checksum, metadata_json, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)
                """,
                (
                    source_id,
                    pack_id,
                    pack["version_id"],
                    source_type,
                    title,
                    content,
                    checksum_text(content),
                    dumps(metadata),
                    now,
                    now,
                ),
            )
            for chunk_no, chunk in enumerate(chunks):
                chunk_id = new_id("kchunk")
                embedding = chunk.get("embedding")
                embedding_ref = f"qdrant:{self.qdrant_collection}:{chunk_id}" if isinstance(embedding, list) and embedding else ""
                conn.execute(
                    """
                INSERT INTO knowledge_chunk (
                  chunk_id, source_id, pack_id, version_id, chunk_no,
                  content, token_estimate, embedding_ref, citation_key,
                      available_from_age, available_from_node_id,
                      required_mastery_tier, topic_tags_json, source_trust_level,
                      status,
                      created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)
                    """,
                    (
                        chunk_id,
                        source_id,
                        pack_id,
                        pack["version_id"],
                        chunk_no,
                        chunk["content"],
                        chunk["token_estimate"],
                        embedding_ref,
                        chunk["citation_key"],
                        int(chunk["available_from_age"]),
                        str(chunk.get("available_from_node_id", "")),
                        int(chunk.get("required_mastery_tier", 25) or 25),
                        dumps(chunk.get("topic_tags") if isinstance(chunk.get("topic_tags"), list) else []),
                        str(chunk.get("source_trust_level", "medium") or "medium"),
                        now,
                        now,
                    ),
                )
                if isinstance(embedding, list) and embedding:
                    topic_tags = chunk.get("topic_tags") if isinstance(chunk.get("topic_tags"), list) else []
                    vector_points.append(
                        {
                            "id": chunk_id,
                            "vector": [float(value) for value in embedding],
                            "payload": {
                                "version_id": pack["version_id"],
                                "pack_id": pack["pack_id"],
                                "source_id": source_id,
                                "chunk_id": chunk_id,
                                "domain_key": pack.get("domain_key", ""),
                                "risk_level": pack.get("risk_level", "low"),
                                "available_from_age": int(chunk["available_from_age"]),
                                "available_from_node_id": str(chunk.get("available_from_node_id", "")),
                                "required_mastery_tier": int(chunk.get("required_mastery_tier", 25) or 25),
                                "topic_tags": topic_tags,
                                "source_trust_level": str(chunk.get("source_trust_level", "medium") or "medium"),
                                "boundary_rule_hash": checksum_json(pack.get("boundary_policy") or {}),
                                "status": "active",
                            },
                        }
                    )
            conn.commit()
        if vector_points:
            self.vector_store.upsert(self.qdrant_collection, vector_points)
        return self.get_source(source_id)

    def get_source(self, source_id: str) -> dict[str, Any]:
        with connect(self.database_url) as conn:
            row = conn.execute("SELECT * FROM knowledge_source WHERE source_id = ?", (source_id,)).fetchone()
        source = row_to_dict(row)
        if not source:
            raise ServiceError(404, "knowledge_source_not_found", "知识源不存在")
        source["metadata"] = loads(source.pop("metadata_json"), {})
        source["chunks"] = KnowledgeChunkService(self.database_url).list_chunks(source_id)
        return source

    def list_sources(self, pack_id: str) -> list[dict[str, Any]]:
        with connect(self.database_url) as conn:
            rows = conn.execute(
                "SELECT * FROM knowledge_source WHERE pack_id = ? ORDER BY created_at ASC",
                (pack_id,),
            ).fetchall()
        return [self._decode_source(row) for row in rows_to_dicts(rows)]

    def _decode_source(self, source: dict[str, Any]) -> dict[str, Any]:
        source["metadata"] = loads(source.pop("metadata_json"), {})
        return source

    def _chunk_payloads(
        self,
        payload: dict[str, Any],
        content: str,
        available_from_age: int = 0,
        available_from_node_id: str = "",
    ) -> list[dict[str, Any]]:
        raw_chunks = payload.get("chunks")
        if isinstance(raw_chunks, list) and raw_chunks:
            chunks: list[dict[str, Any]] = []
            for index, raw_chunk in enumerate(raw_chunks):
                if not isinstance(raw_chunk, dict):
                    continue
                chunk_content = str(raw_chunk.get("content", "")).strip()
                if not chunk_content:
                    continue
                chunks.append(
                    {
                        "content": chunk_content,
                        "token_estimate": max(1, len(_tokens(chunk_content))),
                        "citation_key": str(raw_chunk.get("citation_key", f"chunk-{index + 1}")),
                        "available_from_age": int(raw_chunk.get("available_from_age", available_from_age) or 0),
                        "available_from_node_id": str(
                            raw_chunk.get("available_from_node_id", available_from_node_id) or ""
                        ),
                        "required_mastery_tier": int(raw_chunk.get("required_mastery_tier", 25) or 25),
                        "topic_tags": raw_chunk.get("topic_tags") if isinstance(raw_chunk.get("topic_tags"), list) else [],
                        "source_trust_level": str(raw_chunk.get("source_trust_level", "medium") or "medium"),
                        "embedding": raw_chunk.get("embedding") if isinstance(raw_chunk.get("embedding"), list) else None,
                    }
                )
            if chunks:
                return chunks
        chunks = self._chunk_content(content, available_from_age, available_from_node_id)
        if isinstance(payload.get("embedding"), list) and chunks:
            chunks[0]["embedding"] = payload["embedding"]
        return chunks

    def _chunk_content(
        self,
        content: str,
        available_from_age: int = 0,
        available_from_node_id: str = "",
    ) -> list[dict[str, Any]]:
        blocks = split_text_blocks(content)
        if not blocks:
            blocks = [content.strip()] if content.strip() else []
        chunks: list[dict[str, Any]] = []
        for index, block in enumerate(blocks):
            if not block:
                continue
            chunks.append(
                {
                    "content": block,
                    "token_estimate": max(1, len(_tokens(block))),
                    "citation_key": f"chunk-{index + 1}",
                    "available_from_age": available_from_age,
                    "available_from_node_id": available_from_node_id,
                    "required_mastery_tier": 25,
                    "topic_tags": [],
                    "source_trust_level": "medium",
                }
            )
        return chunks or [
            {
                "content": content,
                "token_estimate": max(1, len(_tokens(content))),
                "citation_key": "chunk-1",
                "available_from_age": available_from_age,
                "available_from_node_id": available_from_node_id,
                "required_mastery_tier": 25,
                "topic_tags": [],
                "source_trust_level": "medium",
            }
        ]


class KnowledgeChunkService:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def list_chunks(self, source_id: str) -> list[dict[str, Any]]:
        with connect(self.database_url) as conn:
            rows = conn.execute(
                "SELECT * FROM knowledge_chunk WHERE source_id = ? ORDER BY chunk_no ASC",
                (source_id,),
            ).fetchall()
        return [self._decode_chunk(row) for row in rows_to_dicts(rows)]

    def _decode_chunk(self, chunk: dict[str, Any]) -> dict[str, Any]:
        chunk["topic_tags"] = loads(chunk.pop("topic_tags_json", "[]"), [])
        return chunk


class KnowledgeScopeService:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def visible_bindings(self, tree_id: str, branch_id: str, node_id: str) -> list[dict[str, Any]]:
        with connect(self.database_url) as conn:
            rows = conn.execute(
                """
                SELECT *
                FROM knowledge_pack_binding
                WHERE tree_id = ?
                  AND (
                    (branch_id = '' AND node_id = '')
                    OR (branch_id = ? AND node_id = '')
                    OR (branch_id = ? AND node_id = ?)
                  )
                ORDER BY created_at ASC
                """,
                (tree_id, branch_id, branch_id, node_id),
            ).fetchall()
        return rows_to_dicts(rows)

    def visible_pack_ids(self, tree_id: str, branch_id: str, node_id: str) -> list[str]:
        return [str(row["pack_id"]) for row in self.visible_bindings(tree_id, branch_id, node_id)]

    def node_lineage_ids(self, tree_id: str, branch_id: str, node_id: str) -> list[str]:
        with connect(self.database_url) as conn:
            node = row_to_dict(conn.execute("SELECT * FROM life_node WHERE node_id = ?", (node_id,)).fetchone())
            if not node or node.get("tree_id") != tree_id or node.get("branch_id") != branch_id:
                return []
            lineage: list[str] = []
            current_branch_id = branch_id
            max_order = int(node.get("node_order", 0))
            while current_branch_id:
                rows = rows_to_dicts(
                    conn.execute(
                        """
                        SELECT node_id FROM life_node
                        WHERE branch_id = ? AND node_order <= ?
                        ORDER BY node_order ASC
                        """,
                        (current_branch_id, max_order),
                    ).fetchall()
                )
                lineage = [row["node_id"] for row in rows] + lineage
                branch = row_to_dict(
                    conn.execute("SELECT * FROM life_branch WHERE branch_id = ?", (current_branch_id,)).fetchone()
                )
                if not branch or not branch.get("parent_branch_id"):
                    break
                fork = row_to_dict(
                    conn.execute("SELECT * FROM life_node WHERE node_id = ?", (branch["fork_node_id"],)).fetchone()
                )
                current_branch_id = str(branch["parent_branch_id"])
                max_order = int(fork.get("node_order", -1)) if fork else -1
        return list(dict.fromkeys(lineage))


class KnowledgeUnlockService:
    ACCEPTED_TIERS = (25, 50, 75, 100)

    def __init__(self, database_url: str, allow_test_fallback: bool = False) -> None:
        self.database_url = database_url
        self.allow_test_fallback = allow_test_fallback

    def refresh_node_unlocks(self, node_id: str) -> dict[str, Any]:
        node = LifeTreeService(self.database_url).get_node(node_id)
        events = self._visible_events(node)
        event_types = {event.get("event_type", "") for event in events}
        bindings: list[dict[str, Any]] = []
        with connect(self.database_url) as conn:
            packs = rows_to_dicts(
                conn.execute(
                    """
                    SELECT * FROM knowledge_pack
                    WHERE version_id = ? AND status = 'published'
                    ORDER BY created_at ASC
                    """,
                    (self._version_id_for_tree(conn, node["tree_id"]),),
                ).fetchall()
            )
        for raw_pack in packs:
            pack = KnowledgePackService(self.database_url)._decode_pack(raw_pack)
            required_types = pack.get("unlock_policy", {}).get("requires_any_event_type", [])
            if required_types and not event_types.intersection({str(item) for item in required_types}):
                continue
            mastery = self._judge_mastery(node, events, pack)
            matching_event = next(
                (event for event in events if not required_types or event.get("event_type") in required_types),
                events[0] if events else {},
            )
            binding = KnowledgePackService(self.database_url).bind_pack(
                {
                    "tree_id": node["tree_id"],
                    "branch_id": node["branch_id"],
                    "node_id": node["node_id"],
                    "pack_id": pack["pack_id"],
                    "effect_type": "unlock",
                    "unlocked_by_event_id": matching_event.get("event_id", ""),
                    "unlock_reason": "life_event_match",
                    "mastery_tier": mastery["mastery_tier"],
                    "mastery_reason": mastery["mastery_reason"],
                    "binding_source": "auto_unlock",
                }
            )
            bindings.append(binding)
        return {"node_id": node_id, "bindings": bindings}

    def _version_id_for_tree(self, conn: Any, tree_id: str) -> str:
        tree = row_to_dict(conn.execute("SELECT version_id FROM life_tree WHERE tree_id = ?", (tree_id,)).fetchone())
        if not tree:
            raise ServiceError(404, "life_tree_not_found", "人生树不存在")
        return str(tree["version_id"])

    def _visible_events(self, node: dict[str, Any]) -> list[dict[str, Any]]:
        lineage_ids = KnowledgeScopeService(self.database_url).node_lineage_ids(
            node["tree_id"], node["branch_id"], node["node_id"]
        )
        if not lineage_ids:
            return []
        placeholders = ",".join("?" for _ in lineage_ids)
        with connect(self.database_url) as conn:
            rows = rows_to_dicts(
                conn.execute(
                    f"""
                    SELECT * FROM life_event
                    WHERE node_id IN ({placeholders})
                    ORDER BY age_years ASC, event_order ASC, created_at ASC
                    """,
                    lineage_ids,
                ).fetchall()
            )
        return rows

    def _judge_mastery(self, node: dict[str, Any], events: list[dict[str, Any]], pack: dict[str, Any]) -> dict[str, Any]:
        client = ModelProviderService(self.database_url).active_client()
        if not client:
            if not self.allow_test_fallback:
                raise ServiceError(400, "active_provider_required", "请先配置并启用云端模型")
            return self._deterministic_mastery(events)
        skill_contexts = [
            skill.to_prompt_dict()
            for skill in SkillContentService().load_many(
                ["knowledge_pack_unlock", "knowledge_mastery_evaluation"]
            )
        ]
        skill_context_by_key = {skill["skill_key"]: skill for skill in skill_contexts}
        prompt = {
            "skill_contexts": skill_contexts,
            "skill_context": skill_context_by_key.get("knowledge_mastery_evaluation", {}),
            "node": {
                "age_years": node.get("age_years"),
                "stage_key": node.get("stage_key"),
                "stage_biography": node.get("stage_biography", ""),
            },
            "events": [
                {
                    "title": event.get("title", ""),
                    "summary": event.get("summary", ""),
                    "detail": event.get("detail", ""),
                    "event_type": event.get("event_type", ""),
                }
                for event in events
            ],
            "interventions": [],
            "pack": {
                "pack_key": pack.get("pack_key", ""),
                "domain_key": pack.get("domain_key", ""),
                "risk_level": pack.get("risk_level", ""),
                "unlock_policy": pack.get("unlock_policy", {}),
                "boundary_policy": pack.get("boundary_policy", {}),
                "manifest": pack.get("manifest", {}),
            },
        }
        try:
            result = client.complete(
                [
                    {
                        "role": "system",
                        "content": "你是知识包自动解锁与掌握度评估器。优先遵守 user 消息中的 knowledge_pack_unlock 和 knowledge_mastery_evaluation Skill。只输出 JSON，字段为 mastery_tier 和 mastery_reason。",
                    },
                    {"role": "user", "content": dumps(prompt)},
                ],
                SafetyDecision(domain="general", risk_level="low", answer_mode="direct_answer", reason="knowledge_mastery"),
            )
            parsed = loads(result.content, {})
        except Exception as exc:
            raise ServiceError(502, "knowledge_mastery_invalid_model_output", f"掌握度评估失败：{exc}") from exc
        if not isinstance(parsed, dict):
            raise ServiceError(502, "knowledge_mastery_invalid_model_output", "掌握度评估返回格式不正确")
        return {
            "mastery_tier": self._normalize_tier(parsed.get("mastery_tier", 25)),
            "mastery_reason": str(parsed.get("mastery_reason", "")),
        }

    def _deterministic_mastery(self, events: list[dict[str, Any]]) -> dict[str, Any]:
        text = " ".join(f"{event.get('title', '')} {event.get('summary', '')} {event.get('detail', '')}" for event in events)
        text_lower = text.lower()
        if any(keyword in text for keyword in ["长期", "系统", "多年", "比赛", "演出"]) or any(
            keyword in text_lower for keyword in ["long-term", "systematic", "years", "competition", "performance"]
        ):
            tier = 75
        elif any(keyword in text for keyword in ["每周", "持续", "练习"]) or any(
            keyword in text_lower for keyword in ["weekly", "continuous", "practice"]
        ):
            tier = 50
        else:
            tier = 25
        return {"mastery_tier": tier, "mastery_reason": "deterministic_test_fallback"}

    def _normalize_tier(self, value: Any) -> int:
        try:
            numeric = int(value)
        except (TypeError, ValueError):
            numeric = 25
        tier = 25
        for accepted in self.ACCEPTED_TIERS:
            if numeric >= accepted:
                tier = accepted
        return tier


class KnowledgeRetrievalService:
    def __init__(
        self,
        database_url: str,
        vector_store: VectorStore | None = None,
        qdrant_url: str | None = None,
        qdrant_collection: str | None = None,
    ) -> None:
        self.database_url = database_url
        self.qdrant_url = os.getenv("QDRANT_URL", "").strip() if qdrant_url is None else qdrant_url.strip()
        self.qdrant_collection = (
            os.getenv("QDRANT_COLLECTION", "ai_dream_knowledge").strip()
            if qdrant_collection is None
            else qdrant_collection.strip()
        ) or "ai_dream_knowledge"
        self.vector_store = vector_store or build_vector_store(self.qdrant_url)

    def search(self, payload: dict[str, Any]) -> dict[str, Any]:
        version_id = str(payload.get("version_id", "")).strip()
        tree_id = str(payload.get("tree_id", "")).strip()
        branch_id = str(payload.get("branch_id", "")).strip()
        node_id = str(payload.get("node_id", "")).strip()
        query = str(payload.get("query", "")).strip()
        if not version_id or not tree_id or not branch_id or not node_id or not query:
            raise ServiceError(400, "invalid_knowledge_search", "检索缺少 version/tree/branch/node/query")
        VersionService(self.database_url).get_version(version_id)
        node = LifeTreeService(self.database_url).get_node(node_id)
        if node["tree_id"] != tree_id or node["branch_id"] != branch_id:
            raise ServiceError(409, "knowledge_scope_mismatch", "节点与检索作用域不一致")

        scope = KnowledgeScopeService(self.database_url)
        visible_bindings = scope.visible_bindings(tree_id, branch_id, node_id)
        visible_pack_ids = [str(binding["pack_id"]) for binding in visible_bindings]
        binding_mastery: dict[str, int] = {}
        for binding in visible_bindings:
            pack_id = str(binding["pack_id"])
            mastery_tier = int(binding.get("mastery_tier") or 25)
            binding_mastery[pack_id] = max(binding_mastery.get(pack_id, 25), mastery_tier)
        lineage_node_ids = set(scope.node_lineage_ids(tree_id, branch_id, node_id))
        query_tokens = _tokens(query)
        scored: list[tuple[float, dict[str, Any]]] = []
        if visible_pack_ids:
            with connect(self.database_url) as conn:
                rows = rows_to_dicts(
                    conn.execute(
                        """
                        SELECT c.*, p.display_name AS pack_name, p.domain_key, p.pack_key
                        FROM knowledge_chunk c
                        JOIN knowledge_pack p ON p.pack_id = c.pack_id
                        WHERE c.version_id = ?
                          AND c.status = 'active'
                          AND p.status = 'published'
                          AND c.pack_id IN ({placeholders})
                          AND c.available_from_age <= ?
                        ORDER BY c.created_at ASC
                        """.format(placeholders=",".join("?" for _ in visible_pack_ids) or "''"),
                        [version_id, *visible_pack_ids, int(node.get("age_years", 0))],
                    ).fetchall()
                )
        else:
            rows = []

        rows = [
            item
            for item in rows
            if (not item.get("available_from_node_id") or item.get("available_from_node_id") in lineage_node_ids)
            and int(item.get("required_mastery_tier") or 25) <= binding_mastery.get(item["pack_id"], 25)
        ]

        for item in rows:
            haystack = f"{item.get('pack_name', '')} {item.get('content', '')}".lower()
            score = 0.0
            for token in query_tokens:
                if token and token in haystack:
                    score += 2.0
            if query.lower() in haystack:
                score += 4.0
            if score > 0:
                chunk = dict(item)
                chunk["score"] = round(score, 2)
                scored.append((score, chunk))

        scored.sort(key=lambda pair: pair[0], reverse=True)
        chunks = [item for _, item in scored[: int(payload.get("top_k", 6) or 6)]]
        retrieval_mode = "keyword"
        if self.qdrant_url:
            retrieval_mode = "keyword_fallback"
            query_vector = payload.get("query_vector")
            if isinstance(query_vector, list) and query_vector:
                try:
                    allowed_chunk_ids = {item["chunk_id"] for item in rows}
                    hits = self.vector_store.search(
                        self.qdrant_collection,
                        [float(value) for value in query_vector],
                        {
                            "must": [
                                {"key": "version_id", "match": {"value": version_id}},
                                {"key": "tree_id", "match": {"value": tree_id}},
                                {"key": "branch_id", "match": {"value": branch_id}},
                                {"key": "node_id", "match": {"value": node_id}},
                            ]
                        },
                        int(payload.get("top_k", 6) or 6),
                    )
                    by_chunk_id = {item["chunk_id"]: item for item in rows}
                    vector_chunks = []
                    for hit in hits:
                        if hit.id not in allowed_chunk_ids or hit.id not in by_chunk_id:
                            continue
                        chunk = dict(by_chunk_id[hit.id])
                        chunk["score"] = round(float(hit.score), 2)
                        vector_chunks.append(chunk)
                    if vector_chunks:
                        chunks = vector_chunks
                        retrieval_mode = "qdrant"
                except Exception:
                    retrieval_mode = "keyword_fallback"
        return {
            "retrieval_mode": retrieval_mode,
            "query": query,
            "visible_pack_ids": visible_pack_ids,
            "pack_ids": sorted({item["pack_id"] for item in chunks}),
            "chunk_ids": [item["chunk_id"] for item in chunks],
            "scores": {item["chunk_id"]: item["score"] for item in chunks},
            "chunks": chunks,
        }


class KnowledgeGapService:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def create_gap(self, payload: dict[str, Any]) -> dict[str, Any]:
        version_id = str(payload.get("version_id", "")).strip()
        title = str(payload.get("title", "")).strip()
        content = str(payload.get("content", "")).strip()
        if not version_id or not title or not content:
            raise ServiceError(400, "invalid_knowledge_gap", "知识缺口缺少必要字段")
        VersionService(self.database_url).get_version(version_id)
        gap_id = new_id("kgap")
        now = now_iso()
        with connect(self.database_url) as conn:
            conn.execute(
                """
                INSERT INTO knowledge_gap (
                  gap_id, version_id, tree_id, branch_id, node_id, gap_scope,
                  title, content, why_it_matters, recommended_action,
                  source_ref, status, created_at, resolved_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, NULL)
                """,
                (
                    gap_id,
                    version_id,
                    str(payload.get("tree_id", "")),
                    str(payload.get("branch_id", "")),
                    str(payload.get("node_id", "")),
                    str(payload.get("gap_scope", "knowledge")),
                    title,
                    content,
                    str(payload.get("why_it_matters", "")),
                    str(payload.get("recommended_action", "")),
                    str(payload.get("source_ref", "")),
                    now,
                ),
            )
            conn.commit()
        return self.get_gap(gap_id)

    def get_gap(self, gap_id: str) -> dict[str, Any]:
        with connect(self.database_url) as conn:
            row = conn.execute("SELECT * FROM knowledge_gap WHERE gap_id = ?", (gap_id,)).fetchone()
        gap = row_to_dict(row)
        if not gap:
            raise ServiceError(404, "knowledge_gap_not_found", "知识缺口不存在")
        return gap

    def list_gaps(self, version_id: str, status: str = "open") -> list[dict[str, Any]]:
        with connect(self.database_url) as conn:
            rows = conn.execute(
                """
                SELECT * FROM knowledge_gap
                WHERE version_id = ? AND status = ?
                ORDER BY created_at DESC
                """,
                (version_id, status),
            ).fetchall()
        return rows_to_dicts(rows)
