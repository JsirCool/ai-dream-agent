from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from aidream.config import get_settings
from aidream.database import initialize_database
from aidream.knowledge_services import KnowledgePackService, KnowledgeSourceService, KnowledgeUnlockService
from aidream.life_services import InterventionService, LifeEventService, LifeTreeService
from aidream.services import ServiceError, VersionService


VERSION_ID = "v1_3"
INTERVENTION_PROMPT = "中学开始系统学习音乐"


def _get_or_create_v13(database_url: str) -> dict[str, Any]:
    versions = VersionService(database_url)
    try:
        version = versions.get_version(VERSION_ID)
    except ServiceError:
        version = versions.create_version(
            {
                "version_id": VERSION_ID,
                "version_no": "V1.3",
                "version_name": "人生树 RAG",
                "created_by": "seed_v13",
            }
        )
    return versions.activate(version["version_id"])


def _get_or_create_music_branch(database_url: str, tree: dict[str, Any]) -> tuple[dict[str, Any], str]:
    life_trees = LifeTreeService(database_url)
    root_branch = next(branch for branch in life_trees.list_branches(tree["tree_id"]) if branch["branch_key"] == "root")
    middle_node = next(
        node for node in life_trees.list_nodes(root_branch["branch_id"]) if node["stage_key"] == "middle_school"
    )
    existing_branch = next(
        (
            branch
            for branch in life_trees.list_branches(tree["tree_id"])
            if branch.get("parent_branch_id") == root_branch["branch_id"]
            and branch.get("fork_node_id") == middle_node["node_id"]
            and branch.get("fork_reason") == INTERVENTION_PROMPT
        ),
        None,
    )
    if existing_branch:
        first_node = next(
            node
            for node in life_trees.list_nodes(existing_branch["branch_id"])
            if node["stage_key"] == "middle_school"
        )
        return existing_branch, first_node["node_id"]

    fork = InterventionService(database_url).create_intervention(
        middle_node["node_id"],
        {"intervention_type": "music", "prompt": INTERVENTION_PROMPT, "created_by": "seed_v13"},
    )
    return fork["branch"], fork["first_node_id"]


def _get_or_create_pack(database_url: str, version_id: str, pack_data: dict[str, Any]) -> dict[str, Any]:
    packs = KnowledgePackService(database_url)
    existing = next(
        (pack for pack in packs.list_packs(version_id) if pack["pack_key"] == pack_data["pack_key"]),
        None,
    )
    if existing:
        return existing
    return packs.create_pack(
        {
            "version_id": version_id,
            "pack_key": pack_data["pack_key"],
            "pack_type": pack_data["pack_type"],
            "display_name": pack_data["display_name"],
            "domain_key": pack_data["domain_key"],
            "risk_level": pack_data["risk_level"],
        }
    )


def _ensure_music_event(database_url: str, node_id: str) -> dict[str, Any]:
    events = LifeEventService(database_url)
    existing = next(
        (event for event in events.list_events(node_id) if event.get("event_type") == "instrument_training"),
        None,
    )
    if existing:
        return existing
    return events.create_event(
        node_id,
        {
            "title": "中学开始学习乐器",
            "summary": "每周持续练习音乐基础",
            "detail": "从中学阶段开始每周练习一门乐器，逐步形成音乐兴趣和基础能力。",
            "event_type": "instrument_training",
            "source_type": "seed",
            "confirm_destructive": True,
        },
    )


def main() -> None:
    settings = get_settings()
    initialize_database(settings.database_url)
    version = _get_or_create_v13(settings.database_url)

    life_trees = LifeTreeService(settings.database_url)
    trees = life_trees.list_trees(version["version_id"])
    tree = trees[0] if trees else life_trees.create_tree(
        {"version_id": version["version_id"], "life_seed": {"source": "seed_v13"}}
    )
    music_branch, music_node_id = _get_or_create_music_branch(settings.database_url, tree)

    pack_path = ROOT / "data" / "knowledge_packs" / "music_intro.json"
    pack_data = json.loads(pack_path.read_text(encoding="utf-8"))
    pack = _get_or_create_pack(settings.database_url, version["version_id"], pack_data)

    sources = KnowledgeSourceService(settings.database_url)
    existing_titles = {source["title"] for source in sources.list_sources(pack["pack_id"])}
    pack_service = KnowledgePackService(settings.database_url)
    for source in pack_data["sources"]:
        if source["title"] not in existing_titles:
            pack_service.import_source(pack["pack_id"], source)

    pack = pack_service.publish_pack(pack["pack_id"])
    music_event = _ensure_music_event(settings.database_url, music_node_id)
    unlock = KnowledgeUnlockService(settings.database_url, allow_test_fallback=True).refresh_node_unlocks(music_node_id)

    print(
        json.dumps(
            {
                "version_id": version["version_id"],
                "tree_id": tree["tree_id"],
                "music_branch_id": music_branch["branch_id"],
                "music_node_id": music_node_id,
                "music_pack_id": pack["pack_id"],
                "music_event_id": music_event["event_id"],
                "binding_ids": [binding["binding_id"] for binding in unlock["bindings"]],
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    os.environ.setdefault("USE_LLM_STUB", "true")
    main()
