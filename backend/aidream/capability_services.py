from __future__ import annotations

import os
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any

from .database import connect, row_to_dict, rows_to_dicts
from .knowledge_services import KnowledgePackService
from .life_services import (
    BRANCH_ROLE_DIRECTED_GROWTH,
    BRANCH_ROLE_DREAM_SIMULATION,
    BRANCH_ROLE_MAIN,
    InterventionService,
    LifeTreeService,
    normalize_branch_role,
)
from .services import ServiceError, VersionService
from .utils import dumps, loads, new_id, now_iso


@dataclass
class CapabilityDirection:
    direction_key: str
    direction_label: str
    risk_level: str
    queries: list[str]


@dataclass
class CapabilityCandidateDraft:
    source_kind: str
    platform: str
    title: str
    source_url: str
    license_text: str
    risk_level: str
    summary: str
    content: str
    metadata: dict[str, Any]
    download_status: str
    check_status: str
    score: float = 0.0


FINANCE_KEYWORDS = {
    "金融",
    "金融专业",
    "投资",
    "量化",
    "股票",
    "银行",
    "证券",
    "基金",
    "会计",
    "风控",
    "finance",
    "portfolio",
    "risk management",
}


def detect_capability_direction(text: str) -> CapabilityDirection:
    haystack = str(text or "").lower()
    if any(keyword.lower() in haystack for keyword in FINANCE_KEYWORDS):
        return CapabilityDirection(
            direction_key="finance",
            direction_label="金融能力",
            risk_level="finance",
            queries=[
                "金融学 入门 原理",
                "投资组合 风险管理",
                "量化金融 数据分析",
                "finance portfolio risk model",
            ],
        )
    return CapabilityDirection(
        direction_key="general_learning",
        direction_label="通用学习能力",
        risk_level="medium",
        queries=["learning skill development"],
    )


class CapabilitySourceConnector:
    connector_name = "base"

    def search(self, direction: CapabilityDirection) -> list[CapabilityCandidateDraft]:
        raise NotImplementedError

    def _skip_network(self) -> bool:
        return os.getenv("USE_LLM_STUB", "").lower() in {"1", "true", "yes"}

    def _read_json(self, url: str, timeout: float = 1.5) -> Any:
        if self._skip_network():
            raise RuntimeError("network disabled for deterministic tests")
        request = urllib.request.Request(url, headers={"User-Agent": "ai-dream-agent/1.0"})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
        import json

        return json.loads(raw)


class WikiCapabilityConnector(CapabilitySourceConnector):
    connector_name = "wiki"

    def search(self, direction: CapabilityDirection) -> list[CapabilityCandidateDraft]:
        if direction.direction_key != "finance":
            return []
        try:
            data = self._read_json("https://en.wikipedia.org/api/rest_v1/page/summary/Finance")
            title = str(data.get("title") or "Finance")
            extract = str(data.get("extract") or "")
            if extract:
                return [
                    self._draft(
                        title=title,
                        summary=extract[:600],
                        content=extract,
                        source_url=str(data.get("content_urls", {}).get("desktop", {}).get("page") or "https://en.wikipedia.org/wiki/Finance"),
                        raw=data,
                    )
                ]
        except Exception:
            pass
        return [
            self._draft(
                title="Finance - Wikipedia",
                summary="A traceable encyclopedia starting point for finance, markets, assets, liabilities, investment, and risk.",
                content=(
                    "Finance studies how people, companies, and institutions manage money, assets, liabilities, "
                    "investment decisions, and risk over time. For a simulated finance-major branch, this source "
                    "anchors vocabulary such as capital, portfolio, valuation, market risk, and corporate finance."
                ),
                source_url="https://en.wikipedia.org/wiki/Finance",
                raw={"fallback": True},
            )
        ]

    def _draft(self, title: str, summary: str, content: str, source_url: str, raw: dict[str, Any]) -> CapabilityCandidateDraft:
        return CapabilityCandidateDraft(
            source_kind="wiki",
            platform="wiki",
            title=title,
            source_url=source_url,
            license_text="CC BY-SA compatible page summary",
            risk_level="finance",
            summary=summary,
            content=content,
            metadata={"connector_name": self.connector_name, "raw": raw},
            download_status="full_text_downloaded",
            check_status="checked",
            score=0.92,
        )


class PaperCapabilityConnector(CapabilitySourceConnector):
    connector_name = "paper"

    def search(self, direction: CapabilityDirection) -> list[CapabilityCandidateDraft]:
        if direction.direction_key != "finance":
            return []
        try:
            query = urllib.parse.quote("portfolio risk management finance")
            data = self._read_json(f"https://api.crossref.org/works?query={query}&rows=1")
            items = data.get("message", {}).get("items", [])
            if items:
                item = items[0]
                title = " ".join(item.get("title") or ["Portfolio risk management"])
                abstract = str(item.get("abstract") or "").strip()
                url = str(item.get("URL") or "")
                summary = abstract or "Crossref paper metadata for finance, portfolio, and risk management."
                return [
                    self._draft(
                        title=title,
                        summary=summary[:700],
                        content=summary,
                        source_url=url,
                        raw=item,
                    )
                ]
        except Exception:
            pass
        return [
            self._draft(
                title="Portfolio Selection and Risk Management",
                summary="A traceable paper-style candidate about portfolio construction, expected return, variance, and risk control.",
                content=(
                    "A finance growth branch needs source material about portfolio selection, diversification, "
                    "expected return, variance, drawdown, and risk management. This candidate points the branch "
                    "toward paper-backed concepts rather than a model-generated skill pack."
                ),
                source_url="https://doi.org/10.2307/2975974",
                raw={"fallback": True, "doi": "10.2307/2975974"},
            )
        ]

    def _draft(self, title: str, summary: str, content: str, source_url: str, raw: dict[str, Any]) -> CapabilityCandidateDraft:
        return CapabilityCandidateDraft(
            source_kind="paper",
            platform="paper",
            title=title,
            source_url=source_url,
            license_text="metadata or open abstract, review before reuse",
            risk_level="finance",
            summary=summary,
            content=content,
            metadata={"connector_name": self.connector_name, "raw": raw},
            download_status="full_text_downloaded",
            check_status="checked",
            score=0.86,
        )


class HuggingFaceCapabilityConnector(CapabilitySourceConnector):
    connector_name = "huggingface"

    def search(self, direction: CapabilityDirection) -> list[CapabilityCandidateDraft]:
        if direction.direction_key != "finance":
            return []
        try:
            query = urllib.parse.quote("financial sentiment")
            data = self._read_json(f"https://huggingface.co/api/models?search={query}&limit=1")
            if isinstance(data, list) and data:
                item = data[0]
                model_id = str(item.get("modelId") or item.get("id") or "finance-model")
                return [self._draft(model_id, f"https://huggingface.co/{model_id}", item)]
        except Exception:
            pass
        return [
            self._draft(
                "ProsusAI/finbert",
                "https://huggingface.co/ProsusAI/finbert",
                {"fallback": True, "modelId": "ProsusAI/finbert"},
            )
        ]

    def _draft(self, model_id: str, source_url: str, raw: dict[str, Any]) -> CapabilityCandidateDraft:
        return CapabilityCandidateDraft(
            source_kind="model",
            platform="huggingface",
            title=model_id,
            source_url=source_url,
            license_text=str(raw.get("license") or "check model card before use"),
            risk_level="finance",
            summary="Model repository metadata for finance-related language analysis. We store metadata only, not weights.",
            content="",
            metadata={"connector_name": self.connector_name, "raw": raw, "download_policy": "metadata_only"},
            download_status="metadata_only",
            check_status="checked",
            score=0.78,
        )


class ModelScopeCapabilityConnector(CapabilitySourceConnector):
    connector_name = "modelscope"

    def search(self, direction: CapabilityDirection) -> list[CapabilityCandidateDraft]:
        if direction.direction_key != "finance":
            return []
        return [
            CapabilityCandidateDraft(
                source_kind="model",
                platform="modelscope",
                title="ModelScope finance model search",
                source_url="https://modelscope.cn/models?name=finance",
                license_text="check model page before use",
                risk_level="finance",
                summary="ModelScope finance search metadata entry. It is not executable in this version.",
                content="",
                metadata={"connector_name": self.connector_name, "query": "finance", "download_policy": "metadata_only"},
                download_status="metadata_only",
                check_status="checked",
                score=0.66,
            )
        ]


class StaticFinanceFixtureConnector(CapabilitySourceConnector):
    connector_name = "static_finance_fixture"

    def search(self, direction: CapabilityDirection) -> list[CapabilityCandidateDraft]:
        if direction.direction_key != "finance":
            return []
        return [
            CapabilityCandidateDraft(
                source_kind="material",
                platform="fixture",
                title="Open finance learning trail",
                source_url="https://www.investopedia.com/terms/f/finance.asp",
                license_text="review page terms before reuse",
                risk_level="finance",
                summary="A traceable finance learning trail for vocabulary, markets, and risk concepts.",
                content=(
                    "This finance trail introduces vocabulary for assets, liabilities, markets, risk, returns, "
                    "portfolio choices, and financial decision-making. It is only branch-scoped learning material."
                ),
                metadata={"connector_name": self.connector_name},
                download_status="full_text_downloaded",
                check_status="checked",
                score=0.7,
            )
        ]


class CapabilitySourceService:
    def __init__(self, database_url: str, connectors: list[CapabilitySourceConnector] | None = None) -> None:
        self.database_url = database_url
        self.connectors = connectors or [
            WikiCapabilityConnector(),
            PaperCapabilityConnector(),
            HuggingFaceCapabilityConnector(),
            ModelScopeCapabilityConnector(),
            StaticFinanceFixtureConnector(),
        ]

    def create_from_dream(self, payload: dict[str, Any]) -> dict[str, Any]:
        version_id = str(payload.get("version_id", "")).strip()
        trigger_text = str(payload.get("trigger_text", "")).strip()
        if not version_id:
            raise ServiceError(400, "invalid_dream_capability_handoff", "version_id is required")
        if not trigger_text:
            raise ServiceError(400, "invalid_dream_capability_handoff", "trigger_text is required")

        VersionService(self.database_url).get_version(version_id)
        target = self._resolve_dream_target(version_id, payload, trigger_text)
        created = self.create_task(
            {
                "version_id": version_id,
                "tree_id": target["tree_id"],
                "branch_id": target["branch_id"],
                "node_id": target["node_id"],
                "trigger_source": str(payload.get("trigger_source", "dream_run")).strip() or "dream_run",
                "trigger_ref": str(payload.get("trigger_ref", "")).strip(),
                "trigger_text": trigger_text,
            }
        )
        explored = self.explore_task(created["task"]["task_id"])
        return {"target": target, "task": explored["task"], "candidates": explored["candidates"]}

    def create_task(self, payload: dict[str, Any]) -> dict[str, Any]:
        version_id = str(payload.get("version_id", "")).strip()
        tree_id = str(payload.get("tree_id", "")).strip()
        branch_id = str(payload.get("branch_id", "")).strip()
        node_id = str(payload.get("node_id", "")).strip()
        trigger_text = str(payload.get("trigger_text", "")).strip()
        if not version_id or not tree_id or not branch_id:
            raise ServiceError(400, "invalid_capability_task", "Capability task requires version_id, tree_id and branch_id")
        VersionService(self.database_url).get_version(version_id)
        branch = self._get_branch(branch_id)
        if branch.get("tree_id") != tree_id:
            raise ServiceError(400, "capability_branch_tree_mismatch", "Branch does not belong to the requested tree")
        self._ensure_non_main_branch(branch)
        direction = detect_capability_direction(trigger_text)
        task_id = new_id("cap_task")
        now = now_iso()
        search_plan = {"queries": direction.queries, "risk_level": direction.risk_level}
        with connect(self.database_url) as conn:
            conn.execute(
                """
                INSERT INTO capability_exploration_task (
                  task_id, version_id, tree_id, branch_id, node_id, branch_role,
                  direction_key, direction_label, trigger_source, trigger_ref,
                  trigger_text, search_plan_json, status, status_reason,
                  created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', '', ?, ?)
                """,
                (
                    task_id,
                    version_id,
                    tree_id,
                    branch_id,
                    node_id,
                    normalize_branch_role(str(branch.get("branch_role", ""))),
                    direction.direction_key,
                    direction.direction_label,
                    str(payload.get("trigger_source", "manual")).strip() or "manual",
                    str(payload.get("trigger_ref", "")).strip(),
                    trigger_text,
                    dumps(search_plan),
                    now,
                    now,
                ),
            )
            conn.commit()
        return self.get_task(task_id)

    def explore_task(self, task_id: str) -> dict[str, Any]:
        current = self.get_task(task_id)
        if current["candidates"]:
            if current["task"]["status"] == "pending":
                self._update_task_status(task_id, "ready")
            return self.get_task(task_id)
        direction = CapabilityDirection(
            direction_key=current["task"]["direction_key"],
            direction_label=current["task"]["direction_label"],
            risk_level=str((current["task"].get("search_plan") or {}).get("risk_level") or "medium"),
            queries=list((current["task"].get("search_plan") or {}).get("queries") or []),
        )
        self._update_task_status(task_id, "exploring")
        drafts: list[CapabilityCandidateDraft] = []
        for connector in self.connectors:
            try:
                drafts.extend(connector.search(direction))
            except Exception:
                continue
        if not drafts:
            self._update_task_status(task_id, "failed", "No external capability candidates were found")
            return self.get_task(task_id)
        now = now_iso()
        with connect(self.database_url) as conn:
            for draft in self._dedupe_drafts(drafts):
                conn.execute(
                    """
                    INSERT INTO capability_source_candidate (
                      candidate_id, task_id, source_kind, platform, title,
                      source_url, license_text, risk_level, summary, content,
                      metadata_json, download_status, check_status, apply_status,
                      score, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)
                    """,
                    (
                        new_id("cap_src"),
                        task_id,
                        draft.source_kind,
                        draft.platform,
                        draft.title,
                        draft.source_url,
                        draft.license_text,
                        draft.risk_level,
                        draft.summary,
                        draft.content,
                        dumps(draft.metadata),
                        draft.download_status,
                        draft.check_status,
                        float(draft.score),
                        now,
                        now,
                    ),
                )
            conn.execute(
                "UPDATE capability_exploration_task SET status = 'ready', status_reason = '', updated_at = ? WHERE task_id = ?",
                (now, task_id),
            )
            conn.commit()
        return self.get_task(task_id)

    def get_task(self, task_id: str) -> dict[str, Any]:
        with connect(self.database_url) as conn:
            task = row_to_dict(
                conn.execute("SELECT * FROM capability_exploration_task WHERE task_id = ?", (task_id,)).fetchone()
            )
            if not task:
                raise ServiceError(404, "capability_task_not_found", "Capability exploration task was not found")
            candidates = rows_to_dicts(
                conn.execute(
                    "SELECT * FROM capability_source_candidate WHERE task_id = ? ORDER BY score DESC, created_at ASC",
                    (task_id,),
                ).fetchall()
            )
        return {"task": self._decode_task(task), "candidates": [self._decode_candidate(row) for row in candidates]}

    def list_tasks(self, version_id: str, branch_id: str | None = None, node_id: str | None = None) -> list[dict[str, Any]]:
        params: list[Any] = [version_id]
        filters = ["version_id = ?"]
        if branch_id:
            filters.append("branch_id = ?")
            params.append(branch_id)
        if node_id:
            filters.append("node_id = ?")
            params.append(node_id)
        with connect(self.database_url) as conn:
            rows = rows_to_dicts(
                conn.execute(
                    f"SELECT * FROM capability_exploration_task WHERE {' AND '.join(filters)} ORDER BY created_at DESC",
                    params,
                ).fetchall()
            )
        return [self._decode_task(row) for row in rows]

    def apply_candidates(self, task_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        task_payload = self.get_task(task_id)
        task = task_payload["task"]
        branch = self._get_branch(task["branch_id"])
        self._ensure_non_main_branch(branch)
        requested = payload.get("candidate_ids")
        candidate_ids = {str(candidate_id) for candidate_id in requested} if isinstance(requested, list) and requested else set()
        candidates = [
            candidate
            for candidate in task_payload["candidates"]
            if not candidate_ids or candidate["candidate_id"] in candidate_ids
        ]
        if not candidates:
            raise ServiceError(400, "capability_candidate_not_found", "No capability source candidates were selected")
        applied: list[dict[str, Any]] = []
        failed: list[dict[str, Any]] = []
        for candidate in candidates:
            try:
                if candidate["source_kind"] in {"material", "wiki", "paper"}:
                    applied.extend(self._apply_material_candidate(task, candidate))
                else:
                    applied.append(self._apply_artifact_candidate(task, candidate))
                self._update_candidate_apply_status(candidate["candidate_id"], "applied")
            except Exception as exc:
                failed.append({"candidate_id": candidate["candidate_id"], "status": "failed", "message": str(exc)})
                self._update_candidate_apply_status(candidate["candidate_id"], "failed")
        if applied and failed:
            status = "partial"
        elif applied:
            status = "applied"
        else:
            status = "failed"
        self._update_task_status(task_id, status)
        refreshed = self.get_task(task_id)["task"]
        return {"task": refreshed, "applied": applied, "failed": failed}

    def copy_task_to_branch(self, task_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        source = self.get_task(task_id)
        source_task = source["task"]
        target_branch_id = str(payload.get("target_branch_id", "")).strip()
        target_node_id = str(payload.get("target_node_id", "")).strip()
        if not target_branch_id:
            raise ServiceError(400, "missing_target_branch", "target_branch_id is required")
        target_branch = self._get_branch(target_branch_id)
        self._ensure_non_main_branch(target_branch)
        now = now_iso()
        new_task_id = new_id("cap_task")
        with connect(self.database_url) as conn:
            conn.execute(
                """
                INSERT INTO capability_exploration_task (
                  task_id, version_id, tree_id, branch_id, node_id, branch_role,
                  direction_key, direction_label, trigger_source, trigger_ref,
                  trigger_text, search_plan_json, status, status_reason,
                  created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'copied_from_dream', ?, ?, ?, 'ready', '', ?, ?)
                """,
                (
                    new_task_id,
                    source_task["version_id"],
                    target_branch["tree_id"],
                    target_branch_id,
                    target_node_id,
                    normalize_branch_role(str(target_branch.get("branch_role", ""))),
                    source_task["direction_key"],
                    source_task["direction_label"],
                    task_id,
                    source_task["trigger_text"],
                    dumps(source_task.get("search_plan") or {}),
                    now,
                    now,
                ),
            )
            for candidate in source["candidates"]:
                metadata = dict(candidate.get("metadata") or {})
                metadata["copied_from_candidate_id"] = candidate["candidate_id"]
                conn.execute(
                    """
                    INSERT INTO capability_source_candidate (
                      candidate_id, task_id, source_kind, platform, title,
                      source_url, license_text, risk_level, summary, content,
                      metadata_json, download_status, check_status, apply_status,
                      score, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', 'pending', ?, ?, ?)
                    """,
                    (
                        new_id("cap_src"),
                        new_task_id,
                        candidate["source_kind"],
                        candidate["platform"],
                        candidate["title"],
                        candidate["source_url"],
                        candidate["license_text"],
                        candidate["risk_level"],
                        candidate["summary"],
                        candidate.get("content", ""),
                        dumps(metadata),
                        candidate["download_status"],
                        float(candidate.get("score", 0) or 0),
                        now,
                        now,
                    ),
                )
            conn.commit()
        return self.get_task(new_task_id)

    def _apply_material_candidate(self, task: dict[str, Any], candidate: dict[str, Any]) -> list[dict[str, Any]]:
        packs = KnowledgePackService(self.database_url)
        pack = packs.create_pack(
            {
                "version_id": task["version_id"],
                "pack_key": f"capability_{task['direction_key']}_{candidate['candidate_id'][:16]}",
                "pack_type": "professional_domain",
                "display_name": f"{task['direction_label']}能力源",
                "domain_key": task["direction_key"],
                "risk_level": (task.get("search_plan") or {}).get("risk_level") or candidate.get("risk_level") or "finance",
                "boundary_policy": {
                    "allowed_scope": "Only for branch-scoped simulation, learning retrieval, and growth reference.",
                    "disallowed_scope": "Not investment advice, not main-branch data, and not automatic external tool execution.",
                },
                "manifest": {
                    "source": "capability_source",
                    "task_id": task["task_id"],
                    "candidate_id": candidate["candidate_id"],
                    "branch_id": task["branch_id"],
                    "node_id": task["node_id"],
                },
            }
        )
        pack = packs.publish_pack(pack["pack_id"])
        source = packs.import_source(
            pack["pack_id"],
            {
                "source_type": "capability_source",
                "title": candidate["title"],
                "content": candidate.get("content") or candidate.get("summary") or candidate["title"],
                "metadata": {
                    "candidate_id": candidate["candidate_id"],
                    "platform": candidate["platform"],
                    "source_url": candidate["source_url"],
                    "license_text": candidate["license_text"],
                },
                "available_from_node_id": task["node_id"],
            },
        )
        binding = packs.bind_pack(
            {
                "tree_id": task["tree_id"],
                "branch_id": task["branch_id"],
                "node_id": task["node_id"],
                "pack_id": pack["pack_id"],
                "effect_type": "inherit",
                "weight": 1.0,
                "binding_source": "capability_source",
                "unlock_reason": "one-click capability source apply",
                "mastery_tier": 25,
                "mastery_reason": "external capability source initial binding",
            }
        )
        return [
            self._record_application(task, candidate, "knowledge_pack", pack["pack_id"]),
            self._record_application(task, candidate, "knowledge_source", source["source_id"]),
            self._record_application(task, candidate, "knowledge_binding", binding["binding_id"]),
        ]

    def _apply_artifact_candidate(self, task: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
        return self._record_application(
            task,
            candidate,
            "artifact_manifest",
            candidate["candidate_id"],
            is_callable=0,
            report={
                "platform": candidate["platform"],
                "source_url": candidate["source_url"],
                "policy": "metadata stored only; not executable in this version",
            },
        )

    def _record_application(
        self,
        task: dict[str, Any],
        candidate: dict[str, Any],
        target_type: str,
        target_id: str,
        is_callable: int = 0,
        report: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        application_id = new_id("cap_app")
        now = now_iso()
        with connect(self.database_url) as conn:
            conn.execute(
                """
                INSERT INTO capability_application (
                  application_id, candidate_id, task_id, version_id, tree_id,
                  branch_id, node_id, direction_key, target_type, target_id,
                  effect_type, is_callable, apply_status, apply_report_json,
                  created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'branch_knowledge', ?, 'applied', ?, ?, ?)
                """,
                (
                    application_id,
                    candidate["candidate_id"],
                    task["task_id"],
                    task["version_id"],
                    task["tree_id"],
                    task["branch_id"],
                    task["node_id"],
                    task["direction_key"],
                    target_type,
                    target_id,
                    int(is_callable),
                    dumps(report or {}),
                    now,
                    now,
                ),
            )
            conn.commit()
        return {
            "application_id": application_id,
            "candidate_id": candidate["candidate_id"],
            "target_type": target_type,
            "target_id": target_id,
            "status": "applied",
        }

    def _resolve_dream_target(self, version_id: str, payload: dict[str, Any], trigger_text: str) -> dict[str, Any]:
        tree_id = str(payload.get("tree_id", "")).strip()
        branch_id = str(payload.get("branch_id", "")).strip()
        node_id = str(payload.get("node_id", "")).strip()
        if branch_id and node_id:
            try:
                branch = self._get_branch(branch_id)
                node = self._get_node(node_id)
                if (
                    branch.get("tree_id") == (tree_id or branch.get("tree_id"))
                    and node.get("branch_id") == branch_id
                    and normalize_branch_role(str(branch.get("branch_role", ""))) != BRANCH_ROLE_MAIN
                ):
                    return {
                        "tree_id": branch["tree_id"],
                        "branch_id": branch_id,
                        "node_id": node_id,
                        "branch_role": normalize_branch_role(str(branch.get("branch_role", ""))),
                        "created_branch": False,
                        "source_node_id": str(node.get("node_id", "")),
                    }
                tree_id = tree_id or str(branch.get("tree_id", ""))
            except ServiceError:
                pass

        tree = self._resolve_tree(version_id, tree_id)
        source_node = self._resolve_source_node(tree["tree_id"], node_id, trigger_text)
        existing = self._find_existing_dream_branch(tree["tree_id"], source_node["node_id"], trigger_text)
        if existing:
            return existing

        direction = detect_capability_direction(trigger_text)
        result = InterventionService(self.database_url).create_intervention(
            source_node["node_id"],
            {
                "intervention_type": "dream_capability_source",
                "prompt": trigger_text,
                "branch_name": f"梦境能力源：{direction.direction_label}",
                "branch_role": BRANCH_ROLE_DREAM_SIMULATION,
                "created_by": "dream_capability_auto",
            },
        )
        return {
            "tree_id": tree["tree_id"],
            "branch_id": result["branch"]["branch_id"],
            "node_id": result["first_node_id"],
            "branch_role": BRANCH_ROLE_DREAM_SIMULATION,
            "created_branch": True,
            "source_node_id": source_node["node_id"],
        }

    def _resolve_tree(self, version_id: str, tree_id: str = "") -> dict[str, Any]:
        trees = LifeTreeService(self.database_url)
        if tree_id:
            tree = trees.get_tree(tree_id)
            if tree.get("version_id") != version_id:
                raise ServiceError(400, "capability_tree_version_mismatch", "Tree does not belong to the requested version")
            return tree
        existing = trees.list_trees(version_id)
        if existing:
            return existing[0]
        return trees.create_tree({"version_id": version_id, "life_seed": {"source": "dream_capability_handoff"}})

    def _resolve_source_node(self, tree_id: str, preferred_node_id: str = "", trigger_text: str = "") -> dict[str, Any]:
        preferred_node: dict[str, Any] | None = None
        if preferred_node_id:
            try:
                node = self._get_node(preferred_node_id)
                branch = self._get_branch(str(node.get("branch_id", "")))
                if node.get("tree_id") == tree_id and normalize_branch_role(str(branch.get("branch_role", ""))) == BRANCH_ROLE_MAIN:
                    preferred_node = node
            except ServiceError:
                pass
        wants_college = any(
            keyword in trigger_text.lower()
            for keyword in {"大学", "专业", "college", "major", "university"}
        )
        with connect(self.database_url) as conn:
            college_node = row_to_dict(
                conn.execute(
                    """
                    SELECT n.* FROM life_node n
                    JOIN life_branch b ON b.branch_id = n.branch_id
                    WHERE n.tree_id = ? AND b.branch_role = 'main' AND n.stage_key = 'college'
                    ORDER BY n.node_order ASC
                    LIMIT 1
                    """,
                    (tree_id,),
                ).fetchone()
            )
            first_node = row_to_dict(
                conn.execute(
                    """
                    SELECT n.* FROM life_node n
                    JOIN life_branch b ON b.branch_id = n.branch_id
                    WHERE n.tree_id = ? AND b.branch_role = 'main'
                    ORDER BY n.node_order ASC
                    LIMIT 1
                    """,
                    (tree_id,),
                ).fetchone()
            )
        if preferred_node and (not wants_college or preferred_node.get("stage_key") == "college"):
            return preferred_node
        if wants_college and college_node:
            return college_node
        if preferred_node:
            return preferred_node
        if college_node:
            return college_node
        if not first_node:
            raise ServiceError(404, "life_node_not_found", "No main branch source node was found")
        return first_node

    def _find_existing_dream_branch(self, tree_id: str, source_node_id: str, trigger_text: str) -> dict[str, Any] | None:
        with connect(self.database_url) as conn:
            branch = row_to_dict(
                conn.execute(
                    """
                    SELECT * FROM life_branch
                    WHERE tree_id = ? AND fork_node_id = ? AND fork_reason = ?
                      AND branch_role IN ('dream_simulation', 'simulation')
                    ORDER BY created_at DESC
                    LIMIT 1
                    """,
                    (tree_id, source_node_id, trigger_text),
                ).fetchone()
            )
            if not branch:
                return None
            node = row_to_dict(
                conn.execute(
                    "SELECT * FROM life_node WHERE branch_id = ? ORDER BY node_order ASC LIMIT 1",
                    (branch["branch_id"],),
                ).fetchone()
            )
        if not node:
            return None
        return {
            "tree_id": tree_id,
            "branch_id": branch["branch_id"],
            "node_id": node["node_id"],
            "branch_role": normalize_branch_role(str(branch.get("branch_role", ""))),
            "created_branch": False,
            "source_node_id": source_node_id,
        }

    def _get_node(self, node_id: str) -> dict[str, Any]:
        with connect(self.database_url) as conn:
            node = row_to_dict(conn.execute("SELECT * FROM life_node WHERE node_id = ?", (node_id,)).fetchone())
        if not node:
            raise ServiceError(404, "life_node_not_found", "Life node was not found")
        return node

    def _get_branch(self, branch_id: str) -> dict[str, Any]:
        with connect(self.database_url) as conn:
            branch = row_to_dict(conn.execute("SELECT * FROM life_branch WHERE branch_id = ?", (branch_id,)).fetchone())
        if not branch:
            raise ServiceError(404, "life_branch_not_found", "Life branch was not found")
        branch["branch_role"] = normalize_branch_role(str(branch.get("branch_role", "")))
        return branch

    def _ensure_non_main_branch(self, branch: dict[str, Any]) -> None:
        if normalize_branch_role(str(branch.get("branch_role", ""))) == BRANCH_ROLE_MAIN:
            raise ServiceError(
                409,
                "capability_source_main_branch_forbidden",
                "Capability sources can only be applied to dream simulation or directed growth branches",
            )

    def _decode_task(self, task: dict[str, Any]) -> dict[str, Any]:
        task["branch_role"] = normalize_branch_role(str(task.get("branch_role", "")))
        task["search_plan"] = loads(task.pop("search_plan_json", "{}"), {})
        return task

    def _decode_candidate(self, candidate: dict[str, Any]) -> dict[str, Any]:
        candidate["metadata"] = loads(candidate.pop("metadata_json", "{}"), {})
        return candidate

    def _update_task_status(self, task_id: str, status: str, reason: str = "") -> None:
        with connect(self.database_url) as conn:
            conn.execute(
                "UPDATE capability_exploration_task SET status = ?, status_reason = ?, updated_at = ? WHERE task_id = ?",
                (status, reason, now_iso(), task_id),
            )
            conn.commit()

    def _update_candidate_apply_status(self, candidate_id: str, status: str) -> None:
        with connect(self.database_url) as conn:
            conn.execute(
                "UPDATE capability_source_candidate SET apply_status = ?, updated_at = ? WHERE candidate_id = ?",
                (status, now_iso(), candidate_id),
            )
            conn.commit()

    def _dedupe_drafts(self, drafts: list[CapabilityCandidateDraft]) -> list[CapabilityCandidateDraft]:
        seen: set[tuple[str, str]] = set()
        unique: list[CapabilityCandidateDraft] = []
        for draft in drafts:
            key = (draft.platform, draft.source_url or draft.title)
            if key in seen:
                continue
            seen.add(key)
            unique.append(draft)
        return unique
