from __future__ import annotations

import inspect
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from aidream.database import connect, initialize_database
from aidream.services import ServiceError


class CapabilitySourceExplorationTest(unittest.TestCase):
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
            {
                "version_id": "v_capability",
                "version_no": "V-capability",
                "version_name": "Capability source test",
            }
        )
        versions.activate(version["version_id"])
        return version

    def _create_tree(self) -> tuple[dict, dict, dict]:
        from aidream.life_services import LifeTreeService

        version = self._create_version()
        trees = LifeTreeService(self.database_url)
        tree = trees.create_tree({"version_id": version["version_id"], "life_seed": {"name": "test life"}})
        root_branch = trees.list_branches(tree["tree_id"])[0]
        college_node = [node for node in trees.list_nodes(root_branch["branch_id"]) if node["stage_key"] == "college"][0]
        return tree, root_branch, college_node

    def _create_branch(self, branch_role: str = "dream_simulation") -> tuple[dict, dict, dict, dict]:
        from aidream.life_services import InterventionService, LifeTreeService

        tree, root_branch, college_node = self._create_tree()
        result = InterventionService(self.database_url).create_intervention(
            college_node["node_id"],
            {
                "intervention_type": "dream",
                "prompt": "大学选择金融专业",
                "branch_name": "finance dream branch",
                "branch_role": branch_role,
            },
        )
        trees = LifeTreeService(self.database_url)
        branch = result["branch"]
        node = trees.list_nodes(branch["branch_id"])[0]
        return tree, root_branch, branch, node

    def test_schema_has_capability_source_tables(self) -> None:
        with connect(self.database_url) as conn:
            tables = {
                row["name"]
                for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
            }

        for table in {
            "capability_exploration_task",
            "capability_source_candidate",
            "capability_application",
        }:
            self.assertIn(table, tables)

    def test_main_branch_cannot_start_capability_exploration(self) -> None:
        from aidream.capability_services import CapabilitySourceService

        tree, root_branch, college_node = self._create_tree()
        service = CapabilitySourceService(self.database_url)

        with self.assertRaises(ServiceError) as err:
            service.create_task(
                {
                    "version_id": tree["version_id"],
                    "tree_id": tree["tree_id"],
                    "branch_id": root_branch["branch_id"],
                    "node_id": college_node["node_id"],
                    "trigger_source": "dream_node",
                    "trigger_text": "大学选择金融专业",
                }
            )

        self.assertEqual(err.exception.code, "capability_source_main_branch_forbidden")

    def test_finance_dream_trigger_creates_finance_task_and_external_candidates(self) -> None:
        from aidream.capability_services import CapabilitySourceService

        tree, _root_branch, branch, node = self._create_branch("dream_simulation")
        service = CapabilitySourceService(self.database_url)

        created = service.create_task(
            {
                "version_id": tree["version_id"],
                "tree_id": tree["tree_id"],
                "branch_id": branch["branch_id"],
                "node_id": node["node_id"],
                "trigger_source": "dream_node",
                "trigger_text": "梦里我大学选择金融专业，后来做量化投资",
            }
        )
        explored = service.explore_task(created["task"]["task_id"])

        self.assertEqual(explored["task"]["direction_key"], "finance")
        self.assertEqual(explored["task"]["status"], "ready")
        platforms = {candidate["platform"] for candidate in explored["candidates"]}
        self.assertIn("wiki", platforms)
        self.assertIn("paper", platforms)
        self.assertIn("huggingface", platforms)
        self.assertTrue(
            any(
                candidate["source_kind"] in {"wiki", "paper", "material"}
                and candidate["download_status"] == "full_text_downloaded"
                and candidate["source_url"]
                for candidate in explored["candidates"]
            )
        )
        self.assertTrue(
            any(
                candidate["source_kind"] == "model"
                and candidate["download_status"] == "metadata_only"
                and candidate["source_url"]
                for candidate in explored["candidates"]
            )
        )

    def test_dream_handoff_creates_simulation_branch_and_finance_candidates(self) -> None:
        from aidream.capability_services import CapabilitySourceService

        tree, root_branch, college_node = self._create_tree()
        service = CapabilitySourceService(self.database_url)

        result = service.create_from_dream(
            {
                "version_id": tree["version_id"],
                "tree_id": tree["tree_id"],
                "node_id": college_node["node_id"],
                "branch_id": root_branch["branch_id"],
                "trigger_source": "dream_run",
                "trigger_ref": "run_finance",
                "trigger_text": "梦里我大学选择金融专业，后来做量化投资。",
            }
        )

        self.assertEqual(result["target"]["branch_role"], "dream_simulation")
        self.assertTrue(result["target"]["created_branch"])
        self.assertNotEqual(result["target"]["branch_id"], root_branch["branch_id"])
        self.assertEqual(result["task"]["direction_key"], "finance")
        self.assertEqual(result["task"]["branch_id"], result["target"]["branch_id"])
        self.assertEqual(result["task"]["node_id"], result["target"]["node_id"])
        self.assertEqual(result["task"]["status"], "ready")
        self.assertGreaterEqual(len(result["candidates"]), 3)
        with connect(self.database_url) as conn:
            root = conn.execute(
                "SELECT branch_role FROM life_branch WHERE branch_id = ?",
                (root_branch["branch_id"],),
            ).fetchone()
            root_bindings = conn.execute(
                "SELECT * FROM knowledge_pack_binding WHERE branch_id = ?",
                (root_branch["branch_id"],),
            ).fetchall()
        self.assertEqual(root["branch_role"], "main")
        self.assertEqual(len(root_bindings), 0)

    def test_dream_handoff_uses_college_source_for_university_direction(self) -> None:
        from aidream.capability_services import CapabilitySourceService
        from aidream.life_services import LifeTreeService

        tree, root_branch, college_node = self._create_tree()
        trees = LifeTreeService(self.database_url)
        childhood_node = [node for node in trees.list_nodes(root_branch["branch_id"]) if node["stage_key"] == "childhood"][0]
        service = CapabilitySourceService(self.database_url)

        result = service.create_from_dream(
            {
                "version_id": tree["version_id"],
                "tree_id": tree["tree_id"],
                "node_id": childhood_node["node_id"],
                "branch_id": root_branch["branch_id"],
                "trigger_source": "dream_run",
                "trigger_ref": "run_college_source",
                "trigger_text": "梦里我大学选择金融专业，后来做量化投资。",
            }
        )
        target_node = trees.get_node(result["target"]["node_id"])

        self.assertEqual(result["target"]["source_node_id"], college_node["node_id"])
        self.assertEqual(target_node["stage_key"], "college")

    def test_dream_handoff_reuses_selected_non_main_branch(self) -> None:
        from aidream.capability_services import CapabilitySourceService

        tree, _root_branch, branch, node = self._create_branch("dream_simulation")
        service = CapabilitySourceService(self.database_url)
        with connect(self.database_url) as conn:
            before_count = conn.execute("SELECT COUNT(*) FROM life_branch").fetchone()[0]

        result = service.create_from_dream(
            {
                "version_id": tree["version_id"],
                "tree_id": tree["tree_id"],
                "branch_id": branch["branch_id"],
                "node_id": node["node_id"],
                "branch_role": "dream_simulation",
                "trigger_source": "dream_run",
                "trigger_ref": "run_existing_branch",
                "trigger_text": "大学选择金融专业",
            }
        )

        with connect(self.database_url) as conn:
            after_count = conn.execute("SELECT COUNT(*) FROM life_branch").fetchone()[0]
        self.assertEqual(before_count, after_count)
        self.assertFalse(result["target"]["created_branch"])
        self.assertEqual(result["target"]["branch_id"], branch["branch_id"])
        self.assertEqual(result["target"]["node_id"], node["node_id"])
        self.assertEqual(result["task"]["direction_key"], "finance")

    def test_one_click_apply_binds_material_to_simulation_branch_only(self) -> None:
        from aidream.capability_services import CapabilitySourceService

        tree, root_branch, branch, node = self._create_branch("dream_simulation")
        service = CapabilitySourceService(self.database_url)
        created = service.create_task(
            {
                "version_id": tree["version_id"],
                "tree_id": tree["tree_id"],
                "branch_id": branch["branch_id"],
                "node_id": node["node_id"],
                "trigger_source": "dream_node",
                "trigger_text": "大学选择金融专业，想训练金融分析能力",
            }
        )
        explored = service.explore_task(created["task"]["task_id"])
        material = next(candidate for candidate in explored["candidates"] if candidate["source_kind"] in {"wiki", "paper", "material"})

        applied = service.apply_candidates(
            created["task"]["task_id"],
            {"candidate_ids": [material["candidate_id"]], "apply_mode": "one_click"},
        )

        self.assertEqual(applied["task"]["status"], "applied")
        self.assertEqual(len(applied["applied"]), 3)
        self.assertEqual(applied["failed"], [])
        with connect(self.database_url) as conn:
            branch_bindings = conn.execute(
                "SELECT * FROM knowledge_pack_binding WHERE branch_id = ?",
                (branch["branch_id"],),
            ).fetchall()
            main_bindings = conn.execute(
                "SELECT * FROM knowledge_pack_binding WHERE branch_id = ?",
                (root_branch["branch_id"],),
            ).fetchall()
            sources = conn.execute("SELECT * FROM knowledge_source WHERE source_type = 'capability_source'").fetchall()

        self.assertEqual(len(branch_bindings), 1)
        self.assertEqual(len(main_bindings), 0)
        self.assertEqual(len(sources), 1)

    def test_formal_direction_copy_resets_candidate_check_status(self) -> None:
        from aidream.capability_services import CapabilitySourceService
        from aidream.life_services import InterventionService, LifeTreeService

        tree, root_branch, branch, node = self._create_branch("dream_simulation")
        service = CapabilitySourceService(self.database_url)
        created = service.create_task(
            {
                "version_id": tree["version_id"],
                "tree_id": tree["tree_id"],
                "branch_id": branch["branch_id"],
                "node_id": node["node_id"],
                "trigger_source": "dream_node",
                "trigger_text": "大学选择金融专业，后来进入投行",
            }
        )
        service.explore_task(created["task"]["task_id"])
        directed_result = InterventionService(self.database_url).create_intervention(
            node["node_id"],
            {
                "intervention_type": "directed_growth",
                "prompt": "正式金融成长方向",
                "branch_name": "finance directed branch",
                "branch_role": "directed_growth",
            },
        )
        target_branch = directed_result["branch"]
        target_node = LifeTreeService(self.database_url).list_nodes(target_branch["branch_id"])[0]

        copied = service.copy_task_to_branch(
            created["task"]["task_id"],
            {"target_branch_id": target_branch["branch_id"], "target_node_id": target_node["node_id"]},
        )

        self.assertEqual(copied["task"]["branch_id"], target_branch["branch_id"])
        self.assertEqual(copied["task"]["branch_role"], "directed_growth")
        self.assertGreater(len(copied["candidates"]), 0)
        self.assertTrue(all(candidate["check_status"] == "pending" for candidate in copied["candidates"]))
        self.assertTrue(all(candidate["apply_status"] == "pending" for candidate in copied["candidates"]))
        with connect(self.database_url) as conn:
            applications = conn.execute(
                "SELECT * FROM capability_application WHERE branch_id = ?",
                (target_branch["branch_id"],),
            ).fetchall()
            root_applications = conn.execute(
                "SELECT * FROM capability_application WHERE branch_id = ?",
                (root_branch["branch_id"],),
            ).fetchall()
        self.assertEqual(len(applications), 0)
        self.assertEqual(len(root_applications), 0)

    def test_web_routes_include_capability_source_endpoints(self) -> None:
        from aidream import web

        handler_source = inspect.getsource(web.create_handler)
        self.assertIn("/api/capability/explorations", handler_source)
        self.assertIn("/api/capability/explorations/from-dream", handler_source)
        self.assertIn("/api/capability/explorations/([^/]+)/explore", handler_source)
        self.assertIn("/api/capability/explorations/([^/]+)/apply", handler_source)
        self.assertIn("/api/capability/explorations/([^/]+)/copy-to-branch", handler_source)


if __name__ == "__main__":
    unittest.main()
