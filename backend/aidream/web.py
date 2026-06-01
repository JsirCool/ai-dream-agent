from __future__ import annotations

import json
import mimetypes
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .config import Settings, project_root
from .capability_services import CapabilitySourceService
from .database import initialize_database
from .model_client import build_model_client
from .services import (
    AgentService,
    ConversationService,
    DreamWorkerService,
    MemoryService,
    ModelProviderService,
    ObservationService,
    PersonaFacetService,
    PersonaAIService,
    PersonaService,
    PromptService,
    ServiceError,
    SkillCandidateService,
    SkillService,
    VersionService,
)
from .life_services import (
    InterventionService,
    LifeEventService,
    LifeNodeService,
    LifeSimulationService,
    LifeTreeService,
    MemoryScopeService,
)
from .knowledge_services import (
    KnowledgeDefinitionTemplateService,
    KnowledgeGapService,
    KnowledgePackService,
    KnowledgeRetrievalService,
    KnowledgeSourceService,
    KnowledgeUnlockService,
)


class AppContext:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.model_client = build_model_client(settings)
        self.distillation_recovery = PersonaAIService(settings.database_url, settings).resume_distillation_runs()
        self.dream_scheduler = DreamWorkerService(settings.database_url, settings).start_scheduler()


def create_handler(context: AppContext) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "AIDreamAgent/1.2"

        def do_OPTIONS(self) -> None:
            self._send_json({"ok": True})

        def do_GET(self) -> None:
            self._dispatch("GET")

        def do_POST(self) -> None:
            self._dispatch("POST")

        def do_PATCH(self) -> None:
            self._dispatch("PATCH")

        def do_DELETE(self) -> None:
            self._dispatch("DELETE")

        def log_message(self, fmt: str, *args: object) -> None:
            print(f"[http] {self.address_string()} - {fmt % args}")

        def _dispatch(self, method: str) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
            try:
                if path.startswith("/api/"):
                    self._handle_api(method, path, query)
                else:
                    self._handle_static(path)
            except ServiceError as exc:
                self._send_json({"error": {"code": exc.code, "message": exc.message}}, status=exc.status)
            except Exception as exc:
                self._send_json(
                    {"error": {"code": "internal_error", "message": str(exc)}},
                    status=HTTPStatus.INTERNAL_SERVER_ERROR,
                )

        def _handle_api(self, method: str, path: str, query: dict[str, str]) -> None:
            payload = self._read_json() if method in {"POST", "PATCH", "DELETE"} else {}
            versions = VersionService(context.settings.database_url)
            personas = PersonaService(context.settings.database_url)
            prompts = PromptService(context.settings.database_url)
            memory = MemoryService(context.settings.database_url)
            conversations = ConversationService(context.settings.database_url)
            observations = ObservationService(context.settings.database_url)
            dreams = DreamWorkerService(context.settings.database_url, context.settings)
            skills = SkillService(context.settings.database_url)
            candidates = SkillCandidateService(context.settings.database_url, context.settings)
            model_providers = ModelProviderService(
                context.settings.database_url, context.settings.llm_timeout_seconds
            )
            persona_ai = PersonaAIService(context.settings.database_url, context.settings)
            life_trees = LifeTreeService(context.settings.database_url)
            life_events = LifeEventService(context.settings.database_url)
            life_nodes = LifeNodeService(context.settings.database_url)
            life_simulation = LifeSimulationService(context.settings.database_url)
            interventions = InterventionService(context.settings.database_url)
            memory_scope = MemoryScopeService(context.settings.database_url)
            knowledge_packs = KnowledgePackService(context.settings.database_url)
            knowledge_sources = KnowledgeSourceService(context.settings.database_url)
            knowledge_retrieval = KnowledgeRetrievalService(context.settings.database_url)
            knowledge_gaps = KnowledgeGapService(context.settings.database_url)
            knowledge_unlocks = KnowledgeUnlockService(context.settings.database_url)
            knowledge_templates = KnowledgeDefinitionTemplateService()
            capability_sources = CapabilitySourceService(context.settings.database_url)

            if method == "GET" and path == "/api/health":
                model_settings = model_providers.list_providers()
                active_provider = model_settings.get("active_provider")
                chat_uses_stub = bool(context.settings.use_llm_stub and not active_provider)
                chat_runtime = (
                    "active_model_provider"
                    if active_provider
                    else ("local_stub" if context.settings.use_llm_stub else "env_model_provider")
                )
                self._send_json(
                    {
                        "ok": True,
                        "app_env": context.settings.app_env,
                        "database": "sqlite",
                        "use_llm_stub": chat_uses_stub,
                        "env_use_llm_stub": context.settings.use_llm_stub,
                        "chat_runtime": chat_runtime,
                        "active_provider": active_provider,
                        "model_configured": bool(active_provider),
                        "distillation_worker": persona_ai.distillation_worker_status(),
                        "distillation_recovery": context.distillation_recovery,
                        "dream_scheduler": dreams.scheduler_status(),
                    }
                )
                return

            if path == "/api/versions" and method == "GET":
                self._send_json({"versions": versions.list_versions()})
                return
            if path == "/api/versions" and method == "POST":
                self._send_json(versions.create_version(payload), status=HTTPStatus.CREATED)
                return

            match = re.fullmatch(r"/api/versions/([^/]+)", path)
            if match and method == "GET":
                self._send_json(versions.get_version(match.group(1)))
                return

            match = re.fullmatch(r"/api/versions/([^/]+)/activate", path)
            if match and method == "POST":
                self._send_json(versions.activate(match.group(1)))
                return

            match = re.fullmatch(r"/api/versions/([^/]+)/snapshot", path)
            if match and method == "POST":
                self._send_json(versions.create_snapshot(match.group(1), payload.get("snapshot_type", "v1_baseline")))
                return
            if match and method == "GET":
                self._send_json(versions.get_snapshot(match.group(1), query.get("snapshot_type", "v1_baseline")))
                return

            if path == "/api/personas" and method == "GET":
                self._send_json({"personas": personas.list_personas(_require_query(query, "version_id"))})
                return
            if path == "/api/personas" and method == "POST":
                self._send_json(personas.create_persona(payload), status=HTTPStatus.CREATED)
                return

            if path == "/api/corpus/import" and method == "POST":
                self._send_json(personas.import_corpus(payload), status=HTTPStatus.CREATED)
                return

            if path == "/api/prompts" and method == "GET":
                self._send_json({"prompts": prompts.list_prompts(_require_query(query, "version_id"))})
                return
            if path == "/api/prompts" and method == "POST":
                self._send_json(prompts.save_prompt(payload), status=HTTPStatus.CREATED)
                return

            if path == "/api/memory-indexes" and method == "GET":
                self._send_json({"memory_indexes": memory.list_indexes(_require_query(query, "version_id"))})
                return
            if path == "/api/memory-items" and method == "GET":
                self._send_json({"memory_items": memory.list_memory_items(_require_query(query, "version_id"))})
                return
            if path == "/api/memory-items" and method == "POST":
                self._send_json(memory.create_memory_item(payload), status=HTTPStatus.CREATED)
                return

            if path == "/api/skills" and method == "GET":
                version_id = query.get("version_id") or versions.active_version()["version_id"]
                self._send_json({"skills": skills.list_skills(version_id)})
                return
            if path == "/api/skills" and method == "POST":
                self._send_json(skills.register_skill(payload), status=HTTPStatus.CREATED)
                return

            match = re.fullmatch(r"/api/skills/([^/]+)/enable", path)
            if match and method == "POST":
                version_id = payload.get("version_id") or query.get("version_id") or versions.active_version()["version_id"]
                self._send_json(skills.set_status(version_id, match.group(1), "enabled"))
                return

            match = re.fullmatch(r"/api/skills/([^/]+)/disable", path)
            if match and method == "POST":
                version_id = payload.get("version_id") or query.get("version_id") or versions.active_version()["version_id"]
                self._send_json(skills.set_status(version_id, match.group(1), "disabled"))
                return

            if path == "/api/skill-calls" and method == "GET":
                version_id = query.get("version_id") or versions.active_version()["version_id"]
                self._send_json(
                    {
                        "skill_call_logs": skills.list_call_logs(
                            version_id,
                            query.get("skill_key"),
                            int(query.get("limit", "50")),
                        )
                    }
                )
                return

            if path == "/api/skill-candidates" and method == "GET":
                version_id = query.get("version_id") or versions.active_version()["version_id"]
                self._send_json(
                    {"skill_candidates": candidates.list_candidates(version_id, query.get("status"))}
                )
                return

            match = re.fullmatch(r"/api/skill-candidates/([^/]+)", path)
            if match and method == "GET":
                self._send_json(candidates.get_candidate(match.group(1)))
                return

            match = re.fullmatch(r"/api/skill-candidates/([^/]+)/test", path)
            if match and method == "POST":
                self._send_json(candidates.run_sandbox(match.group(1)))
                return

            match = re.fullmatch(r"/api/skill-candidates/([^/]+)/promote", path)
            if match and method == "POST":
                self._send_json(candidates.promote(match.group(1)))
                return

            match = re.fullmatch(r"/api/skill-candidates/([^/]+)/(reject|archive)", path)
            if match and method == "POST":
                terminal_status = "rejected" if match.group(2) == "reject" else "archived"
                self._send_json(candidates.set_terminal_status(match.group(1), terminal_status))
                return

            if path == "/api/settings/models" and method == "GET":
                self._send_json(model_providers.list_providers())
                return
            if path == "/api/settings/models" and method == "POST":
                self._send_json(model_providers.save_provider(payload), status=HTTPStatus.CREATED)
                return
            if path == "/api/settings/models/activate" and method == "POST":
                self._send_json(model_providers.activate_provider(payload.get("provider_id", "")))
                return
            if path == "/api/settings/models/test" and method == "POST":
                self._send_json(model_providers.test_provider(payload.get("provider_id", "")))
                return
            if path == "/api/settings/models/clear" and method == "POST":
                self._send_json(model_providers.clear_provider(payload.get("provider_id", "")))
                return

            if path == "/api/persona/generate" and method == "POST":
                self._send_json(persona_ai.generate(payload))
                return
            if path == "/api/persona/consolidate" and method == "POST":
                self._send_json(persona_ai.consolidate(payload))
                return
            match = re.fullmatch(r"/api/persona/distillation-runs/([^/]+)", path)
            if match and method == "GET":
                self._send_json(persona_ai.get_distillation_run(match.group(1)))
                return
            match = re.fullmatch(r"/api/persona/distillation-runs/([^/]+)/confirm", path)
            if match and method == "POST":
                self._send_json(persona_ai.confirm_distillation_run(match.group(1), payload))
                return
            match = re.fullmatch(r"/api/persona/distillation-runs/([^/]+)/retry", path)
            if match and method == "POST":
                self._send_json(persona_ai.retry_distillation_run(match.group(1)))
                return
            if path == "/api/persona/save" and method == "POST":
                self._send_json(persona_ai.save(payload), status=HTTPStatus.CREATED)
                return
            if path == "/api/persona/current" and method == "GET":
                self._send_json(persona_ai.current())
                return
            if path == "/api/persona/insights" and method == "GET":
                self._send_json(persona_ai.insights())
                return
            if path == "/api/persona/facets" and method == "GET":
                version_id = query.get("version_id") or versions.active_version()["version_id"]
                self._send_json(
                    {
                        "facets": PersonaFacetService(context.settings.database_url).list_facets(
                            version_id,
                            query.get("status"),
                            query.get("facet_group"),
                            int(query.get("limit", "120")),
                        ),
                        "summary": PersonaFacetService(context.settings.database_url).status_summary(version_id),
                    }
                )
                return
            match = re.fullmatch(r"/api/persona/facets/([^/]+)/status", path)
            if match and method == "POST":
                self._send_json(
                    PersonaFacetService(context.settings.database_url).set_status(
                        match.group(1),
                        str(payload.get("status", "")).strip(),
                        str(payload.get("review_note", "")).strip(),
                    )
                )
                return

            match = re.fullmatch(r"/api/evaluations/conversations/([^/]+)", path)
            if match and method == "GET":
                self._send_json(persona_ai.conversation_review_detail(match.group(1)))
                return
            if path == "/api/evaluations/replies" and method == "POST":
                self._send_json(persona_ai.upsert_reply_evaluation(payload), status=HTTPStatus.CREATED)
                return
            if path == "/api/evaluations/consolidate" and method == "POST":
                self._send_json(persona_ai.consolidate_reviews(payload))
                return

            if path == "/api/dream/runs" and method == "GET":
                self._send_json({"runs": dreams.list_runs(int(query.get("limit", "30")))})
                return
            if path == "/api/dream/runs" and method == "POST":
                self._send_json(dreams.create_run(payload), status=HTTPStatus.CREATED)
                return

            if path == "/api/dream/sources" and method == "GET":
                include_processed = query.get("include_processed", "1") not in {"0", "false", "False"}
                self._send_json(dreams.list_sources(query.get("run_date") or query.get("date"), include_processed))
                return

            match = re.fullmatch(r"/api/dream/runs/([^/]+)", path)
            if match and method == "GET":
                self._send_json(dreams.get_run(match.group(1)))
                return

            match = re.fullmatch(r"/api/dream/runs/([^/]+)/apply", path)
            if match and method == "POST":
                run = dreams.get_run(match.group(1))
                if not run.get("patch_id"):
                    raise ServiceError(409, "dream_run_patch_missing", "这次做梦还没有生成可写入的结果")
                self._send_json(dreams.apply_patch(run["patch_id"]))
                return

            if path == "/api/dream-patches" and method == "GET":
                self._send_json({"patches": dreams.list_patches(int(query.get("limit", "30")))})
                return

            match = re.fullmatch(r"/api/dream-patches/([^/]+)", path)
            if match and method == "GET":
                self._send_json(dreams.get_patch(match.group(1)))
                return

            match = re.fullmatch(r"/api/dream-patches/([^/]+)/apply", path)
            if match and method == "POST":
                self._send_json(dreams.apply_patch(match.group(1)))
                return

            match = re.fullmatch(r"/api/dream-patches/([^/]+)/skip", path)
            if match and method == "POST":
                self._send_json(dreams.skip_patch(match.group(1)))
                return

            match = re.fullmatch(r"/api/dream-patches/([^/]+)/rollback", path)
            if match and method == "POST":
                self._send_json(dreams.rollback_patch(match.group(1)))
                return

            if path == "/api/life/trees" and method == "GET":
                self._send_json({"trees": life_trees.list_trees(_require_query(query, "version_id"))})
                return
            if path == "/api/life/trees" and method == "POST":
                self._send_json(life_trees.create_tree(payload), status=HTTPStatus.CREATED)
                return

            match = re.fullmatch(r"/api/life/trees/([^/]+)", path)
            if match and method == "GET":
                self._send_json(life_trees.get_tree(match.group(1)))
                return

            match = re.fullmatch(r"/api/life/trees/([^/]+)/branches", path)
            if match and method == "GET":
                self._send_json({"branches": life_trees.list_branches(match.group(1))})
                return

            match = re.fullmatch(r"/api/life/branches/([^/]+)/nodes", path)
            if match and method == "GET":
                self._send_json({"nodes": life_trees.list_nodes(match.group(1))})
                return

            match = re.fullmatch(r"/api/life/nodes/([^/]+)/state-view", path)
            if match and method == "GET":
                self._send_json(life_trees.get_state_view(match.group(1)))
                return

            match = re.fullmatch(r"/api/life/nodes/([^/]+)/events", path)
            if match and method == "GET":
                self._send_json({"events": life_events.list_events(match.group(1))})
                return
            if match and method == "POST":
                self._send_json(life_events.create_event(match.group(1), payload), status=HTTPStatus.CREATED)
                return

            match = re.fullmatch(r"/api/life/events/([^/]+)", path)
            if match and method == "PATCH":
                self._send_json(life_events.update_event(match.group(1), payload))
                return
            if match and method == "DELETE":
                self._send_json(life_events.delete_event(match.group(1), payload))
                return

            match = re.fullmatch(r"/api/life/nodes/([^/]+)", path)
            if match and method == "PATCH":
                self._send_json(life_nodes.update_life_fact(match.group(1), payload))
                return

            match = re.fullmatch(r"/api/life/nodes/([^/]+)/layout", path)
            if match and method == "POST":
                self._send_json(life_nodes.update_layout(match.group(1), payload.get("layout") or {}))
                return

            match = re.fullmatch(r"/api/life/nodes/([^/]+)/simulate-next", path)
            if match and method == "POST":
                self._send_json(life_simulation.simulate_next(match.group(1), payload, require_active_provider=True))
                return

            match = re.fullmatch(r"/api/life/nodes/([^/]+)/simulate-to-work", path)
            if match and method == "POST":
                self._send_json(life_simulation.simulate_to_work(match.group(1), payload, require_active_provider=True))
                return

            match = re.fullmatch(r"/api/life/nodes/([^/]+)/memory-view", path)
            if match and method == "GET":
                version_id = _require_query(query, "version_id")
                node = life_trees.get_node(match.group(1))
                self._send_json(
                    {
                        "memory_items": memory_scope.retrieve_visible(
                            version_id,
                            query.get("q", ""),
                            node["tree_id"],
                            node["branch_id"],
                            node["node_id"],
                            int(query.get("limit", "20")),
                        )
                    }
                )
                return

            match = re.fullmatch(r"/api/life/nodes/([^/]+)/interventions", path)
            if match and method == "POST":
                self._send_json(interventions.create_intervention(match.group(1), payload), status=HTTPStatus.CREATED)
                return

            if path == "/api/capability/explorations" and method == "GET":
                version_id = query.get("version_id") or versions.active_version()["version_id"]
                self._send_json(
                    {
                        "tasks": capability_sources.list_tasks(
                            version_id,
                            query.get("branch_id"),
                            query.get("node_id"),
                        )
                    }
                )
                return

            if path == "/api/capability/explorations/from-dream" and method == "POST":
                self._send_json(capability_sources.create_from_dream(payload), status=HTTPStatus.CREATED)
                return

            if path == "/api/capability/explorations" and method == "POST":
                self._send_json(capability_sources.create_task(payload), status=HTTPStatus.CREATED)
                return

            match = re.fullmatch(r"/api/capability/explorations/([^/]+)", path)
            if match and method == "GET":
                self._send_json(capability_sources.get_task(match.group(1)))
                return

            match = re.fullmatch(r"/api/capability/explorations/([^/]+)/explore", path)
            if match and method == "POST":
                self._send_json(capability_sources.explore_task(match.group(1)))
                return

            match = re.fullmatch(r"/api/capability/explorations/([^/]+)/apply", path)
            if match and method == "POST":
                self._send_json(capability_sources.apply_candidates(match.group(1), payload))
                return

            match = re.fullmatch(r"/api/capability/explorations/([^/]+)/copy-to-branch", path)
            if match and method == "POST":
                self._send_json(capability_sources.copy_task_to_branch(match.group(1), payload), status=HTTPStatus.CREATED)
                return

            if path == "/api/knowledge/packs" and method == "GET":
                self._send_json({"packs": knowledge_packs.list_packs(_require_query(query, "version_id"))})
                return
            if path == "/api/knowledge/packs" and method == "POST":
                self._send_json(knowledge_packs.create_pack(payload), status=HTTPStatus.CREATED)
                return

            match = re.fullmatch(r"/api/knowledge/packs/([^/]+)", path)
            if match and method == "GET":
                self._send_json(knowledge_packs.get_pack(match.group(1)))
                return

            match = re.fullmatch(r"/api/knowledge/packs/([^/]+)/publish", path)
            if match and method == "POST":
                self._send_json(knowledge_packs.publish_pack(match.group(1)))
                return

            match = re.fullmatch(r"/api/knowledge/packs/([^/]+)/sources", path)
            if match and method == "GET":
                self._send_json({"sources": knowledge_sources.list_sources(match.group(1))})
                return
            if match and method == "POST":
                self._send_json(knowledge_packs.import_source(match.group(1), payload), status=HTTPStatus.CREATED)
                return

            match = re.fullmatch(r"/api/knowledge/packs/([^/]+)/bind", path)
            if match and method == "POST":
                self._send_json(knowledge_packs.bind_pack({"pack_id": match.group(1), **payload}), status=HTTPStatus.CREATED)
                return

            if path == "/api/knowledge/search" and method == "POST":
                self._send_json(knowledge_retrieval.search(payload))
                return

            if path == "/api/knowledge/templates" and method == "GET":
                self._send_json({"templates": knowledge_templates.list_templates()})
                return

            match = re.fullmatch(r"/api/knowledge/nodes/([^/]+)/refresh-unlocks", path)
            if match and method == "POST":
                self._send_json(knowledge_unlocks.refresh_node_unlocks(match.group(1)))
                return

            if path == "/api/knowledge/gaps" and method == "GET":
                self._send_json(
                    {"gaps": knowledge_gaps.list_gaps(_require_query(query, "version_id"), query.get("status", "open"))}
                )
                return
            if path == "/api/knowledge/gaps" and method == "POST":
                self._send_json(knowledge_gaps.create_gap(payload), status=HTTPStatus.CREATED)
                return

            if path == "/api/agent/chat" and method == "POST":
                self._send_json(AgentService(context.settings.database_url, context.model_client, context.settings).chat(payload))
                return

            if path == "/api/conversations" and method == "GET":
                self._send_json({"conversations": conversations.list_conversations(query.get("version_id"))})
                return

            match = re.fullmatch(r"/api/conversations/([^/]+)/trace", path)
            if match and method == "GET":
                self._send_json(conversations.trace(match.group(1)))
                return

            match = re.fullmatch(r"/api/conversations/([^/]+)", path)
            if match and method == "DELETE":
                self._send_json(conversations.delete_conversation(match.group(1)))
                return

            if path == "/api/observations" and method == "POST":
                self._send_json(observations.create_observation(payload), status=HTTPStatus.CREATED)
                return

            raise ServiceError(404, "route_not_found", f"No route for {method} {path}")

        def _handle_static(self, path: str) -> None:
            frontend = project_root() / "frontend"
            static_root = frontend / "dist" if (frontend / "dist" / "index.html").exists() else frontend
            if path in {"", "/"}:
                file_path = static_root / "index.html"
            else:
                file_path = static_root / path.lstrip("/")
            try:
                resolved = file_path.resolve()
                resolved.relative_to(static_root.resolve())
            except ValueError as exc:
                raise ServiceError(403, "static_forbidden", "Invalid static path") from exc
            if not resolved.exists() or not resolved.is_file():
                file_path = static_root / "index.html"
                resolved = file_path.resolve()
            content_type = mimetypes.guess_type(str(resolved))[0] or "application/octet-stream"
            data = resolved.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _read_json(self) -> dict:
            length = int(self.headers.get("Content-Length", "0"))
            if length == 0:
                return {}
            raw = self.rfile.read(length).decode("utf-8")
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise ServiceError(400, "invalid_json", "Request body must be JSON") from exc
            if not isinstance(payload, dict):
                raise ServiceError(400, "invalid_json", "Request JSON must be an object")
            return payload

        def _send_json(self, payload: dict, status: int | HTTPStatus = HTTPStatus.OK) -> None:
            data = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
            self.send_response(int(status))
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    return Handler


def _require_query(query: dict[str, str], key: str) -> str:
    value = query.get(key)
    if not value:
        raise ServiceError(400, "missing_query", f"Missing query parameter: {key}")
    return value


def run(settings: Settings) -> None:
    initialize_database(settings.database_url)
    context = AppContext(settings)
    handler = create_handler(context)
    server = ThreadingHTTPServer((settings.host, settings.port), handler)
    print(f"AI Dream Agent V1.0 running at http://{settings.host}:{settings.port}")
    server.serve_forever()
