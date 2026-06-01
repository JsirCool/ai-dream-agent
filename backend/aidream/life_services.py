from __future__ import annotations

from typing import Any

from .database import connect, row_to_dict, rows_to_dicts
from .safety import SafetyDecision
from .services import ModelProviderService, ServiceError, VersionService, _tokens
from .skill_content import SkillContentService
from .utils import checksum_json, dumps, loads, new_id, now_iso


DEFAULT_LIFE_NODES = [
    {
        "stage_key": "childhood",
        "age_years": 6,
        "age_label": "幼年",
        "milestone_name": "基础性格形成",
    },
    {
        "stage_key": "middle_school",
        "age_years": 13,
        "age_label": "中学",
        "milestone_name": "兴趣与同伴关系变化",
    },
    {
        "stage_key": "high_school",
        "age_years": 16,
        "age_label": "高中",
        "milestone_name": "方向选择压力",
    },
    {
        "stage_key": "college",
        "age_years": 19,
        "age_label": "大学",
        "milestone_name": "专业与身份探索",
    },
    {
        "stage_key": "early_career",
        "age_years": 23,
        "age_label": "初入职场",
        "milestone_name": "工作路径启动",
    },
]

BRANCH_ROLE_MAIN = "main"
BRANCH_ROLE_DREAM_SIMULATION = "dream_simulation"
BRANCH_ROLE_DIRECTED_GROWTH = "directed_growth"
BRANCH_ROLE_LEGACY_SIMULATION = "simulation"


def normalize_branch_role(role: str) -> str:
    value = str(role or "").strip()
    if value == BRANCH_ROLE_LEGACY_SIMULATION:
        return BRANCH_ROLE_DREAM_SIMULATION
    if value in {BRANCH_ROLE_MAIN, BRANCH_ROLE_DREAM_SIMULATION, BRANCH_ROLE_DIRECTED_GROWTH}:
        return value
    return value


def display_branch_role(role: str) -> str:
    normalized = normalize_branch_role(role)
    if normalized == BRANCH_ROLE_MAIN:
        return "主分支"
    if normalized == BRANCH_ROLE_DIRECTED_GROWTH:
        return "定向成长分支"
    if normalized == BRANCH_ROLE_DREAM_SIMULATION:
        return "梦境模拟分支"
    return "模拟分支"


class LifeTreeService:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def create_tree(self, payload: dict[str, Any]) -> dict[str, Any]:
        version_id = str(payload.get("version_id", "")).strip()
        if not version_id:
            raise ServiceError(400, "missing_version_id", "缺少 version_id")
        VersionService(self.database_url).get_version(version_id)
        tree_id = new_id("tree")
        branch_id = new_id("branch")
        now = now_iso()
        life_seed = payload.get("life_seed") if isinstance(payload.get("life_seed"), dict) else {}
        with connect(self.database_url) as conn:
            conn.execute(
                """
                INSERT INTO life_tree (
                  tree_id, version_id, persona_profile_id, root_branch_id,
                  life_seed_json, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'active', ?, ?)
                """,
                (
                    tree_id,
                    version_id,
                    str(payload.get("persona_profile_id", "")),
                    branch_id,
                    dumps(life_seed),
                    now,
                    now,
                ),
            )
            conn.execute(
                """
                INSERT INTO life_branch (
                  branch_id, tree_id, parent_branch_id, fork_node_id,
                  branch_key, branch_name, fork_reason, branch_depth,
                  branch_role, is_trainable, status, created_at, updated_at
                ) VALUES (?, ?, '', '', 'root', '默认人生线', '初始根分支', 0, 'main', 1, 'active', ?, ?)
                """,
                (branch_id, tree_id, now, now),
            )
            for node_order, seed_node in enumerate(DEFAULT_LIFE_NODES):
                node_id = new_id("node")
                snapshot_id = new_id("state")
                conn.execute(
                    """
                    INSERT INTO life_node (
                      node_id, tree_id, branch_id, node_order, age_years,
                      age_label, stage_key, milestone_name,
                      node_type, stage_biography,
                      life_state_snapshot_id, knowledge_state_snapshot_id,
                      future_status, layout_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'stage', ?, ?, '', 'complete', '{}', ?, ?)
                    """,
                    (
                        node_id,
                        tree_id,
                        branch_id,
                        node_order,
                        seed_node["age_years"],
                        seed_node["age_label"],
                        seed_node["stage_key"],
                        seed_node["milestone_name"],
                        f"{seed_node['age_label']}阶段：{seed_node['milestone_name']}",
                        snapshot_id,
                        now,
                        now,
                    ),
                )
                state_payload = {
                    "traits": {"seed": True},
                    "goals": [],
                    "relationships": {},
                    "habits": [],
                    "skills": {},
                    "resources": {},
                    "emotion": {},
                    "identity_threads": [seed_node["milestone_name"]],
                    "node_id": node_id,
                    "stage_key": seed_node["stage_key"],
                }
                conn.execute(
                    """
                    INSERT INTO life_state_snapshot (
                      snapshot_id, tree_id, branch_id, node_id, traits_json,
                      goals_json, relationships_json, habits_json, skills_json,
                      resources_json, emotion_json, identity_threads_json,
                      inherited_from_node_id, state_revision, compile_hash, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', 1, ?, ?)
                    """,
                    (
                        snapshot_id,
                        tree_id,
                        branch_id,
                        node_id,
                        dumps(state_payload["traits"]),
                        dumps(state_payload["goals"]),
                        dumps(state_payload["relationships"]),
                        dumps(state_payload["habits"]),
                        dumps(state_payload["skills"]),
                        dumps(state_payload["resources"]),
                        dumps(state_payload["emotion"]),
                        dumps(state_payload["identity_threads"]),
                        checksum_json(state_payload),
                        now,
                    ),
                )
            conn.commit()
        return self.get_tree(tree_id)

    def list_trees(self, version_id: str) -> list[dict[str, Any]]:
        with connect(self.database_url) as conn:
            rows = conn.execute(
                "SELECT * FROM life_tree WHERE version_id = ? ORDER BY created_at ASC",
                (version_id,),
            ).fetchall()
        return [self._decode_tree(row) for row in rows_to_dicts(rows)]

    def get_tree(self, tree_id: str) -> dict[str, Any]:
        with connect(self.database_url) as conn:
            row = conn.execute("SELECT * FROM life_tree WHERE tree_id = ?", (tree_id,)).fetchone()
        tree = row_to_dict(row)
        if not tree:
            raise ServiceError(404, "life_tree_not_found", "人生树不存在")
        return self._decode_tree(tree)

    def list_branches(self, tree_id: str) -> list[dict[str, Any]]:
        with connect(self.database_url) as conn:
            rows = conn.execute(
                """
                SELECT * FROM life_branch
                WHERE tree_id = ?
                ORDER BY branch_depth ASC, created_at ASC
                """,
                (tree_id,),
            ).fetchall()
        return rows_to_dicts(rows)

    def list_nodes(self, branch_id: str) -> list[dict[str, Any]]:
        with connect(self.database_url) as conn:
            rows = conn.execute(
                "SELECT * FROM life_node WHERE branch_id = ? ORDER BY node_order ASC",
                (branch_id,),
            ).fetchall()
        return [self._decode_node(row) for row in rows_to_dicts(rows)]

    def get_node(self, node_id: str) -> dict[str, Any]:
        with connect(self.database_url) as conn:
            row = conn.execute("SELECT * FROM life_node WHERE node_id = ?", (node_id,)).fetchone()
        node = row_to_dict(row)
        if not node:
            raise ServiceError(404, "life_node_not_found", "人生节点不存在")
        return self._decode_node(node)

    def get_state_view(self, node_id: str) -> dict[str, Any]:
        node = self.get_node(node_id)
        with connect(self.database_url) as conn:
            row = conn.execute(
                "SELECT * FROM life_state_snapshot WHERE snapshot_id = ?",
                (node["life_state_snapshot_id"],),
            ).fetchone()
        snapshot = row_to_dict(row)
        if not snapshot:
            raise ServiceError(404, "life_state_not_found", "节点状态快照不存在")
        snapshot["traits"] = loads(snapshot.pop("traits_json"), {})
        snapshot["goals"] = loads(snapshot.pop("goals_json"), [])
        snapshot["relationships"] = loads(snapshot.pop("relationships_json"), {})
        snapshot["habits"] = loads(snapshot.pop("habits_json"), [])
        snapshot["skills"] = loads(snapshot.pop("skills_json"), {})
        snapshot["resources"] = loads(snapshot.pop("resources_json"), {})
        snapshot["emotion"] = loads(snapshot.pop("emotion_json"), {})
        snapshot["identity_threads"] = loads(snapshot.pop("identity_threads_json"), [])
        return {"node": node, "snapshot": snapshot}

    def _decode_tree(self, tree: dict[str, Any]) -> dict[str, Any]:
        tree["life_seed"] = loads(tree.pop("life_seed_json"), {})
        return tree

    def _decode_node(self, node: dict[str, Any]) -> dict[str, Any]:
        node["layout_json"] = loads(node.get("layout_json") or "{}", {})
        return node


class FuturePruningService:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def prune_after_node(self, conn: Any, node: dict[str, Any]) -> None:
        future_nodes = rows_to_dicts(
            conn.execute(
                """
                SELECT node_id FROM life_node
                WHERE branch_id = ? AND node_order > ?
                ORDER BY node_order ASC
                """,
                (node["branch_id"], node["node_order"]),
            ).fetchall()
        )
        future_node_ids = [row["node_id"] for row in future_nodes]
        descendant_branch_ids, descendant_node_ids = self._descendant_branch_and_node_ids(conn, future_node_ids)
        pruned_node_ids = [*future_node_ids, *descendant_node_ids]
        for pruned_node_id in pruned_node_ids:
            conn.execute("DELETE FROM memory_item WHERE node_id = ?", (pruned_node_id,))
            conn.execute("DELETE FROM life_event WHERE node_id = ?", (pruned_node_id,))
            conn.execute("DELETE FROM knowledge_pack_binding WHERE node_id = ?", (pruned_node_id,))
            conn.execute("DELETE FROM knowledge_state_snapshot WHERE node_id = ?", (pruned_node_id,))
            conn.execute("DELETE FROM life_state_snapshot WHERE node_id = ?", (pruned_node_id,))
            conn.execute("DELETE FROM knowledge_query_log WHERE node_id = ?", (pruned_node_id,))
        for branch_id in descendant_branch_ids:
            conn.execute("DELETE FROM life_branch WHERE branch_id = ?", (branch_id,))
        for future_node_id in future_node_ids:
            conn.execute("DELETE FROM life_node WHERE node_id = ?", (future_node_id,))
        conn.execute(
            "UPDATE life_node SET future_status = ?, updated_at = ? WHERE node_id = ?",
            ("needs_simulation", now_iso(), node["node_id"]),
        )
        conn.execute(
            "UPDATE life_branch SET status = ?, updated_at = ? WHERE branch_id = ?",
            ("needs_simulation", now_iso(), node["branch_id"]),
        )

    def _descendant_branch_and_node_ids(self, conn: Any, future_node_ids: list[str]) -> tuple[list[str], list[str]]:
        pending = list(future_node_ids)
        branch_ids: list[str] = []
        node_ids: list[str] = []
        while pending:
            node_id = pending.pop()
            rows = rows_to_dicts(
                conn.execute("SELECT branch_id FROM life_branch WHERE fork_node_id = ?", (node_id,)).fetchall()
            )
            for row in rows:
                branch_id = row["branch_id"]
                if branch_id in branch_ids:
                    continue
                branch_ids.append(branch_id)
                child_nodes = rows_to_dicts(
                    conn.execute("SELECT node_id FROM life_node WHERE branch_id = ?", (branch_id,)).fetchall()
                )
                child_node_ids = [child["node_id"] for child in child_nodes]
                node_ids.extend(child_node_ids)
                pending.extend(child_node_ids)
        return branch_ids, node_ids


class LifeNodeService:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def update_layout(self, node_id: str, layout: dict[str, Any]) -> dict[str, Any]:
        allowed = {
            "x": float(layout.get("x", 0)),
            "y": float(layout.get("y", 0)),
        }
        now = now_iso()
        with connect(self.database_url) as conn:
            result = conn.execute(
                "UPDATE life_node SET layout_json = ?, updated_at = ? WHERE node_id = ?",
                (dumps(allowed), now, node_id),
            )
            if result.rowcount == 0:
                raise ServiceError(404, "life_node_not_found", "人生节点不存在")
            conn.commit()
        return LifeTreeService(self.database_url).get_node(node_id)

    def update_life_fact(self, node_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("confirm_destructive") is not True:
            raise ServiceError(
                400,
                "destructive_edit_confirmation_required",
                "修改人生事实会清空后续未来，必须显式确认",
            )
        node = LifeTreeService(self.database_url).get_node(node_id)
        biography = str(payload.get("stage_biography", node.get("stage_biography", ""))).strip()
        now = now_iso()
        with connect(self.database_url) as conn:
            conn.execute(
                "UPDATE life_node SET stage_biography = ?, updated_at = ? WHERE node_id = ?",
                (biography, now, node_id),
            )
            FuturePruningService(self.database_url).prune_after_node(conn, node)
            conn.commit()
        return LifeTreeService(self.database_url).get_node(node_id)


class LifeTrainingGuardService:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def assert_trainable_node(self, node_id: str) -> dict[str, Any]:
        node = LifeTreeService(self.database_url).get_node(node_id)
        with connect(self.database_url) as conn:
            branch = row_to_dict(
                conn.execute("SELECT * FROM life_branch WHERE branch_id = ?", (node["branch_id"],)).fetchone()
            )
            max_order = conn.execute(
                "SELECT MAX(node_order) AS max_order FROM life_node WHERE branch_id = ?",
                (node["branch_id"],),
            ).fetchone()["max_order"]
        if not branch or branch.get("branch_role") != "main" or int(branch.get("is_trainable") or 0) != 1:
            raise ServiceError(409, "life_node_not_trainable", "只有主分支可以作为训练来源")
        if (
            node.get("stage_key") != "early_career"
            or int(node.get("node_order") or -1) != int(max_order)
            or node.get("future_status") != "complete"
        ):
            raise ServiceError(409, "life_node_not_trainable", "只有主分支最终工作节点可以作为当前训练人设")
        return node


class LifeEventService:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def create_event(self, node_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        self._require_destructive_confirmation(payload)
        node = LifeTreeService(self.database_url).get_node(node_id)
        event_id = new_id("event")
        now = now_iso()
        impact = payload.get("impact") if isinstance(payload.get("impact"), dict) else {}
        skill_delta = payload.get("skill_delta") if isinstance(payload.get("skill_delta"), dict) else {}
        with connect(self.database_url) as conn:
            max_order = conn.execute(
                "SELECT COALESCE(MAX(event_order), -1) AS max_order FROM life_event WHERE node_id = ?",
                (node_id,),
            ).fetchone()["max_order"]
            conn.execute(
                """
                INSERT INTO life_event (
                  event_id, tree_id, branch_id, node_id, event_order, age_years,
                  title, summary, detail, event_type, source_type, source_ref,
                  impact_json, skill_delta_json, is_intervention, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    node["tree_id"],
                    node["branch_id"],
                    node_id,
                    int(max_order) + 1,
                    int(node.get("age_years") or 0),
                    str(payload.get("title", "")).strip(),
                    str(payload.get("summary", "")).strip(),
                    str(payload.get("detail", "")).strip(),
                    str(payload.get("event_type", "life")).strip() or "life",
                    str(payload.get("source_type", "user")).strip() or "user",
                    str(payload.get("source_ref", "")).strip(),
                    dumps(impact),
                    dumps(skill_delta),
                    1 if payload.get("is_intervention") else 0,
                    now,
                    now,
                ),
            )
            FuturePruningService(self.database_url).prune_after_node(conn, node)
            conn.commit()
        return self.get_event(event_id)

    def update_event(self, event_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        self._require_destructive_confirmation(payload)
        event = self.get_event(event_id)
        node = LifeTreeService(self.database_url).get_node(event["node_id"])
        impact = payload.get("impact") if isinstance(payload.get("impact"), dict) else event.get("impact", {})
        skill_delta = payload.get("skill_delta") if isinstance(payload.get("skill_delta"), dict) else event.get("skill_delta", {})
        now = now_iso()
        with connect(self.database_url) as conn:
            conn.execute(
                """
                UPDATE life_event
                SET title = ?, summary = ?, detail = ?, event_type = ?,
                    source_type = ?, source_ref = ?, impact_json = ?,
                    skill_delta_json = ?, updated_at = ?
                WHERE event_id = ?
                """,
                (
                    str(payload.get("title", event["title"])).strip(),
                    str(payload.get("summary", event["summary"])).strip(),
                    str(payload.get("detail", event["detail"])).strip(),
                    str(payload.get("event_type", event["event_type"])).strip() or "life",
                    str(payload.get("source_type", event["source_type"])).strip() or "user",
                    str(payload.get("source_ref", event["source_ref"])).strip(),
                    dumps(impact),
                    dumps(skill_delta),
                    now,
                    event_id,
                ),
            )
            FuturePruningService(self.database_url).prune_after_node(conn, node)
            conn.commit()
        return self.get_event(event_id)

    def delete_event(self, event_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        self._require_destructive_confirmation(payload)
        event = self.get_event(event_id)
        node = LifeTreeService(self.database_url).get_node(event["node_id"])
        with connect(self.database_url) as conn:
            conn.execute("DELETE FROM life_event WHERE event_id = ?", (event_id,))
            FuturePruningService(self.database_url).prune_after_node(conn, node)
            conn.commit()
        return {"deleted": True, "event_id": event_id}

    def list_events(self, node_id: str) -> list[dict[str, Any]]:
        with connect(self.database_url) as conn:
            rows = conn.execute(
                "SELECT * FROM life_event WHERE node_id = ? ORDER BY event_order ASC",
                (node_id,),
            ).fetchall()
        return [self._decode_event(row) for row in rows_to_dicts(rows)]

    def get_event(self, event_id: str) -> dict[str, Any]:
        with connect(self.database_url) as conn:
            row = conn.execute("SELECT * FROM life_event WHERE event_id = ?", (event_id,)).fetchone()
        event = row_to_dict(row)
        if not event:
            raise ServiceError(404, "life_event_not_found", "人生事件不存在")
        return self._decode_event(event)

    def _decode_event(self, event: dict[str, Any]) -> dict[str, Any]:
        event["impact"] = loads(event.pop("impact_json"), {})
        event["skill_delta"] = loads(event.pop("skill_delta_json"), {})
        return event

    def _require_destructive_confirmation(self, payload: dict[str, Any]) -> None:
        if payload.get("confirm_destructive") is not True:
            raise ServiceError(400, "destructive_edit_confirmation_required", "修改人生经历会清空后续未来，必须显式确认")


class LifeSimulationService:
    def __init__(self, database_url: str, allow_test_fallback: bool = False) -> None:
        self.database_url = database_url
        self.allow_test_fallback = allow_test_fallback

    def simulate_next(
        self,
        node_id: str,
        payload: dict[str, Any] | None = None,
        require_active_provider: bool = False,
    ) -> dict[str, Any]:
        payload = payload or {}
        node = LifeTreeService(self.database_url).get_node(node_id)
        self._prepare_future_overwrite(node, payload)
        seed = self._next_seed(node)
        if not seed:
            raise ServiceError(409, "life_simulation_already_complete", "当前分支已经模拟到工作阶段")
        branch = self._get_branch(node["branch_id"])
        stage_payload = self._generate_stage_payload(
            branch,
            node,
            seed,
            require_active_provider,
            self._generation_note(payload),
        )
        return self._create_generated_node(branch, node, seed, stage_payload, is_final=seed["stage_key"] == "early_career")

    def simulate_to_work(
        self,
        node_id: str,
        payload: dict[str, Any] | None = None,
        require_active_provider: bool = False,
    ) -> dict[str, Any]:
        payload = payload or {}
        start = LifeTreeService(self.database_url).get_node(node_id)
        self._prepare_future_overwrite(start, payload)
        branch = self._get_branch(start["branch_id"])
        current = self._branch_tail(branch["branch_id"], int(start["node_order"]))
        created: list[dict[str, Any]] = []
        generation_note = self._generation_note(payload)
        while True:
            seed = self._next_seed(current)
            if not seed:
                break
            is_final = seed["stage_key"] == "early_career"
            stage_payload = self._generate_stage_payload(branch, current, seed, require_active_provider, generation_note)
            current = self._create_generated_node(branch, current, seed, stage_payload, is_final=is_final)
            created.append(current)
            if is_final:
                break
        if created and created[-1]["stage_key"] == "early_career":
            with connect(self.database_url) as conn:
                conn.execute(
                    "UPDATE life_branch SET status = ?, updated_at = ? WHERE branch_id = ?",
                    ("active", now_iso(), branch["branch_id"]),
                )
                conn.commit()
        return {
            "branch_id": branch["branch_id"],
            "last_node_id": created[-1]["node_id"] if created else start["node_id"],
            "created_count": len(created),
            "nodes": created,
        }

    def _prepare_future_overwrite(self, node: dict[str, Any], payload: dict[str, Any]) -> None:
        with connect(self.database_url) as conn:
            future_count = conn.execute(
                """
                SELECT COUNT(*) FROM life_node
                WHERE branch_id = ? AND node_order > ?
                """,
                (node["branch_id"], node["node_order"]),
            ).fetchone()[0]
            if not future_count:
                return
            if payload.get("confirm_destructive") is not True:
                raise ServiceError(
                    400,
                    "destructive_simulation_confirmation_required",
                    "生成未来会清空当前节点之后的已有未来，请先确认覆盖。",
                )
            FuturePruningService(self.database_url).prune_after_node(conn, node)
            conn.commit()

    def _generation_note(self, payload: dict[str, Any]) -> str:
        return str(payload.get("generation_note") or payload.get("extra_instruction") or "").strip()[:600]

    def _generate_stage_payload(
        self,
        branch: dict[str, Any],
        previous_node: dict[str, Any],
        seed: dict[str, Any],
        require_active_provider: bool,
        generation_note: str = "",
    ) -> dict[str, Any]:
        client = ModelProviderService(self.database_url).active_client()
        if not client:
            if require_active_provider or not self.allow_test_fallback:
                raise ServiceError(400, "active_provider_required", "请先配置并启用云端模型")
            return self._deterministic_stage_payload(branch, previous_node, seed, generation_note)
        skill_contexts = [
            skill.to_prompt_dict()
            for skill in SkillContentService().load_many(
                ["life_stage_simulation", "life_event_expansion"]
            )
        ]
        result = client.complete(
            [
                {
                    "role": "system",
                    "content": (
                        "你是人生树模拟器。优先遵守 user 消息中的 life_stage_simulation "
                        "和 life_event_expansion Skill。只输出 JSON，不要输出 Markdown。"
                    ),
                },
                {
                    "role": "user",
                    "content": dumps(
                        {
                            "task": "simulate_life_stage",
                            "skill_contexts": skill_contexts,
                            "branch": {
                                "branch_name": branch.get("branch_name", ""),
                                "fork_reason": branch.get("fork_reason", ""),
                            },
                            "previous_node": {
                                "age_years": previous_node.get("age_years"),
                                "stage_key": previous_node.get("stage_key"),
                                "stage_biography": previous_node.get("stage_biography", ""),
                            },
                            "target_stage": seed,
                            "generation_note": generation_note,
                            "generation_rules": [
                                "只根据当前分支已经发生的经历和干预推演下一阶段。",
                                "不要引用目标阶段之后才可能发生的未来知识或经历。",
                                "如果有 generation_note，把它作为本次模拟的临时方向约束。",
                                "阶段小传说明这一时期的大方向，events 必须展开成可查看、可编辑、可追溯的具体经历。",
                                "每条事件都要解释人物、场景、原因、过程、结果和长期影响，不能只写抽象标签。",
                            ],
                            "output_contract": {
                                "stage_biography": "string",
                                "events": [
                                    {
                                        "title": "string",
                                        "summary": "string",
                                        "detail": "string",
                                        "event_type": "life",
                                        "impact": {"identity": [], "relationships": [], "skills": []},
                                        "skill_delta": {},
                                    }
                                ],
                                "state_delta": {
                                    "traits": {},
                                    "goals": [],
                                    "relationships": {},
                                    "skills": {},
                                    "identity_threads": [],
                                },
                            },
                        }
                    ),
                },
            ],
            SafetyDecision(domain="general", risk_level="low", answer_mode="direct_answer", reason="life_simulation"),
        )
        try:
            payload = loads(result.content, {})
        except Exception as exc:
            raise ServiceError(502, "life_simulation_invalid_model_output", "人生模拟模型输出不是合法 JSON") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("stage_biography"), str):
            raise ServiceError(502, "life_simulation_invalid_model_output", "人生模拟模型输出缺少阶段小传")
        if not isinstance(payload.get("events"), list) or not payload["events"]:
            raise ServiceError(502, "life_simulation_invalid_model_output", "人生模拟模型输出缺少阶段事件")
        return payload

    def _deterministic_stage_payload(
        self, branch: dict[str, Any], previous_node: dict[str, Any], seed: dict[str, Any]
    ) -> dict[str, Any]:
        fork_reason = str(branch.get("fork_reason") or "既有经历")
        biography = (
            f"{seed['age_label']}阶段延续了“{fork_reason}”的影响，"
            f"在{seed['milestone_name']}中形成新的选择和能力变化。"
        )
        return {
            "stage_biography": biography,
            "events": [
                {
                    "title": f"{seed['age_label']} / {seed['milestone_name']}",
                    "summary": f"围绕{fork_reason}继续发展。",
                    "detail": f"从{previous_node.get('age_label', '')}阶段开始的经历，影响了{seed['age_label']}阶段的方向。",
                    "event_type": "life",
                    "impact": {"identity": [fork_reason], "relationships": [], "skills": []},
                    "skill_delta": {},
                }
            ],
            "state_delta": {
                "traits": {},
                "goals": [],
                "relationships": {},
                "skills": {},
                "identity_threads": [fork_reason],
            },
        }

    def _deterministic_stage_payload(
        self,
        branch: dict[str, Any],
        previous_node: dict[str, Any],
        seed: dict[str, Any],
        generation_note: str = "",
    ) -> dict[str, Any]:
        fork_reason = str(branch.get("fork_reason") or "已有经历")
        note_line = f"本次生成补充说明：{generation_note}。" if generation_note else ""
        biography = (
            f"{seed['age_label']}阶段延续了“{fork_reason}”的影响，"
            f"在{seed['milestone_name']}中形成新的选择和能力变化。"
            f"{note_line}"
        )
        return {
            "stage_biography": biography,
            "events": [
                {
                    "title": f"{seed['age_label']} / {seed['milestone_name']}",
                    "summary": f"围绕{fork_reason}继续发展。",
                    "detail": f"从{previous_node.get('age_label', '')}阶段开始的经历，影响了{seed['age_label']}阶段的方向。{note_line}",
                    "event_type": "life",
                    "impact": {"identity": [fork_reason], "relationships": [], "skills": []},
                    "skill_delta": {},
                }
            ],
            "state_delta": {
                "traits": {},
                "goals": [],
                "relationships": {},
                "skills": {},
                "identity_threads": [fork_reason, *([generation_note] if generation_note else [])],
            },
        }

    def _create_generated_node(
        self,
        branch: dict[str, Any],
        previous_node: dict[str, Any],
        seed: dict[str, Any],
        payload: dict[str, Any],
        is_final: bool,
    ) -> dict[str, Any]:
        node_id = new_id("node")
        snapshot_id = new_id("state")
        now = now_iso()
        future_status = "complete" if is_final else "needs_simulation"
        state_delta = payload.get("state_delta") if isinstance(payload.get("state_delta"), dict) else {}
        identity_threads = state_delta.get("identity_threads") if isinstance(state_delta.get("identity_threads"), list) else []
        with connect(self.database_url) as conn:
            conn.execute(
                """
                INSERT INTO life_node (
                  node_id, tree_id, branch_id, node_order, age_years,
                  age_label, stage_key, milestone_name, node_type,
                  stage_biography, life_state_snapshot_id,
                  knowledge_state_snapshot_id, future_status, layout_json,
                  created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'stage', ?, ?, '', ?, '{}', ?, ?)
                """,
                (
                    node_id,
                    branch["tree_id"],
                    branch["branch_id"],
                    int(previous_node["node_order"]) + 1,
                    seed["age_years"],
                    seed["age_label"],
                    seed["stage_key"],
                    seed["milestone_name"],
                    str(payload["stage_biography"]),
                    snapshot_id,
                    future_status,
                    now,
                    now,
                ),
            )
            snapshot_payload = {
                "source_node_id": previous_node["node_id"],
                "stage_key": seed["stage_key"],
                "state_delta": state_delta,
                "identity_threads": identity_threads,
            }
            conn.execute(
                """
                INSERT INTO life_state_snapshot (
                  snapshot_id, tree_id, branch_id, node_id, traits_json,
                  goals_json, relationships_json, habits_json, skills_json,
                  resources_json, emotion_json, identity_threads_json,
                  inherited_from_node_id, state_revision, compile_hash, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, '[]', ?, '{}', '{}', ?, ?, 1, ?, ?)
                """,
                (
                    snapshot_id,
                    branch["tree_id"],
                    branch["branch_id"],
                    node_id,
                    dumps(state_delta.get("traits") if isinstance(state_delta.get("traits"), dict) else {}),
                    dumps(state_delta.get("goals") if isinstance(state_delta.get("goals"), list) else []),
                    dumps(state_delta.get("relationships") if isinstance(state_delta.get("relationships"), dict) else {}),
                    dumps(state_delta.get("skills") if isinstance(state_delta.get("skills"), dict) else {}),
                    dumps(identity_threads),
                    previous_node["node_id"],
                    checksum_json(snapshot_payload),
                    now,
                ),
            )
            for index, event in enumerate(payload.get("events", [])):
                if not isinstance(event, dict):
                    continue
                conn.execute(
                    """
                    INSERT INTO life_event (
                      event_id, tree_id, branch_id, node_id, event_order, age_years,
                      title, summary, detail, event_type, source_type, source_ref,
                      impact_json, skill_delta_json, is_intervention, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ai', '', ?, ?, 0, ?, ?)
                    """,
                    (
                        new_id("event"),
                        branch["tree_id"],
                        branch["branch_id"],
                        node_id,
                        index,
                        seed["age_years"],
                        str(event.get("title") or seed["milestone_name"]),
                        str(event.get("summary") or ""),
                        str(event.get("detail") or ""),
                        str(event.get("event_type") or "life"),
                        dumps(event.get("impact") if isinstance(event.get("impact"), dict) else {}),
                        dumps(event.get("skill_delta") if isinstance(event.get("skill_delta"), dict) else {}),
                        now,
                        now,
                    ),
                )
            conn.commit()
        return LifeTreeService(self.database_url).get_node(node_id)

    def _get_branch(self, branch_id: str) -> dict[str, Any]:
        with connect(self.database_url) as conn:
            branch = row_to_dict(conn.execute("SELECT * FROM life_branch WHERE branch_id = ?", (branch_id,)).fetchone())
        if not branch:
            raise ServiceError(404, "life_branch_not_found", "分支不存在")
        return branch

    def _branch_tail(self, branch_id: str, min_order: int) -> dict[str, Any]:
        with connect(self.database_url) as conn:
            row = conn.execute(
                """
                SELECT * FROM life_node
                WHERE branch_id = ? AND node_order >= ?
                ORDER BY node_order DESC
                LIMIT 1
                """,
                (branch_id, min_order),
            ).fetchone()
        node = row_to_dict(row)
        if not node:
            raise ServiceError(404, "life_node_not_found", "人生节点不存在")
        return node

    def _next_seed(self, node: dict[str, Any]) -> dict[str, Any] | None:
        stage_keys = [seed["stage_key"] for seed in DEFAULT_LIFE_NODES]
        try:
            index = stage_keys.index(str(node.get("stage_key", "")))
        except ValueError:
            raise ServiceError(400, "unknown_life_stage", "未知人生阶段")
        next_index = index + 1
        if next_index >= len(DEFAULT_LIFE_NODES):
            return None
        return DEFAULT_LIFE_NODES[next_index]


class InterventionService:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def create_intervention(self, node_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        tree_service = LifeTreeService(self.database_url)
        fork_node = tree_service.get_node(node_id)
        intervention_type = str(payload.get("intervention_type", "")).strip()
        prompt = str(payload.get("prompt", "")).strip()
        if not intervention_type:
            raise ServiceError(400, "missing_intervention_type", "缺少干预类型")
        if not prompt:
            raise ServiceError(400, "missing_intervention_prompt", "缺少干预内容")

        now = now_iso()
        branch_id = new_id("branch")
        intervention_id = new_id("intervention")
        first_new_node_id = new_id("node")
        snapshot_id = new_id("state")
        requested_branch_role = normalize_branch_role(str(payload.get("branch_role", BRANCH_ROLE_DREAM_SIMULATION)))
        if requested_branch_role not in {BRANCH_ROLE_DREAM_SIMULATION, BRANCH_ROLE_DIRECTED_GROWTH}:
            requested_branch_role = BRANCH_ROLE_DREAM_SIMULATION

        with connect(self.database_url) as conn:
            parent_branch = row_to_dict(
                conn.execute(
                    "SELECT * FROM life_branch WHERE branch_id = ?",
                    (fork_node["branch_id"],),
                ).fetchone()
            )
            if not parent_branch:
                raise ServiceError(404, "life_branch_not_found", "分支不存在")
            sibling_count = conn.execute(
                "SELECT COUNT(*) FROM life_branch WHERE parent_branch_id = ?",
                (parent_branch["branch_id"],),
            ).fetchone()[0]
            branch_key = f"{parent_branch['branch_key']}_fork_{sibling_count + 1}"
            conn.execute(
                """
                INSERT INTO life_branch (
                  branch_id, tree_id, parent_branch_id, fork_node_id,
                  branch_key, branch_name, fork_reason, branch_depth,
                  branch_role, is_trainable, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 'needs_simulation', ?, ?)
                """,
                (
                    branch_id,
                    fork_node["tree_id"],
                    parent_branch["branch_id"],
                    fork_node["node_id"],
                    branch_key,
                    str(payload.get("branch_name") or f"{fork_node['age_label']}干预分支"),
                    prompt,
                    int(parent_branch["branch_depth"]) + 1,
                    requested_branch_role,
                    now,
                    now,
                ),
            )
            conn.execute(
                """
                INSERT INTO life_node (
                  node_id, tree_id, branch_id, node_order, age_years,
                  age_label, stage_key, milestone_name, node_type,
                  stage_biography, life_state_snapshot_id,
                  knowledge_state_snapshot_id, future_status, layout_json,
                  created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'intervention', ?, ?, '', 'needs_simulation', '{}', ?, ?)
                """,
                (
                    first_new_node_id,
                    fork_node["tree_id"],
                    branch_id,
                    fork_node["node_order"],
                    fork_node["age_years"],
                    fork_node["age_label"],
                    fork_node["stage_key"],
                    f"{fork_node['age_label']}干预：{prompt}",
                    f"用户在{fork_node['age_label']}阶段施加干预：{prompt}",
                    snapshot_id,
                    now,
                    now,
                ),
            )
            source_snapshot = row_to_dict(
                conn.execute(
                    "SELECT * FROM life_state_snapshot WHERE snapshot_id = ?",
                    (fork_node["life_state_snapshot_id"],),
                ).fetchone()
            )
            identity_threads = loads(source_snapshot["identity_threads_json"], []) if source_snapshot else []
            identity_threads = [*identity_threads, prompt]
            state_payload = {
                "source_snapshot_id": source_snapshot["snapshot_id"] if source_snapshot else "",
                "prompt": prompt,
                "node_id": first_new_node_id,
                "branch_id": branch_id,
                "identity_threads": identity_threads,
            }
            conn.execute(
                """
                INSERT INTO life_state_snapshot (
                  snapshot_id, tree_id, branch_id, node_id, traits_json,
                  goals_json, relationships_json, habits_json, skills_json,
                  resources_json, emotion_json, identity_threads_json,
                  inherited_from_node_id, state_revision, compile_hash, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (
                    snapshot_id,
                    fork_node["tree_id"],
                    branch_id,
                    first_new_node_id,
                    source_snapshot["traits_json"] if source_snapshot else "{}",
                    source_snapshot["goals_json"] if source_snapshot else "[]",
                    source_snapshot["relationships_json"] if source_snapshot else "{}",
                    source_snapshot["habits_json"] if source_snapshot else "[]",
                    source_snapshot["skills_json"] if source_snapshot else "{}",
                    source_snapshot["resources_json"] if source_snapshot else "{}",
                    source_snapshot["emotion_json"] if source_snapshot else "{}",
                    dumps(identity_threads),
                    fork_node["node_id"],
                    checksum_json(state_payload),
                    now,
                ),
            )
            conn.execute(
                """
                INSERT INTO life_intervention (
                  intervention_id, tree_id, branch_id, node_id, target_branch_id,
                  intervention_type, prompt, payload_json, effect_json, created_by, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    intervention_id,
                    fork_node["tree_id"],
                    fork_node["branch_id"],
                    fork_node["node_id"],
                    branch_id,
                    intervention_type,
                    prompt,
                    dumps(payload.get("payload") if isinstance(payload.get("payload"), dict) else {}),
                    dumps({"first_new_node_id": first_new_node_id}),
                    str(payload.get("created_by", "user")),
                    now,
                ),
            )
            conn.commit()

        with connect(self.database_url) as conn:
            branch = row_to_dict(conn.execute("SELECT * FROM life_branch WHERE branch_id = ?", (branch_id,)).fetchone())
            intervention = row_to_dict(
                conn.execute(
                    "SELECT * FROM life_intervention WHERE intervention_id = ?",
                    (intervention_id,),
                ).fetchone()
            )
        return {"branch": branch, "intervention": intervention, "first_node_id": first_new_node_id}


class MemoryScopeService:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def retrieve_visible(
        self,
        version_id: str,
        query: str,
        tree_id: str,
        branch_id: str,
        node_id: str,
        top_k: int = 6,
    ) -> list[dict[str, Any]]:
        query_tokens = _tokens(query)
        with connect(self.database_url) as conn:
            rows = rows_to_dicts(
                conn.execute(
                    """
                    SELECT * FROM memory_item
                    WHERE version_id = ?
                      AND status = 'active'
                      AND (
                        (scope_type = 'node' AND tree_id = ? AND branch_id = ? AND node_id = ?)
                        OR (scope_type = 'global' AND category <> 'conversation_context')
                      )
                    ORDER BY created_at ASC
                    """,
                    (version_id, tree_id, branch_id, node_id),
                ).fetchall()
            )

        scored: list[tuple[float, dict[str, Any]]] = []
        for item in rows:
            haystack = f"{item.get('topic', '')} {item.get('content', '')}".lower()
            score = sum(2.0 for token in query_tokens if token and token in haystack)
            if query and query.lower() in haystack:
                score += 4.0
            if item.get("scope_type") == "node":
                score += 1.0
            if score > 0:
                enriched = dict(item)
                enriched["score"] = round(score, 2)
                scored.append((score, enriched))

        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [item for _, item in scored[:top_k]]
