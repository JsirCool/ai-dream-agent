from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from aidream.database import connect, initialize_database
from aidream.model_client import ModelResult
from aidream.safety import SafetyDecision
from aidream.utils import dumps


class CapturingModelClient:
    def __init__(self, content: str) -> None:
        self.content = content
        self.messages: list[dict[str, str]] = []

    def complete(self, messages: list[dict[str, str]], safety: SafetyDecision) -> ModelResult:
        self.messages = messages
        return ModelResult(
            content=self.content,
            provider="capture",
            model="capture-model",
            latency_ms=1,
            token_usage={"prompt_tokens": 0, "completion_tokens": 0},
            is_stub=False,
            raw_response={"capture": True},
        )


class V13LifeTreeRagTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.database_url = f"sqlite:///{Path(self.tmp.name) / 'test.sqlite3'}"
        os.environ["DATABASE_URL"] = self.database_url
        os.environ["USE_LLM_STUB"] = "true"
        initialize_database(self.database_url)

    def tearDown(self) -> None:
        os.environ.pop("DATABASE_URL", None)
        os.environ.pop("USE_LLM_STUB", None)
        self.tmp.cleanup()

    def _create_version(self) -> dict:
        from aidream.services import VersionService

        versions = VersionService(self.database_url)
        version = versions.create_version(
            {"version_id": "v1_3", "version_no": "V1.3", "version_name": "人生树 RAG 版"}
        )
        versions.activate(version["version_id"])
        return version

    def test_v13_schema_has_life_and_knowledge_tables(self) -> None:
        with connect(self.database_url) as conn:
            tables = {
                row["name"]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                ).fetchall()
            }

        for table in {
            "life_tree",
            "life_branch",
            "life_node",
            "life_state_snapshot",
            "life_event",
            "life_intervention",
            "knowledge_pack",
            "knowledge_source",
            "knowledge_chunk",
            "knowledge_pack_binding",
            "knowledge_state_snapshot",
            "knowledge_query_log",
            "knowledge_gap",
        }:
            self.assertIn(table, tables)

        with connect(self.database_url) as conn:
            memory_columns = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(memory_item)").fetchall()
            }
            conversation_columns = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(conversation_record)").fetchall()
            }

        for column in {
            "scope_type",
            "tree_id",
            "branch_id",
            "node_id",
            "inheritance_mode",
            "visibility_json",
        }:
            self.assertIn(column, memory_columns)

        for column in {
            "scope_type",
            "tree_id",
            "branch_id",
            "node_id",
        }:
            self.assertIn(column, conversation_columns)

        with connect(self.database_url) as conn:
            branch_columns = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(life_branch)").fetchall()
            }
            node_columns = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(life_node)").fetchall()
            }
            event_columns = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(life_event)").fetchall()
            }
            pack_columns = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(knowledge_pack)").fetchall()
            }
            chunk_columns = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(knowledge_chunk)").fetchall()
            }
            binding_columns = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(knowledge_pack_binding)").fetchall()
            }

        for column in {"branch_role", "is_trainable"}:
            self.assertIn(column, branch_columns)
        for column in {"node_type", "stage_biography", "future_status", "layout_json"}:
            self.assertIn(column, node_columns)
        for column in {"event_order", "impact_json", "skill_delta_json"}:
            self.assertIn(column, event_columns)
        for column in {"template_id", "manifest_json"}:
            self.assertIn(column, pack_columns)
        for column in {"required_mastery_tier", "topic_tags_json", "source_trust_level"}:
            self.assertIn(column, chunk_columns)
        for column in {
            "unlocked_by_event_id",
            "unlock_reason",
            "mastery_tier",
            "mastery_reason",
            "binding_source",
        }:
            self.assertIn(column, binding_columns)

    def test_life_tree_service_creates_default_root_branch_and_nodes(self) -> None:
        from aidream.life_services import LifeTreeService

        version = self._create_version()
        service = LifeTreeService(self.database_url)
        tree = service.create_tree(
            {
                "version_id": version["version_id"],
                "life_seed": {"name": "测试人设", "origin": "manual"},
            }
        )

        self.assertEqual(tree["version_id"], "v1_3")
        self.assertEqual(tree["life_seed"]["name"], "测试人设")
        self.assertTrue(tree["root_branch_id"].startswith("branch_"))
        branches = service.list_branches(tree["tree_id"])
        self.assertEqual(len(branches), 1)
        self.assertEqual(branches[0]["branch_key"], "root")
        nodes = service.list_nodes(branches[0]["branch_id"])
        self.assertEqual(
            [node["stage_key"] for node in nodes],
            ["childhood", "middle_school", "high_school", "college", "early_career"],
        )
        self.assertEqual(nodes[1]["age_label"], "中学")
        state = service.get_state_view(nodes[1]["node_id"])
        self.assertEqual(state["node"]["node_id"], nodes[1]["node_id"])
        self.assertIn("identity_threads", state["snapshot"])

    def test_intervention_creates_only_one_intervention_node_before_simulation(self) -> None:
        from aidream.life_services import InterventionService, LifeTreeService

        version = self._create_version()
        tree_service = LifeTreeService(self.database_url)
        tree = tree_service.create_tree({"version_id": version["version_id"]})
        root_branch = tree_service.list_branches(tree["tree_id"])[0]
        middle_node = tree_service.list_nodes(root_branch["branch_id"])[1]

        result = InterventionService(self.database_url).create_intervention(
            middle_node["node_id"],
            {
                "intervention_type": "professional_interest",
                "prompt": "中学开始系统学习音乐",
                "payload": {"domain_key": "music", "pack_key": "music_intro"},
                "created_by": "test",
            },
        )

        fork_nodes = tree_service.list_nodes(result["branch"]["branch_id"])
        self.assertEqual(len(fork_nodes), 1)
        self.assertEqual(fork_nodes[0]["node_type"], "intervention")
        self.assertEqual(fork_nodes[0]["node_order"], middle_node["node_order"])
        self.assertEqual(fork_nodes[0]["stage_key"], "middle_school")
        self.assertEqual(fork_nodes[0]["future_status"], "needs_simulation")
        self.assertIn("音乐", fork_nodes[0]["stage_biography"])
        self.assertEqual(result["branch"]["parent_branch_id"], root_branch["branch_id"])
        self.assertEqual(result["branch"]["fork_node_id"], middle_node["node_id"])
        from aidream.life_services import normalize_branch_role

        self.assertEqual(normalize_branch_role(result["branch"]["branch_role"]), "dream_simulation")
        self.assertEqual(result["branch"]["is_trainable"], 0)
        self.assertEqual(result["branch"]["status"], "needs_simulation")
        self.assertEqual(result["intervention"]["target_branch_id"], result["branch"]["branch_id"])
        state = tree_service.get_state_view(fork_nodes[0]["node_id"])
        self.assertIn("中学开始系统学习音乐", state["snapshot"]["identity_threads"])

    def test_life_event_edit_deletes_future_nodes_and_descendant_branches(self) -> None:
        from aidream.life_services import InterventionService, LifeEventService, LifeTreeService

        version = self._create_version()
        trees = LifeTreeService(self.database_url)
        tree = trees.create_tree({"version_id": version["version_id"]})
        root = trees.list_branches(tree["tree_id"])[0]
        nodes = trees.list_nodes(root["branch_id"])
        middle = nodes[1]
        college = nodes[3]
        child_fork = InterventionService(self.database_url).create_intervention(
            college["node_id"],
            {"intervention_type": "study_abroad", "prompt": "大学去了国外读书"},
        )

        event = LifeEventService(self.database_url).create_event(
            middle["node_id"],
            {
                "title": "开始学习音乐",
                "detail": "每周练习钢琴",
                "event_type": "instrument_training",
                "confirm_destructive": True,
            },
        )

        remaining = trees.list_nodes(root["branch_id"])
        self.assertEqual([node["node_order"] for node in remaining], [0, 1])
        self.assertEqual(remaining[-1]["future_status"], "needs_simulation")
        branches = trees.list_branches(tree["tree_id"])
        self.assertNotIn(child_fork["branch"]["branch_id"], {branch["branch_id"] for branch in branches})
        updated = LifeEventService(self.database_url).update_event(
            event["event_id"],
            {
                "title": "长期学习音乐",
                "detail": "持续多年练习钢琴",
                "event_type": "instrument_training",
                "confirm_destructive": True,
            },
        )
        self.assertEqual(updated["title"], "长期学习音乐")

    def test_simulate_next_generates_one_future_stage_after_intervention(self) -> None:
        from aidream.life_services import InterventionService, LifeSimulationService, LifeTreeService

        version = self._create_version()
        trees = LifeTreeService(self.database_url)
        tree = trees.create_tree({"version_id": version["version_id"]})
        root = trees.list_branches(tree["tree_id"])[0]
        middle = trees.list_nodes(root["branch_id"])[1]
        fork = InterventionService(self.database_url).create_intervention(
            middle["node_id"],
            {"intervention_type": "music", "prompt": "中学开始系统学习音乐"},
        )

        created = LifeSimulationService(self.database_url, allow_test_fallback=True).simulate_next(fork["first_node_id"])

        self.assertEqual(created["stage_key"], "high_school")
        self.assertEqual(created["node_order"], 2)
        self.assertEqual(created["future_status"], "needs_simulation")
        self.assertIn("音乐", created["stage_biography"])

    def test_simulate_next_requires_confirmation_before_overwriting_future_nodes(self) -> None:
        from aidream.life_services import LifeSimulationService, LifeTreeService
        from aidream.services import ServiceError

        version = self._create_version()
        trees = LifeTreeService(self.database_url)
        tree = trees.create_tree({"version_id": version["version_id"]})
        root = trees.list_branches(tree["tree_id"])[0]
        middle = trees.list_nodes(root["branch_id"])[1]

        service = LifeSimulationService(self.database_url, allow_test_fallback=True)
        with self.assertRaises(ServiceError) as err:
            service.simulate_next(middle["node_id"])

        self.assertEqual(err.exception.code, "destructive_simulation_confirmation_required")

        created = service.simulate_next(
            middle["node_id"],
            {"confirm_destructive": True, "generation_note": "让他继续接触音乐，但不要直接成为职业音乐人"},
        )
        remaining = trees.list_nodes(root["branch_id"])

        self.assertEqual(created["stage_key"], "high_school")
        self.assertEqual([node["node_order"] for node in remaining], [0, 1, 2])
        self.assertEqual(remaining[-1]["node_id"], created["node_id"])
        self.assertIn("继续接触音乐", created["stage_biography"])

    def test_simulate_to_work_completes_branch_to_work_node(self) -> None:
        from aidream.life_services import InterventionService, LifeSimulationService, LifeTreeService

        version = self._create_version()
        trees = LifeTreeService(self.database_url)
        tree = trees.create_tree({"version_id": version["version_id"]})
        root = trees.list_branches(tree["tree_id"])[0]
        middle = trees.list_nodes(root["branch_id"])[1]
        fork = InterventionService(self.database_url).create_intervention(
            middle["node_id"],
            {"intervention_type": "music", "prompt": "中学开始系统学习音乐"},
        )

        result = LifeSimulationService(self.database_url, allow_test_fallback=True).simulate_to_work(fork["first_node_id"])

        self.assertEqual(result["created_count"], 3)
        nodes = trees.list_nodes(fork["branch"]["branch_id"])
        self.assertEqual([node["stage_key"] for node in nodes], ["middle_school", "high_school", "college", "early_career"])
        self.assertEqual(nodes[-1]["future_status"], "complete")

    def test_life_simulation_prompt_loads_life_stage_and_event_expansion_skill_content(self) -> None:
        from aidream.life_services import LifeSimulationService, LifeTreeService

        version = self._create_version()
        trees = LifeTreeService(self.database_url)
        tree = trees.create_tree({"version_id": version["version_id"]})
        root = trees.list_branches(tree["tree_id"])[0]
        middle = trees.list_nodes(root["branch_id"])[1]
        capture = CapturingModelClient(
            dumps(
                {
                    "stage_biography": "高中阶段继续形成稳定兴趣。",
                    "events": [
                        {
                            "title": "继续探索兴趣",
                            "summary": "开始更系统地安排练习。",
                            "detail": "这一阶段延续中学经历，但不读取更晚阶段。",
                            "event_type": "life",
                            "impact": {"identity": [], "relationships": [], "skills": []},
                            "skill_delta": {},
                        }
                    ],
                    "state_delta": {"traits": {}, "goals": [], "relationships": {}, "skills": {}, "identity_threads": []},
                }
            )
        )

        with patch("aidream.life_services.ModelProviderService.active_client", return_value=capture):
            LifeSimulationService(self.database_url).simulate_next(
                middle["node_id"],
                {"confirm_destructive": True},
            )

        request_text = dumps(capture.messages)
        self.assertIn("life-stage-simulation", request_text)
        self.assertIn("life-event-expansion", request_text)
        self.assertIn("不要读取、引用或暗示后续节点的未来知识", request_text)
        self.assertIn("阶段小传说明这一时期的大方向", request_text)

    def test_life_simulation_marks_missing_skill_and_keeps_old_prompt_fallback(self) -> None:
        from aidream.life_services import LifeSimulationService, LifeTreeService

        version = self._create_version()
        trees = LifeTreeService(self.database_url)
        tree = trees.create_tree({"version_id": version["version_id"]})
        root = trees.list_branches(tree["tree_id"])[0]
        middle = trees.list_nodes(root["branch_id"])[1]
        empty_skills_dir = str(Path(self.tmp.name) / "empty_skills")
        capture = CapturingModelClient(
            dumps(
                {
                    "stage_biography": "高中阶段继续形成稳定兴趣。",
                    "events": [
                        {
                            "title": "继续探索兴趣",
                            "summary": "继续发展。",
                            "detail": "使用旧提示词兜底生成。",
                            "event_type": "life",
                            "impact": {"identity": [], "relationships": [], "skills": []},
                            "skill_delta": {},
                        }
                    ],
                    "state_delta": {"traits": {}, "goals": [], "relationships": {}, "skills": {}, "identity_threads": []},
                }
            )
        )

        with patch.dict(os.environ, {"AIDREAM_SKILLS_DIR": empty_skills_dir}):
            with patch("aidream.life_services.ModelProviderService.active_client", return_value=capture):
                created = LifeSimulationService(self.database_url).simulate_next(
                    middle["node_id"],
                    {"confirm_destructive": True},
                )

        request_text = dumps(capture.messages)
        self.assertEqual(created["stage_key"], "high_school")
        self.assertIn("life_stage_simulation", request_text)
        self.assertIn("life_event_expansion", request_text)
        self.assertIn("missing", request_text)
        self.assertIn("generation_rules", request_text)

    def test_life_simulation_requires_active_provider_without_test_fallback(self) -> None:
        from aidream.life_services import InterventionService, LifeSimulationService, LifeTreeService
        from aidream.services import ServiceError

        version = self._create_version()
        trees = LifeTreeService(self.database_url)
        tree = trees.create_tree({"version_id": version["version_id"]})
        root = trees.list_branches(tree["tree_id"])[0]
        middle = trees.list_nodes(root["branch_id"])[1]
        fork = InterventionService(self.database_url).create_intervention(
            middle["node_id"],
            {"intervention_type": "music", "prompt": "middle school starts music practice"},
        )

        with self.assertRaises(ServiceError) as err:
            LifeSimulationService(self.database_url).simulate_next(
                fork["first_node_id"],
                require_active_provider=True,
            )

        self.assertEqual(err.exception.code, "active_provider_required")

    def test_node_layout_update_does_not_prune_future_nodes(self) -> None:
        from aidream.life_services import LifeNodeService, LifeTreeService

        version = self._create_version()
        trees = LifeTreeService(self.database_url)
        tree = trees.create_tree({"version_id": version["version_id"]})
        branch = trees.list_branches(tree["tree_id"])[0]
        middle = trees.list_nodes(branch["branch_id"])[1]
        before_count = len(trees.list_nodes(branch["branch_id"]))

        updated = LifeNodeService(self.database_url).update_layout(middle["node_id"], {"x": 360, "y": 180})
        after_count = len(trees.list_nodes(branch["branch_id"]))

        self.assertEqual(updated["layout_json"], {"x": 360.0, "y": 180.0})
        self.assertEqual(after_count, before_count)

    def test_stage_biography_edit_prunes_future_and_marks_needs_simulation(self) -> None:
        from aidream.life_services import LifeNodeService, LifeTreeService

        version = self._create_version()
        trees = LifeTreeService(self.database_url)
        tree = trees.create_tree({"version_id": version["version_id"]})
        branch = trees.list_branches(tree["tree_id"])[0]
        middle = trees.list_nodes(branch["branch_id"])[1]

        updated = LifeNodeService(self.database_url).update_life_fact(
            middle["node_id"],
            {
                "stage_biography": "middle school starts serious music practice",
                "confirm_destructive": True,
            },
        )
        remaining = trees.list_nodes(branch["branch_id"])

        self.assertEqual(updated["stage_biography"], "middle school starts serious music practice")
        self.assertEqual([node["node_order"] for node in remaining], [0, 1])
        self.assertEqual(remaining[-1]["future_status"], "needs_simulation")

    def test_memory_scope_service_prevents_cross_branch_memory_leakage(self) -> None:
        from aidream.life_services import InterventionService, LifeTreeService, MemoryScopeService
        from aidream.services import MemoryService

        version = self._create_version()
        tree_service = LifeTreeService(self.database_url)
        tree = tree_service.create_tree({"version_id": version["version_id"]})
        root_branch = tree_service.list_branches(tree["tree_id"])[0]
        root_middle = tree_service.list_nodes(root_branch["branch_id"])[1]
        fork = InterventionService(self.database_url).create_intervention(
            root_middle["node_id"],
            {"intervention_type": "interest", "prompt": "中学加入乐队"},
        )
        fork_branch_id = fork["branch"]["branch_id"]
        fork_node_id = fork["first_node_id"]
        memory = MemoryService(self.database_url)
        index = memory.ensure_index(version["version_id"], "conversation_context", "同步上下文")
        memory.create_memory_item(
            {
                "version_id": version["version_id"],
                "memory_index_id": index["memory_index_id"],
                "category": "conversation_context",
                "topic": "乐队",
                "content": "中学加入乐队后开始固定练琴。",
                "scope_type": "node",
                "scope_type": "node",
                "tree_id": tree["tree_id"],
                "branch_id": fork_branch_id,
                "node_id": fork_node_id,
            }
        )

        scoped = MemoryScopeService(self.database_url).retrieve_visible(
            version["version_id"],
            "练琴 乐队",
            tree["tree_id"],
            fork_branch_id,
            fork_node_id,
            top_k=5,
        )
        root_visible = MemoryScopeService(self.database_url).retrieve_visible(
            version["version_id"],
            "练琴 乐队",
            tree["tree_id"],
            root_branch["branch_id"],
            root_middle["node_id"],
            top_k=5,
        )

        legacy_visible = memory.retrieve(version["version_id"], "练琴 乐队", top_k=5)

        self.assertEqual(len(scoped), 1)
        self.assertEqual(scoped[0]["scope_type"], "node")
        self.assertEqual(root_visible, [])
        self.assertEqual(legacy_visible, [])

    def test_node_chat_memory_does_not_leak_to_later_node_on_same_branch(self) -> None:
        from aidream.life_services import LifeTreeService, MemoryScopeService
        from aidream.services import MemoryService

        version = self._create_version()
        trees = LifeTreeService(self.database_url)
        tree = trees.create_tree({"version_id": version["version_id"]})
        branch = trees.list_branches(tree["tree_id"])[0]
        middle, high = trees.list_nodes(branch["branch_id"])[1:3]
        memory = MemoryService(self.database_url)
        index = memory.ensure_index(version["version_id"], "conversation_context", "sync context")
        memory.create_memory_item(
            {
                "version_id": version["version_id"],
                "memory_index_id": index["memory_index_id"],
                "category": "conversation_context",
                "topic": "private chat",
                "content": "The user told this life node they like blue.",
                "scope_type": "node",
                "tree_id": tree["tree_id"],
                "branch_id": branch["branch_id"],
                "node_id": middle["node_id"],
            }
        )
        memory.create_memory_item(
            {
                "version_id": version["version_id"],
                "memory_index_id": index["memory_index_id"],
                "category": "conversation_context",
                "topic": "branch chat",
                "content": "Branch-level conversation memory mentions blue but must not leak into node chat.",
                "scope_type": "branch",
                "tree_id": tree["tree_id"],
                "branch_id": branch["branch_id"],
                "node_id": "",
            }
        )

        same_node = MemoryScopeService(self.database_url).retrieve_visible(
            version["version_id"], "blue", tree["tree_id"], branch["branch_id"], middle["node_id"]
        )
        later_node = MemoryScopeService(self.database_url).retrieve_visible(
            version["version_id"], "blue", tree["tree_id"], branch["branch_id"], high["node_id"]
        )

        self.assertEqual(len(same_node), 1)
        self.assertEqual(later_node, [])

    def test_only_main_branch_work_node_can_be_training_source(self) -> None:
        from aidream.life_services import InterventionService, LifeTrainingGuardService, LifeTreeService
        from aidream.services import ServiceError

        version = self._create_version()
        trees = LifeTreeService(self.database_url)
        tree = trees.create_tree({"version_id": version["version_id"]})
        root = trees.list_branches(tree["tree_id"])[0]
        root_nodes = trees.list_nodes(root["branch_id"])
        work_node = root_nodes[-1]
        middle = root_nodes[1]
        fork = InterventionService(self.database_url).create_intervention(
            middle["node_id"],
            {"intervention_type": "music", "prompt": "middle school starts music practice"},
        )

        allowed = LifeTrainingGuardService(self.database_url).assert_trainable_node(work_node["node_id"])
        self.assertEqual(allowed["node_id"], work_node["node_id"])

        with self.assertRaises(ServiceError) as err:
            LifeTrainingGuardService(self.database_url).assert_trainable_node(fork["first_node_id"])
        self.assertEqual(err.exception.code, "life_node_not_trainable")

    def test_knowledge_pack_binding_filters_by_branch_and_age(self) -> None:
        from aidream.knowledge_services import KnowledgePackService, KnowledgeRetrievalService
        from aidream.life_services import InterventionService, LifeTreeService

        version = self._create_version()
        tree_service = LifeTreeService(self.database_url)
        tree = tree_service.create_tree({"version_id": version["version_id"]})
        root_branch = tree_service.list_branches(tree["tree_id"])[0]
        middle_node = tree_service.list_nodes(root_branch["branch_id"])[1]
        fork = InterventionService(self.database_url).create_intervention(
            middle_node["node_id"],
            {"intervention_type": "music", "prompt": "中学开始学习音乐"},
        )

        packs = KnowledgePackService(self.database_url)
        pack = packs.create_pack(
            {
                "version_id": version["version_id"],
                "pack_key": "music_intro",
                "pack_type": "intervention",
                "display_name": "音乐启蒙包",
                "domain_key": "music",
                "risk_level": "low",
            }
        )
        packs.import_source(
            pack["pack_id"],
            {
                "title": "和弦基础",
                "content": "和弦是多个音同时发声形成的结构。",
                "available_from_age": 13,
            },
        )
        packs.publish_pack(pack["pack_id"])
        packs.bind_pack(
            {
                "tree_id": tree["tree_id"],
                "branch_id": fork["branch"]["branch_id"],
                "node_id": fork["first_node_id"],
                "pack_id": pack["pack_id"],
                "effect_type": "unlock",
            }
        )

        retrieval = KnowledgeRetrievalService(self.database_url)
        fork_result = retrieval.search(
            {
                "version_id": version["version_id"],
                "tree_id": tree["tree_id"],
                "branch_id": fork["branch"]["branch_id"],
                "node_id": fork["first_node_id"],
                "query": "和弦",
            }
        )
        root_result = retrieval.search(
            {
                "version_id": version["version_id"],
                "tree_id": tree["tree_id"],
                "branch_id": root_branch["branch_id"],
                "node_id": middle_node["node_id"],
                "query": "和弦",
            }
        )

        self.assertEqual(fork_result["chunk_ids"], [fork_result["chunks"][0]["chunk_id"]])
        self.assertEqual(fork_result["chunks"][0]["pack_id"], pack["pack_id"])
        self.assertEqual(root_result["chunks"], [])

    def test_knowledge_source_availability_respects_node_age(self) -> None:
        from aidream.knowledge_services import KnowledgePackService, KnowledgeRetrievalService
        from aidream.life_services import LifeTreeService

        version = self._create_version()
        tree_service = LifeTreeService(self.database_url)
        tree = tree_service.create_tree({"version_id": version["version_id"]})
        root_branch = tree_service.list_branches(tree["tree_id"])[0]
        nodes = tree_service.list_nodes(root_branch["branch_id"])
        middle_node = nodes[1]
        college_node = nodes[3]

        packs = KnowledgePackService(self.database_url)
        pack = packs.create_pack(
            {
                "version_id": version["version_id"],
                "pack_key": "advanced_music",
                "pack_type": "professional_domain",
                "display_name": "Advanced Music",
                "domain_key": "music",
                "risk_level": "low",
            }
        )
        packs.import_source(
            pack["pack_id"],
            {
                "title": "Advanced Harmony",
                "content": "Neuroplasticity shapes advanced harmonic analysis practice.",
                "available_from_age": 19,
            },
        )
        packs.publish_pack(pack["pack_id"])
        packs.bind_pack(
            {
                "tree_id": tree["tree_id"],
                "pack_id": pack["pack_id"],
                "effect_type": "unlock",
            }
        )

        retrieval = KnowledgeRetrievalService(self.database_url)
        too_early = retrieval.search(
            {
                "version_id": version["version_id"],
                "tree_id": tree["tree_id"],
                "branch_id": root_branch["branch_id"],
                "node_id": middle_node["node_id"],
                "query": "neuroplasticity",
            }
        )
        unlocked = retrieval.search(
            {
                "version_id": version["version_id"],
                "tree_id": tree["tree_id"],
                "branch_id": root_branch["branch_id"],
                "node_id": college_node["node_id"],
                "query": "neuroplasticity",
            }
        )

        self.assertEqual(too_early["chunks"], [])
        self.assertEqual(unlocked["chunk_ids"], [unlocked["chunks"][0]["chunk_id"]])
        self.assertEqual(unlocked["chunks"][0]["available_from_age"], 19)

    def test_published_pack_auto_unlocks_from_life_event_and_filters_mastery(self) -> None:
        from aidream.knowledge_services import KnowledgePackService, KnowledgeRetrievalService, KnowledgeUnlockService
        from aidream.life_services import LifeEventService, LifeTreeService

        version = self._create_version()
        trees = LifeTreeService(self.database_url)
        tree = trees.create_tree({"version_id": version["version_id"]})
        root = trees.list_branches(tree["tree_id"])[0]
        middle = trees.list_nodes(root["branch_id"])[1]
        packs = KnowledgePackService(self.database_url)
        pack = packs.create_pack(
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
        packs.publish_pack(pack["pack_id"])
        packs.import_source(
            pack["pack_id"],
            {
                "title": "Music Basics",
                "content": "Rhythm organizes musical time.\nCounterpoint coordinates independent melodies.",
                "chunks": [
                    {"content": "Rhythm organizes musical time.", "required_mastery_tier": 25},
                    {"content": "Counterpoint coordinates independent melodies.", "required_mastery_tier": 75},
                ],
            },
        )
        LifeEventService(self.database_url).create_event(
            middle["node_id"],
            {
                "title": "Started instrument practice",
                "detail": "Weekly piano practice after school.",
                "event_type": "instrument_training",
                "confirm_destructive": True,
            },
        )
        unlock = KnowledgeUnlockService(self.database_url, allow_test_fallback=True).refresh_node_unlocks(
            middle["node_id"]
        )
        result = KnowledgeRetrievalService(self.database_url).search(
            {
                "version_id": version["version_id"],
                "tree_id": tree["tree_id"],
                "branch_id": root["branch_id"],
                "node_id": middle["node_id"],
                "query": "music counterpoint rhythm",
            }
        )

        self.assertEqual(unlock["bindings"][0]["binding_source"], "auto_unlock")
        self.assertEqual(unlock["bindings"][0]["mastery_tier"], 50)
        self.assertEqual([chunk["required_mastery_tier"] for chunk in result["chunks"]], [25])

    def test_knowledge_mastery_prompt_loads_unlock_and_mastery_skill_content(self) -> None:
        from aidream.knowledge_services import KnowledgeUnlockService
        from aidream.life_services import LifeTreeService

        version = self._create_version()
        trees = LifeTreeService(self.database_url)
        tree = trees.create_tree({"version_id": version["version_id"]})
        root = trees.list_branches(tree["tree_id"])[0]
        middle = trees.list_nodes(root["branch_id"])[1]
        capture = CapturingModelClient(dumps({"mastery_tier": 50, "mastery_reason": "持续练习但未达到专业训练。"}))

        with patch("aidream.knowledge_services.ModelProviderService.active_client", return_value=capture):
            result = KnowledgeUnlockService(self.database_url)._judge_mastery(
                middle,
                [
                    {
                        "title": "每周练琴",
                        "summary": "固定练习",
                        "detail": "每周练习钢琴，但没有比赛或专业训练。",
                        "event_type": "instrument_training",
                    }
                ],
                {
                    "pack_key": "music_intro",
                    "domain_key": "music",
                    "risk_level": "low",
                    "manifest": {"allowed_scope": ["basic_music"]},
                },
            )

        request_text = dumps(capture.messages)
        self.assertEqual(result["mastery_tier"], 50)
        self.assertIn("knowledge-pack-unlock", request_text)
        self.assertIn("knowledge-mastery-evaluation", request_text)
        self.assertIn("知识包只定义可用知识范围，不改写人生经历", request_text)

    def test_high_risk_template_requires_boundary_policy_before_publish(self) -> None:
        from aidream.knowledge_services import KnowledgePackService
        from aidream.services import ServiceError

        version = self._create_version()
        packs = KnowledgePackService(self.database_url)
        pack = packs.create_pack(
            {
                "version_id": version["version_id"],
                "pack_key": "medicine_basic",
                "pack_type": "professional_domain",
                "display_name": "Medicine Basics",
                "domain_key": "medicine",
                "risk_level": "high",
                "template_id": "medicine",
                "manifest": {"allowed_scope": ["basic_concepts"]},
            }
        )

        with self.assertRaises(ServiceError) as err:
            packs.publish_pack(pack["pack_id"])
        self.assertEqual(err.exception.code, "knowledge_boundary_required")

    def test_agent_chat_uses_life_state_branch_memory_and_knowledge_trace(self) -> None:
        from aidream.knowledge_services import KnowledgePackService
        from aidream.life_services import InterventionService, LifeTreeService
        from aidream.model_client import LocalStubModelClient
        from aidream.services import AgentService, ConversationService, MemoryService
        from aidream.utils import dumps

        version = self._create_version()
        tree_service = LifeTreeService(self.database_url)
        tree = tree_service.create_tree({"version_id": version["version_id"]})
        root_branch = tree_service.list_branches(tree["tree_id"])[0]
        middle_node = tree_service.list_nodes(root_branch["branch_id"])[1]
        fork = InterventionService(self.database_url).create_intervention(
            middle_node["node_id"],
            {"intervention_type": "music", "prompt": "中学开始学习音乐"},
        )
        branch_id = fork["branch"]["branch_id"]
        node_id = fork["first_node_id"]

        memory = MemoryService(self.database_url)
        index = memory.ensure_index(version["version_id"], "conversation_context", "同步上下文")
        memory_item = memory.create_memory_item(
            {
                "version_id": version["version_id"],
                "memory_index_id": index["memory_index_id"],
                "category": "conversation_context",
                "topic": "音乐分支",
                "content": "中学音乐分支开始固定练习和弦。",
                "scope_type": "node",
                "tree_id": tree["tree_id"],
                "branch_id": branch_id,
                "node_id": node_id,
            }
        )

        packs = KnowledgePackService(self.database_url)
        pack = packs.create_pack(
            {
                "version_id": version["version_id"],
                "pack_key": "music_intro",
                "pack_type": "intervention",
                "display_name": "音乐启蒙包",
                "domain_key": "music",
                "risk_level": "low",
            }
        )
        packs.import_source(
            pack["pack_id"],
            {
                "title": "和弦基础",
                "content": "和弦是多个音同时发声形成的结构。",
                "available_from_age": 13,
            },
        )
        packs.publish_pack(pack["pack_id"])
        packs.bind_pack(
            {
                "tree_id": tree["tree_id"],
                "branch_id": branch_id,
                "node_id": node_id,
                "pack_id": pack["pack_id"],
                "effect_type": "unlock",
            }
        )

        result = AgentService(self.database_url, LocalStubModelClient()).chat(
            {
                "version_id": version["version_id"],
                "channel": "test_console",
                "user_input": "和弦是什么？",
                "sync_context": False,
                "tree_id": tree["tree_id"],
                "branch_id": branch_id,
                "node_id": node_id,
            }
        )

        self.assertEqual(result["life_context"]["branch_id"], branch_id)
        self.assertEqual(result["life_context"]["node_id"], node_id)
        self.assertEqual(result["retrieved_memory_ids"], [memory_item["memory_id"]])
        self.assertEqual(len(result["retrieved_knowledge_ids"]), 1)
        self.assertTrue(result["knowledge_query_id"].startswith("kquery_"))

        with connect(self.database_url) as conn:
            knowledge_query = conn.execute(
                "SELECT query_text, retrieved_chunk_ids FROM knowledge_query_log WHERE query_log_id = ?",
                (result["knowledge_query_id"],),
            ).fetchone()

        self.assertIsNotNone(knowledge_query)
        self.assertEqual(knowledge_query["query_text"], "和弦是什么？")

        trace = ConversationService(self.database_url).trace(result["conversation_id"])
        trace_response = trace["model_traces"][0]["response_json"]
        request_text = dumps(trace["model_traces"][0]["request_json"])
        self.assertEqual(trace_response["explanation"]["life_context"]["node_id"], node_id)
        self.assertEqual(len(trace_response["explanation"]["retrieved_knowledge"]), 1)
        self.assertIn("当前人生节点", request_text)
        self.assertIn("和弦是多个音同时发声形成的结构", request_text)

    def test_life_context_chat_prompt_loads_node_memory_and_rag_skill_content(self) -> None:
        from aidream.model_client import LocalStubModelClient
        from aidream.services import AgentService

        version = self._create_version()
        messages = AgentService(self.database_url, LocalStubModelClient())._build_messages(
            version,
            "和弦是什么？",
            [],
            SafetyDecision(domain="general", risk_level="low", answer_mode="direct_answer", reason="test"),
            life_context={
                "tree_id": "tree_1",
                "branch_id": "branch_1",
                "node_id": "node_1",
                "age_label": "中学",
                "age_years": 13,
                "stage_key": "middle_school",
                "milestone_name": "兴趣与同伴关系变化",
                "identity_threads": ["中学开始系统学习音乐"],
            },
            retrieved_knowledge=[
                {
                    "pack_name": "音乐启蒙包",
                    "pack_key": "music_intro",
                    "domain_key": "music",
                    "content": "和弦是多个音同时发声形成的结构。",
                }
            ],
        )

        request_text = dumps(messages)
        self.assertIn("ai-dream-generation-orchestrator", request_text)
        self.assertIn("life-node-chat-context", request_text)
        self.assertIn("node-chat-memory-condensation", request_text)
        self.assertIn("scoped-rag-evidence-composition", request_text)
        self.assertNotIn("node-dialogue-context", request_text)
        self.assertIn("当前节点只能使用祖先节点、当前节点、当前分支已发生事件和当前可见知识", request_text)

    def test_agent_chat_without_life_context_keeps_legacy_prompt_and_trace(self) -> None:
        from aidream.model_client import LocalStubModelClient
        from aidream.services import AgentService, ConversationService
        from aidream.utils import dumps

        version = self._create_version()

        result = AgentService(self.database_url, LocalStubModelClient()).chat(
            {
                "version_id": version["version_id"],
                "channel": "test_console",
                "user_input": "hello",
                "sync_context": False,
            }
        )

        trace = ConversationService(self.database_url).trace(result["conversation_id"])
        request_text = dumps(trace["model_traces"][0]["request_json"])
        explanation = trace["model_traces"][0]["response_json"]["explanation"]
        labels = [item["label"] for item in explanation["source_lineage"]]

        self.assertNotIn("当前人生节点", request_text)
        self.assertNotIn("当前节点可用知识", request_text)
        self.assertNotIn("当前人生节点", labels)
        self.assertNotIn("命中知识", labels)
        self.assertNotIn("ai-dream-generation-orchestrator", request_text)
        self.assertNotIn("node-chat-memory-condensation", request_text)
        self.assertNotIn("scoped-rag-evidence-composition", request_text)
        self.assertNotIn("life-stage-simulation", request_text)

    def test_agent_chat_rejects_partial_life_context_before_writing_conversation(self) -> None:
        from aidream.model_client import LocalStubModelClient
        from aidream.services import AgentService, ServiceError

        version = self._create_version()

        with self.assertRaises(ServiceError) as ctx:
            AgentService(self.database_url, LocalStubModelClient()).chat(
                {
                    "version_id": version["version_id"],
                    "channel": "test_console",
                    "user_input": "hello",
                    "tree_id": "tree_1",
                }
            )

        self.assertEqual(ctx.exception.code, "incomplete_life_context")
        with connect(self.database_url) as conn:
            conversation_count = conn.execute("SELECT COUNT(*) FROM conversation_record").fetchone()[0]
            message_count = conn.execute("SELECT COUNT(*) FROM conversation_message").fetchone()[0]
        self.assertEqual(conversation_count, 0)
        self.assertEqual(message_count, 0)

    def test_agent_chat_rejects_invalid_life_context_before_writing_conversation(self) -> None:
        from aidream.life_services import LifeTreeService
        from aidream.model_client import LocalStubModelClient
        from aidream.services import AgentService, ServiceError

        version = self._create_version()
        tree = LifeTreeService(self.database_url).create_tree({"version_id": version["version_id"]})
        agent = AgentService(self.database_url, LocalStubModelClient())

        with self.assertRaises(ServiceError) as ctx:
            agent.chat(
                {
                    "version_id": version["version_id"],
                    "channel": "test_console",
                    "user_input": "这个节点不存在，不应该落库",
                    "sync_context": True,
                    "tree_id": tree["tree_id"],
                    "branch_id": tree["root_branch_id"],
                    "node_id": "node_missing",
                }
            )

        self.assertEqual(ctx.exception.code, "life_node_not_found")
        with connect(self.database_url) as conn:
            conversation_count = conn.execute("SELECT COUNT(*) FROM conversation_record").fetchone()[0]
            message_count = conn.execute("SELECT COUNT(*) FROM conversation_message").fetchone()[0]
            memory_count = conn.execute("SELECT COUNT(*) FROM memory_item WHERE category = 'conversation_context'").fetchone()[0]
        self.assertEqual(conversation_count, 0)
        self.assertEqual(message_count, 0)
        self.assertEqual(memory_count, 0)

    def test_node_conversation_cannot_continue_in_another_life_node(self) -> None:
        from aidream.life_services import LifeTreeService
        from aidream.model_client import LocalStubModelClient
        from aidream.services import AgentService, ConversationService, ServiceError

        version = self._create_version()
        trees = LifeTreeService(self.database_url)
        tree = trees.create_tree({"version_id": version["version_id"]})
        root = trees.list_branches(tree["tree_id"])[0]
        child, middle = trees.list_nodes(root["branch_id"])[:2]
        agent = AgentService(self.database_url, LocalStubModelClient())

        first = agent.chat(
            {
                "version_id": version["version_id"],
                "channel": "test_console",
                "user_input": "这个节点记住我在童年学画画",
                "sync_context": False,
                "tree_id": tree["tree_id"],
                "branch_id": root["branch_id"],
                "node_id": child["node_id"],
            }
        )

        continued = agent.chat(
            {
                "version_id": version["version_id"],
                "channel": "test_console",
                "conversation_id": first["conversation_id"],
                "user_input": "继续刚才的话题",
                "sync_context": False,
                "tree_id": tree["tree_id"],
                "branch_id": root["branch_id"],
                "node_id": child["node_id"],
            }
        )
        self.assertEqual(continued["conversation_id"], first["conversation_id"])
        self.assertEqual(len(ConversationService(self.database_url).trace(first["conversation_id"])["messages"]), 4)

        with self.assertRaises(ServiceError) as err:
            agent.chat(
                {
                    "version_id": version["version_id"],
                    "channel": "test_console",
                    "conversation_id": first["conversation_id"],
                    "user_input": "把童年的聊天带到中学节点",
                    "sync_context": False,
                    "tree_id": tree["tree_id"],
                    "branch_id": root["branch_id"],
                    "node_id": middle["node_id"],
                }
            )
        self.assertEqual(err.exception.code, "conversation_life_context_mismatch")
        self.assertEqual(len(ConversationService(self.database_url).trace(first["conversation_id"])["messages"]), 4)


    def test_knowledge_gap_service_records_branch_node_gap(self) -> None:
        from aidream.knowledge_services import KnowledgeGapService
        from aidream.life_services import LifeTreeService

        version = self._create_version()
        tree_service = LifeTreeService(self.database_url)
        tree = tree_service.create_tree({"version_id": version["version_id"]})
        branch = tree_service.list_branches(tree["tree_id"])[0]
        node = tree_service.list_nodes(branch["branch_id"])[1]

        gap = KnowledgeGapService(self.database_url).create_gap(
            {
                "version_id": version["version_id"],
                "tree_id": tree["tree_id"],
                "branch_id": branch["branch_id"],
                "node_id": node["node_id"],
                "gap_scope": "knowledge",
                "title": "Missing music basics",
                "content": "The node needs basic harmony knowledge before answering music questions.",
                "why_it_matters": "The music branch should grow from staged domain knowledge.",
                "recommended_action": "Import a music introduction pack.",
                "source_ref": "test:manual",
            }
        )
        gaps = KnowledgeGapService(self.database_url).list_gaps(version["version_id"])

        self.assertEqual(gap["status"], "open")
        self.assertEqual(gaps[0]["node_id"], node["node_id"])
        self.assertEqual(gaps[0]["title"], "Missing music basics")

    def test_vector_store_defaults_to_keyword_retrieval_without_qdrant(self) -> None:
        from aidream.knowledge_services import KnowledgePackService, KnowledgeRetrievalService
        from aidream.life_services import LifeTreeService
        from aidream.vector_store import KeywordVectorStore, build_vector_store

        self.assertIsInstance(build_vector_store(""), KeywordVectorStore)

        version = self._create_version()
        tree_service = LifeTreeService(self.database_url)
        tree = tree_service.create_tree({"version_id": version["version_id"]})
        branch = tree_service.list_branches(tree["tree_id"])[0]
        node = tree_service.list_nodes(branch["branch_id"])[1]
        packs = KnowledgePackService(self.database_url)
        pack = packs.create_pack(
            {
                "version_id": version["version_id"],
                "pack_key": "music_intro",
                "pack_type": "intervention",
                "display_name": "Music Intro",
                "domain_key": "music",
                "risk_level": "low",
            }
        )
        packs.import_source(
            pack["pack_id"],
            {
                "title": "Harmony",
                "content": "Harmony means multiple notes sounding together.",
                "available_from_age": 13,
            },
        )
        packs.publish_pack(pack["pack_id"])
        packs.bind_pack({"tree_id": tree["tree_id"], "pack_id": pack["pack_id"]})

        result = KnowledgeRetrievalService(self.database_url).search(
            {
                "version_id": version["version_id"],
                "tree_id": tree["tree_id"],
                "branch_id": branch["branch_id"],
                "node_id": node["node_id"],
                "query": "harmony",
            }
        )

        self.assertEqual(result["retrieval_mode"], "keyword")
        self.assertEqual(len(result["chunks"]), 1)

    def test_qdrant_points_include_scope_payload_after_import_when_embedding_exists(self) -> None:
        from aidream.knowledge_services import KnowledgePackService

        class FakeVectorStore:
            def __init__(self) -> None:
                self.points = []

            def upsert(self, collection, points):
                self.points.extend(points)

            def search(self, collection, vector, filters, limit):
                return []

        version = self._create_version()
        fake = FakeVectorStore()
        packs = KnowledgePackService(self.database_url, vector_store=fake)
        pack = packs.create_pack(
            {
                "version_id": version["version_id"],
                "pack_key": "music_intro_vectors",
                "pack_type": "intervention",
                "display_name": "Music Intro Vectors",
                "domain_key": "music",
                "risk_level": "low",
            }
        )
        packs.publish_pack(pack["pack_id"])
        packs.import_source(
            pack["pack_id"],
            {
                "title": "Rhythm",
                "content": "Rhythm organizes musical time.",
                "chunks": [
                    {
                        "content": "Rhythm organizes musical time.",
                        "embedding": [0.1, 0.2, 0.3],
                        "required_mastery_tier": 25,
                    }
                ],
            },
        )

        payload = fake.points[0]["payload"]
        self.assertEqual(payload["version_id"], version["version_id"])
        self.assertEqual(payload["pack_id"], pack["pack_id"])
        self.assertEqual(payload["domain_key"], "music")
        self.assertIn("required_mastery_tier", payload)
        self.assertIn("boundary_rule_hash", payload)

    def test_import_without_embedding_skips_qdrant_upsert_and_keeps_keyword_fallback(self) -> None:
        from aidream.knowledge_services import KnowledgePackService

        class FakeVectorStore:
            def __init__(self) -> None:
                self.points = []

            def upsert(self, collection, points):
                self.points.extend(points)

            def search(self, collection, vector, filters, limit):
                return []

        version = self._create_version()
        fake = FakeVectorStore()
        packs = KnowledgePackService(self.database_url, vector_store=fake)
        pack = packs.create_pack(
            {
                "version_id": version["version_id"],
                "pack_key": "music_keyword_only",
                "pack_type": "intervention",
                "display_name": "Music Keyword",
                "domain_key": "music",
                "risk_level": "low",
            }
        )
        packs.publish_pack(pack["pack_id"])
        packs.import_source(pack["pack_id"], {"title": "Rhythm", "content": "Rhythm organizes musical time."})

        self.assertEqual(fake.points, [])

    def test_web_imports_v13_route_services(self) -> None:
        import inspect

        import aidream.web as web

        self.assertTrue(hasattr(web, "LifeTreeService"))
        self.assertTrue(hasattr(web, "InterventionService"))
        self.assertTrue(hasattr(web, "MemoryScopeService"))
        self.assertTrue(hasattr(web, "KnowledgePackService"))
        self.assertTrue(hasattr(web, "KnowledgeSourceService"))
        self.assertTrue(hasattr(web, "KnowledgeRetrievalService"))
        self.assertTrue(hasattr(web, "KnowledgeGapService"))

        handler_source = inspect.getsource(web.create_handler)
        self.assertIn("/api/life/trees", handler_source)
        self.assertIn("/api/knowledge/packs", handler_source)
        self.assertIn("list_sources", handler_source)
        self.assertIn("/api/knowledge/gaps", handler_source)
        self.assertIn("/api/knowledge/search", handler_source)


if __name__ == "__main__":
    unittest.main()
