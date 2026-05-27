from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from aidream.config import get_settings
from aidream.database import connect, initialize_database
from aidream.services import (
    MemoryService,
    PersonaFacetService,
    PersonaService,
    PromptService,
    ServiceError,
    SkillService,
    VersionService,
)


def _ensure_version(
    versions: VersionService,
    *,
    version_id: str,
    version_no: str,
    version_name: str,
    base_version_id: str,
    change_summary: str,
) -> dict:
    try:
        return versions.create_version(
            {
                "version_id": version_id,
                "version_no": version_no,
                "version_name": version_name,
                "base_version_id": base_version_id,
                "status": "draft",
                "change_summary": change_summary,
                "created_by": "upgrade_v12",
            }
        )
    except ServiceError as exc:
        if exc.code != "version_conflict":
            raise
        return next(item for item in versions.list_versions() if item["version_no"] == version_no)


def _copy_state(database_url: str, source_id: str, target_id: str) -> None:
    personas = PersonaService(database_url)
    if not personas.list_personas(target_id):
        for item in personas.list_personas(source_id):
            personas.create_persona(
                {
                    "version_id": target_id,
                    "profile_type": item["profile_type"],
                    "content": item["content"],
                    "source": f"version_copy:{source_id}",
                    "confidence": item.get("confidence", 1.0),
                    "visibility": item.get("visibility", "internal"),
                    "review_status": item.get("review_status", "approved"),
                }
            )

    prompts = PromptService(database_url)
    if not prompts.list_prompts(target_id):
        for item in prompts.list_prompts(source_id):
            prompts.save_prompt(
                {
                    "version_id": target_id,
                    "prompt_type": item["prompt_type"],
                    "content": item["content"],
                    "status": item.get("status", "active"),
                }
            )

    memory = MemoryService(database_url)
    target_indexes = {item["index_key"]: item for item in memory.list_indexes(target_id)}
    for item in memory.list_indexes(source_id):
        target_indexes[item["index_key"]] = memory.ensure_index(
            target_id, item["index_key"], item["title"], item.get("description", "")
        )
    if not memory.list_memory_items(target_id):
        source_indexes = {item["memory_index_id"]: item["index_key"] for item in memory.list_indexes(source_id)}
        for item in memory.list_memory_items(source_id):
            target_index = target_indexes.get(source_indexes.get(item.get("memory_index_id", "")))
            memory.create_memory_item(
                {
                    "version_id": target_id,
                    "memory_index_id": target_index.get("memory_index_id") if target_index else None,
                    "category": item.get("category", "core_persona"),
                    "topic": item.get("topic", ""),
                    "content": item["content"],
                    "source_type": item.get("source_type", "user_provided"),
                    "trust_level": item.get("trust_level", "user_provided"),
                    "status": item.get("status", "active"),
                }
            )

    skills = SkillService(database_url)
    if not skills.list_skills(target_id):
        for item in skills.list_skills(source_id):
            skills.register_skill(
                {
                    "version_id": target_id,
                    "skill_key": item["skill_key"],
                    "display_name": item["display_name"],
                    "description": item.get("description", ""),
                    "skill_type": item.get("skill_type", "backend"),
                    "trigger_rule": item.get("trigger_rule", ""),
                    "skill_md_path": item.get("skill_md_path", ""),
                    "status": item.get("status", "enabled"),
                    "config": item.get("config", {}),
                }
            )

    facets = PersonaFacetService(database_url)
    with connect(database_url) as conn:
        target_facet_count = conn.execute(
            "SELECT COUNT(*) FROM persona_facet WHERE version_id = ?", (target_id,)
        ).fetchone()[0]
    if not target_facet_count:
        for item in facets.list_facets(source_id, limit=500):
            facets.upsert_facet(
                {
                    "version_id": target_id,
                    "facet_key": item["facet_key"],
                    "facet_group": item["facet_group"],
                    "title": item["title"],
                    "content": item["content"],
                    "status": item["status"],
                    "source_kind": f"version_copy:{source_id}",
                    "source_ref": item["source_ref"],
                    "confidence": item.get("confidence", 0.5),
                    "support_count": item.get("support_count", 1),
                    "contradiction_count": item.get("contradiction_count", 0),
                    "priority": item.get("priority", 0),
                    "review_note": item.get("review_note", ""),
                    "evidence": item.get("evidence", {}),
                }
            )


def _ensure_snapshot(versions: VersionService, version_id: str, snapshot_type: str) -> None:
    try:
        versions.create_snapshot(version_id, snapshot_type)
    except ServiceError as exc:
        if exc.code != "snapshot_exists":
            raise


def upgrade_v12(database_url: str) -> dict[str, str]:
    initialize_database(database_url)
    versions = VersionService(database_url)
    try:
        v10 = next(item for item in versions.list_versions() if item["version_no"] == "V1.0")
    except StopIteration as exc:
        raise RuntimeError("请先运行 scripts/seed_v1.py 建立 V1.0 基线。") from exc

    v11 = _ensure_version(
        versions,
        version_id="v1_1",
        version_no="V1.1",
        version_name="Dream Worker 初版",
        base_version_id=v10["version_id"],
        change_summary="在 V1.0 基线之上记录做梦流程与 Dream Patch 的可运行状态。",
    )
    _copy_state(database_url, v10["version_id"], v11["version_id"])
    _ensure_snapshot(versions, v11["version_id"], "v1_1_dream_baseline")

    v12 = _ensure_version(
        versions,
        version_id="v1_2",
        version_no="V1.2",
        version_name="Skill 成长验证版",
        base_version_id=v11["version_id"],
        change_summary="新增 Skill Candidate、Sandbox 对比、人工启用和对话调用证据。",
    )
    _copy_state(database_url, v11["version_id"], v12["version_id"])
    _ensure_snapshot(versions, v12["version_id"], "v1_2_skill_growth_start")
    versions.activate(v12["version_id"])
    return {"v1_1": v11["version_id"], "v1_2": v12["version_id"], "active": v12["version_id"]}


def main() -> None:
    settings = get_settings()
    result = upgrade_v12(settings.database_url)
    print(f"V1.2 upgrade completed: active={result['active']}")


if __name__ == "__main__":
    main()
