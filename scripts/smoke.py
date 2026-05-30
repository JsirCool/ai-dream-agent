from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from aidream.database import connect, initialize_database
from aidream.knowledge_services import KnowledgePackService, KnowledgeRetrievalService, KnowledgeUnlockService
from aidream.life_services import (
    InterventionService,
    LifeEventService,
    LifeNodeService,
    LifeSimulationService,
    LifeTrainingGuardService,
    LifeTreeService,
)
from aidream.model_client import LocalStubModelClient
from aidream.services import AgentService, PersonaAIService, PersonaService, ServiceError, VersionService


def assert_true(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


class FakeVectorStore:
    def __init__(self) -> None:
        self.points: list[dict[str, Any]] = []

    def upsert(self, collection: str, points: list[dict[str, Any]]) -> None:
        self.points.extend(points)

    def search(self, collection: str, vector: list[float], filters: dict[str, Any], limit: int) -> list[Any]:
        return []


def expect_service_error(code: str, fn) -> None:
    try:
        fn()
    except ServiceError as exc:
        assert_true(exc.code == code, f"expected {code}, got {exc.code}")
        return
    raise AssertionError(f"expected ServiceError({code})")


def main() -> None:
    os.environ.setdefault("USE_LLM_STUB", "true")
    with tempfile.TemporaryDirectory() as tmp:
        database_url = f"sqlite:///{Path(tmp) / 'smoke.sqlite3'}"
        os.environ["DATABASE_URL"] = database_url
        initialize_database(database_url)

        versions = VersionService(database_url)
        version = versions.create_version(
            {
                "version_id": "v1_3",
                "version_no": "V1.3",
                "version_name": "V1.3 smoke",
                "created_by": "smoke",
            }
        )
        versions.activate(version["version_id"])

        trees = LifeTreeService(database_url)
        tree = trees.create_tree({"version_id": version["version_id"]})
        root = trees.list_branches(tree["tree_id"])[0]
        root_nodes = trees.list_nodes(root["branch_id"])
        middle = root_nodes[1]
        work = root_nodes[-1]
        assert_true(root["branch_role"] == "main" and int(root["is_trainable"]) == 1, "root branch must be trainable main")

        fork = InterventionService(database_url).create_intervention(
            middle["node_id"],
            {"intervention_type": "music", "prompt": "middle school starts music practice"},
        )
        fork_nodes = trees.list_nodes(fork["branch"]["branch_id"])
        assert_true(len(fork_nodes) == 1, "intervention branch must start with one node")
        expect_service_error(
            "active_provider_required",
            lambda: LifeSimulationService(database_url).simulate_to_work(fork["first_node_id"], require_active_provider=True),
        )
        simulated = LifeSimulationService(database_url, allow_test_fallback=True).simulate_to_work(fork["first_node_id"])
        assert_true(simulated["created_count"] >= 1, "simulate-to-work must create future stages")
        simulated_nodes = trees.list_nodes(fork["branch"]["branch_id"])
        assert_true(
            [node["stage_key"] for node in simulated_nodes] == [
                "middle_school",
                "high_school",
                "college",
                "early_career",
            ],
            "simulate-to-work must produce a complete branch timeline",
        )
        assert_true(simulated_nodes[-1]["future_status"] == "complete", "work node must be complete")
        assert_true(
            len(LifeEventService(database_url).list_events(simulated["last_node_id"])) >= 1,
            "generated work node must include expandable events",
        )

        before_layout_count = len(trees.list_nodes(root["branch_id"]))
        LifeNodeService(database_url).update_layout(middle["node_id"], {"x": 300, "y": 200})
        assert_true(len(trees.list_nodes(root["branch_id"])) == before_layout_count, "layout must not prune future")
        expect_service_error(
            "destructive_edit_confirmation_required",
            lambda: LifeNodeService(database_url).update_life_fact(middle["node_id"], {"stage_biography": "changed"}),
        )
        expect_service_error(
            "destructive_edit_confirmation_required",
            lambda: LifeEventService(database_url).create_event(middle["node_id"], {"title": "missing confirm"}),
        )

        packs = KnowledgePackService(database_url)
        ignored_status = packs.create_pack(
            {
                "version_id": version["version_id"],
                "pack_key": "cannot_force_publish",
                "pack_type": "intervention",
                "display_name": "Cannot Force Publish",
                "domain_key": "music",
                "risk_level": "low",
                "status": "published",
            }
        )
        assert_true(ignored_status["status"] != "published", "normal create_pack must not force published")
        high_risk = packs.create_pack(
            {
                "version_id": version["version_id"],
                "pack_key": "medicine_basic",
                "pack_type": "professional_domain",
                "display_name": "Medicine Basic",
                "domain_key": "medicine",
                "risk_level": "high",
            }
        )
        expect_service_error("knowledge_boundary_required", lambda: packs.publish_pack(high_risk["pack_id"]))

        music_pack = packs.create_pack(
            {
                "version_id": version["version_id"],
                "pack_key": "music_intro",
                "pack_type": "intervention",
                "display_name": "Music Intro",
                "domain_key": "music",
                "risk_level": "low",
                "unlock_policy": {"requires_any_event_type": ["instrument_training"]},
            }
        )
        packs.publish_pack(music_pack["pack_id"])
        packs.import_source(
            music_pack["pack_id"],
            {
                "title": "Music Basics",
                "content": "Rhythm organizes musical time.\nCounterpoint coordinates independent melodies.",
                "chunks": [
                    {"content": "Rhythm organizes musical time.", "required_mastery_tier": 25},
                    {"content": "Counterpoint coordinates independent melodies.", "required_mastery_tier": 75},
                ],
            },
        )
        LifeEventService(database_url).create_event(
            fork["first_node_id"],
            {
                "title": "Started instrument practice",
                "detail": "Weekly piano practice after school.",
                "event_type": "instrument_training",
                "confirm_destructive": True,
            },
        )
        unlock = KnowledgeUnlockService(database_url, allow_test_fallback=True).refresh_node_unlocks(fork["first_node_id"])
        assert_true(unlock["bindings"][0]["mastery_tier"] == 50, "mastery tier must be stored")
        assert_true(unlock["bindings"][0]["mastery_reason"], "mastery reason must be stored")
        fork_result = KnowledgeRetrievalService(database_url).search(
            {
                "version_id": version["version_id"],
                "tree_id": tree["tree_id"],
                "branch_id": fork["branch"]["branch_id"],
                "node_id": fork["first_node_id"],
                "query": "music rhythm counterpoint",
            }
        )
        root_result = KnowledgeRetrievalService(database_url).search(
            {
                "version_id": version["version_id"],
                "tree_id": tree["tree_id"],
                "branch_id": root["branch_id"],
                "node_id": middle["node_id"],
                "query": "music rhythm counterpoint",
            }
        )
        assert_true([chunk["required_mastery_tier"] for chunk in fork_result["chunks"]] == [25], "mastery filter failed")
        assert_true(root_result["chunks"] == [], "root branch must not read intervention knowledge")

        node_chat = AgentService(database_url, LocalStubModelClient()).chat(
            {
                "version_id": version["version_id"],
                "channel": "test_console",
                "user_input": "What is rhythm?",
                "sync_context": True,
                "tree_id": tree["tree_id"],
                "branch_id": fork["branch"]["branch_id"],
                "node_id": fork["first_node_id"],
            }
        )
        assert_true(node_chat["life_context"]["node_id"] == fork["first_node_id"], "node chat must keep life context")
        assert_true(node_chat["retrieved_knowledge_ids"], "node chat must retrieve scoped knowledge evidence")
        assert_true(node_chat["memory_capture_status"] == "captured", "node chat must capture scoped long-term memory")
        continued_chat = AgentService(database_url, LocalStubModelClient()).chat(
            {
                "version_id": version["version_id"],
                "channel": "test_console",
                "conversation_id": node_chat["conversation_id"],
                "user_input": "Continue in this same node.",
                "sync_context": False,
                "tree_id": tree["tree_id"],
                "branch_id": fork["branch"]["branch_id"],
                "node_id": fork["first_node_id"],
            }
        )
        assert_true(continued_chat["conversation_id"] == node_chat["conversation_id"], "same node must reuse conversation")
        expect_service_error(
            "conversation_life_context_mismatch",
            lambda: AgentService(database_url, LocalStubModelClient()).chat(
                {
                    "version_id": version["version_id"],
                    "channel": "test_console",
                    "conversation_id": node_chat["conversation_id"],
                    "user_input": "Try to move this chat into the root middle-school node.",
                    "sync_context": False,
                    "tree_id": tree["tree_id"],
                    "branch_id": root["branch_id"],
                    "node_id": middle["node_id"],
                }
            ),
        )
        with connect(database_url) as conn:
            conversation_count_before_invalid_context = conn.execute(
                "SELECT COUNT(*) FROM conversation_record"
            ).fetchone()[0]
            message_count_before_invalid_context = conn.execute(
                "SELECT COUNT(*) FROM conversation_message"
            ).fetchone()[0]
            memory_count_before_invalid_context = conn.execute(
                "SELECT COUNT(*) FROM memory_item WHERE category = 'conversation_context'"
            ).fetchone()[0]
        expect_service_error(
            "life_node_not_found",
            lambda: AgentService(database_url, LocalStubModelClient()).chat(
                {
                    "version_id": version["version_id"],
                    "channel": "test_console",
                    "user_input": "This node does not exist and must not persist.",
                    "sync_context": True,
                    "tree_id": tree["tree_id"],
                    "branch_id": fork["branch"]["branch_id"],
                    "node_id": "node_missing",
                }
            ),
        )
        with connect(database_url) as conn:
            assert_true(
                conn.execute("SELECT COUNT(*) FROM conversation_record").fetchone()[0]
                == conversation_count_before_invalid_context,
                "invalid life context must not create a conversation",
            )
            assert_true(
                conn.execute("SELECT COUNT(*) FROM conversation_message").fetchone()[0]
                == message_count_before_invalid_context,
                "invalid life context must not create messages",
            )
            assert_true(
                conn.execute("SELECT COUNT(*) FROM memory_item WHERE category = 'conversation_context'").fetchone()[0]
                == memory_count_before_invalid_context,
                "invalid life context must not capture node memory",
            )

        fake = FakeVectorStore()
        vector_packs = KnowledgePackService(database_url, vector_store=fake)
        vector_pack = vector_packs.create_pack(
            {
                "version_id": version["version_id"],
                "pack_key": "music_vectors",
                "pack_type": "intervention",
                "display_name": "Music Vectors",
                "domain_key": "music",
                "risk_level": "low",
            }
        )
        vector_packs.publish_pack(vector_pack["pack_id"])
        vector_packs.import_source(
            vector_pack["pack_id"],
            {
                "title": "Rhythm Vector",
                "content": "Rhythm organizes musical time.",
                "chunks": [{"content": "Rhythm organizes musical time.", "embedding": [0.1, 0.2]}],
            },
        )
        assert_true(fake.points and "boundary_rule_hash" in fake.points[0]["payload"], "qdrant payload missing boundary")
        no_embedding = FakeVectorStore()
        keyword_pack_service = KnowledgePackService(database_url, vector_store=no_embedding)
        keyword_pack = keyword_pack_service.create_pack(
            {
                "version_id": version["version_id"],
                "pack_key": "keyword_only",
                "pack_type": "intervention",
                "display_name": "Keyword Only",
                "domain_key": "music",
                "risk_level": "low",
            }
        )
        keyword_pack_service.publish_pack(keyword_pack["pack_id"])
        keyword_pack_service.import_source(keyword_pack["pack_id"], {"title": "Keyword", "content": "Harmony keyword."})
        assert_true(no_embedding.points == [], "qdrant upsert must be skipped without embeddings")

        LifeTrainingGuardService(database_url).assert_trainable_node(work["node_id"])
        expect_service_error(
            "life_node_not_trainable",
            lambda: LifeTrainingGuardService(database_url).assert_trainable_node(fork["first_node_id"]),
        )
        chat = AgentService(database_url, LocalStubModelClient()).chat(
            {"version_id": version["version_id"], "channel": "test_console", "user_input": "hello", "sync_context": False}
        )
        assert_true(chat["conversation_id"].startswith("conv_"), "legacy no-life chat must still work")
        saved_persona = PersonaAIService(database_url).save(
            {
                "blogger_name": "Persona Smoke",
                "profile": "Public creator persona",
                "dialogue_samples": "Persona Smoke: hello",
                "persona_result": {
                    "identity": "Public creator persona",
                    "character": [],
                    "style": [],
                    "preferences": [],
                    "mentalModels": [],
                    "decisionHeuristics": [],
                    "interactionPatterns": [],
                    "antiPatterns": [],
                    "tensions": [],
                    "boundaries": [],
                    "memoryCandidates": [],
                    "dailyPersonaCandidates": [
                        {"candidate_id": "daily_trait_1", "trait": "accepted private trait", "status": "accepted"},
                        {"candidate_id": "daily_trait_2", "trait": "pending script inference", "status": "pending"},
                    ],
                },
                "persona_insights": {
                    "languageStyle": {},
                    "baseMemory": {},
                    "memoryIndex": [],
                },
            }
        )
        assert_true(
            saved_persona["persona_result"]["acceptedDailyPersonaTraits"] == ["accepted private trait"],
            "persona save must apply accepted daily traits only",
        )
        persona_context = AgentService(database_url, LocalStubModelClient())._build_chat_persona_context(
            version["version_id"],
            PersonaService(database_url).list_personas(version["version_id"]),
        )
        assert_true("accepted private trait" in persona_context, "accepted daily trait must enter chat context")
        assert_true("pending script inference" not in persona_context, "pending daily trait must not enter chat context")

        print(
            json.dumps(
                {
                    "version_id": version["version_id"],
                    "tree_id": tree["tree_id"],
                    "music_branch_id": fork["branch"]["branch_id"],
                    "music_node_id": fork["first_node_id"],
                    "music_pack_id": music_pack["pack_id"],
                    "checks": "ok",
                },
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            )
        )


if __name__ == "__main__":
    main()
