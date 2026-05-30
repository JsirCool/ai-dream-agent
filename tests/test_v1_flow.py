from __future__ import annotations

import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from aidream.database import connect, initialize_database
from aidream.model_client import ModelResult, LocalStubModelClient, extract_responses_text, normalize_chat_completions_url, normalize_responses_url
from aidream.services import (
    CONVERSATION_STYLE_SKILL_KEY,
    DREAM_MEMORY_ORGANIZATION_SKILL_KEY,
    PERSONA_STYLE_SKILL_KEY,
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
    _build_persona_source_chunks,
    _classify_chat_identity_relationship,
    _classify_trigger_relationship,
    _extract_chunk_signals,
)
from aidream.utils import dumps, loads
from scripts.evaluate_persona_training_material import evaluate_material_text, validate_expectations
from scripts.upgrade_v12 import upgrade_v12


def _minimal_persona_ai_json() -> dict:
    return {
        "persona_result": {
            "identity": "测试博主的人设摘要",
            "character": ["嘴硬但关心人"],
            "style": ["短句", "接梗"],
            "preferences": [],
            "mentalModels": [],
            "decisionHeuristics": [],
            "interactionPatterns": [],
            "antiPatterns": [],
            "tensions": [],
            "boundaries": [],
            "memoryCandidates": [],
        },
        "persona_insights": {
            "languageStyle": {
                "tone": ["轻松"],
                "patterns": ["先接话再回答"],
                "emotions": [],
                "rhythm": "短促",
                "forbidden": [],
                "sentenceFingerprint": {},
                "signaturePhrases": [],
                "styleTags": [],
            },
            "memoryIndex": [],
            "baseMemory": {"background": "", "domain": "", "values": [], "commonTopics": [], "interactionStyle": ""},
            "distillationMethod": {"sourceMode": "测试", "evidenceQuality": "测试证据", "phases": [], "tripleVerification": "", "roleSeparation": ""},
            "qualityChecklist": {"mentalModelsCount": "0", "evidenceCoverage": "测试", "uncertaintyNotes": [], "sourceWarnings": []},
        },
    }


class CapturingJsonClient:
    def __init__(self, payload: dict | None = None) -> None:
        self.payload = payload or _minimal_persona_ai_json()
        self.messages_by_call: list[list[dict[str, str]]] = []

    def complete(self, messages, safety):  # noqa: ANN001
        self.messages_by_call.append(messages)
        return ModelResult(
            content=dumps(self.payload),
            provider="capture",
            model="capture-model",
            latency_ms=1,
            token_usage={},
            is_stub=False,
            raw_response={"capture": True},
        )


class V1FlowTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.database_url = f"sqlite:///{Path(self.tmp.name) / 'test.sqlite3'}"
        self.chat_log_dir = Path(self.tmp.name) / "logs" / "chat"
        self.dream_log_dir = Path(self.tmp.name) / "logs" / "dream"
        os.environ["DATABASE_URL"] = self.database_url
        os.environ["USE_LLM_STUB"] = "true"
        os.environ["CHAT_TRACE_LOG_DIR"] = str(self.chat_log_dir)
        os.environ["DREAM_TRACE_LOG_DIR"] = str(self.dream_log_dir)
        os.environ.pop("DREAM_LLM_TIMEOUT_SECONDS", None)
        os.environ.pop("DREAM_REASONING_EFFORT", None)
        initialize_database(self.database_url)

    def tearDown(self) -> None:
        os.environ.pop("CHAT_TRACE_LOG_DIR", None)
        os.environ.pop("DREAM_TRACE_LOG_DIR", None)
        os.environ.pop("DREAM_LLM_TIMEOUT_SECONDS", None)
        os.environ.pop("DREAM_REASONING_EFFORT", None)
        self.tmp.cleanup()

    def _mock_dream_organization_client(
        self,
        skill_key: str = CONVERSATION_STYLE_SKILL_KEY,
        needs_adjustment: bool = True,
        needs_new_skill: bool = True,
    ):
        class DreamOrgClient:
            def complete(self, messages, safety):  # noqa: ANN001
                skill_candidates = [
                    {
                        "change_type": "add_skill_candidate",
                        "skill_key": skill_key,
                        "name": "????????",
                        "content": "?????????????????????????",
                        "reason": "????????????? Skill ???????",
                        "why_this_skill": "?????????????????",
                        "usage": "? speaker_identity ??????????????",
                        "application_scenarios": ["??????", "??????"],
                        "skill_purpose": "??????????????????????",
                        "skill_test_plan": "????????????????? case ? Sandbox?",
                        "trigger_rule": "?????????????????",
                        "test_plan": "???????/??/????????? Sandbox ???",
                        "confidence": 0.68,
                        "source_relationships": ["熟人朋友", "亲密关系"],
                        "eval_cases": [
                            {
                                "case_id": "friend_tease",
                                "title": "??????",
                                "speaker_identity": "??",
                                "relationship": "????",
                                "input": "??????????????",
                            },
                            {
                                "case_id": "close_reminder",
                                "title": "??????",
                                "speaker_identity": "??",
                                "relationship": "????",
                                "input": "?????????????",
                            },
                        ],
                        "write_target": "skill_candidate:sandbox",
                        "review_status": "pending",
                    }
                ] if needs_new_skill else []
                payload = {
                    "memory_points": [
                        {
                            "change_type": "add_memory",
                            "category": "dream_signal_memory",
                            "topic": "??????",
                            "title": "??????",
                            "content": "????????????????",
                            "memory_point": "????????????????",
                            "reason": "?????????????????????",
                            "usage": "??????????",
                            "confidence": 0.74,
                            "source_signal_ids": ["obs_1"],
                            "write_target": "memory_item:dream_consolidated",
                            "review_status": "pending",
                        }
                    ],
                    "brief_memory_points": ["????????????????"],
                    "memory_changes": [
                        {
                            "change_type": "add_memory",
                            "category": "dream_signal_memory",
                            "topic": "??????",
                            "title": "??????",
                            "content": "????????????????",
                            "memory_point": "????????????????",
                            "reason": "?????????????????????",
                            "usage": "??????????",
                            "confidence": 0.74,
                            "source_signal_ids": ["obs_1"],
                            "write_target": "memory_item:dream_consolidated",
                            "review_status": "pending",
                        }
                    ],
                    "needs_adjustment": needs_adjustment,
                    "persona_judge_reason": "??????????????????????????",
                    "needs_new_skill": needs_new_skill,
                    "skill_judge_reason": "??????????????????????????" if needs_new_skill else "本次做梦没有生成skill。",
                    "persona_adjustments": [
                        {
                            "change_type": "adjust_persona",
                            "title": "??????",
                            "content": "?????????????????????????",
                            "evidence_count": 1,
                            "confidence": 0.7,
                            "why_it_matters": "??????????????",
                            "write_target": "persona_facets:pending_review",
                            "review_status": "pending",
                        }
                    ] if needs_adjustment else [],
                    "knowledge_gaps": [
                        {
                            "title": "???????",
                            "content": "??????/????????????????",
                            "source_id": "gap_1",
                            "why_it_matters": "????????????",
                            "next_action": "???????????",
                        }
                    ],
                    "skill_purpose": "??????????????????????" if needs_new_skill else "",
                    "skill_test_plan": "????????????????? case ? Sandbox?" if needs_new_skill else "",
                    "skill_candidates": skill_candidates,
                }
                return ModelResult(
                    content=dumps(payload),
                    provider="fake",
                    model="dream-org",
                    latency_ms=1,
                    token_usage={},
                    is_stub=False,
                    raw_response={"ok": True},
                )

        return DreamOrgClient()

    def _active_version_with_persona_skill_and_provider(self) -> dict:
        versions = VersionService(self.database_url)
        version = versions.create_version(
            {"version_id": "v1_0", "version_no": "V1.0", "version_name": "基础人设智能体版"}
        )
        versions.activate(version["version_id"])
        SkillService(self.database_url).register_skill(
            {
                "version_id": version["version_id"],
                "skill_key": PERSONA_STYLE_SKILL_KEY,
                "display_name": "人设语言风格提取",
                "skill_md_path": "skills/persona_style_extraction/SKILL.md",
                "status": "enabled",
            }
        )
        providers = ModelProviderService(self.database_url)
        providers.save_provider(
            {
                "provider_id": "openai",
                "provider_type": "openai",
                "display_name": "OpenAI",
                "base_url": "https://api.openai.com/v1/chat/completions",
                "api_key": "sk-test-1234",
                "model": "gpt-test",
            }
        )
        providers.activate_provider("openai")
        return version

    def _seed_synced_dream_observation(
        self,
        version_id: str,
        relationship: str = "熟人朋友",
        user_input: str = "今晚又催我了。",
        ai_response: str = "别催，已经在安排了。",
    ) -> str:
        conversation_id = f"conv_{version_id}_dream"
        now = datetime.now().isoformat(timespec="seconds")
        with connect(self.database_url) as conn:
            conn.execute(
                """
                INSERT INTO conversation_record (
                  conversation_id, version_id, channel, status, risk_level,
                  context_sync_enabled, memory_capture_status, trace_id, created_at, updated_at
                ) VALUES (?, ?, ?, 'created', ?, 1, 'pending', ?, ?, ?)
                """,
                (
                    conversation_id,
                    version_id,
                    "test_console",
                    "low",
                    f"trace_{conversation_id}",
                    now,
                    now,
                ),
            )
            conn.execute(
                "INSERT INTO conversation_message (message_id, conversation_id, role, content, created_at) VALUES (?, ?, 'user', ?, ?)",
                (f"msg_{conversation_id}_user", conversation_id, user_input, now),
            )
            conn.execute(
                "INSERT INTO conversation_message (message_id, conversation_id, role, content, created_at) VALUES (?, ?, 'assistant', ?, ?)",
                (f"msg_{conversation_id}_assistant", conversation_id, ai_response, now),
            )
            conn.commit()
        observation = ObservationService(self.database_url).create_observation(
            {
                "conversation_id": conversation_id,
                "event_type": "sync_dialogue",
                "notes": f"关系={relationship}",
            }
        )
        return str(observation.get("observation_id") or "")

    def test_generation_skill_service_loads_runtime_skill_and_marks_missing_fallback(self) -> None:
        from aidream.skill_content import GenerationSkillService

        loaded = GenerationSkillService().prompt_payload("persona_style_extraction")
        missing = GenerationSkillService(skills_dir=Path(self.tmp.name) / "missing_skills").prompt_payload(
            "persona_consolidation"
        )

        self.assertEqual(loaded["skill_key"], "persona_style_extraction")
        self.assertEqual(loaded["status"], "loaded")
        self.assertIn("persona_style_extraction", loaded["skill_name"])
        self.assertIn("skill", loaded["content"].lower())
        self.assertEqual(missing["skill_key"], "persona_consolidation")
        self.assertEqual(missing["status"], "missing")
        self.assertIn("fallback", missing["fallback_instruction"])

    def test_persona_distillation_prompt_reads_persona_skill_content(self) -> None:
        version = self._active_version_with_persona_skill_and_provider()
        client = CapturingJsonClient()
        service = PersonaAIService(self.database_url)
        service._active_distillation_client = lambda: client  # type: ignore[assignment]
        run = {
            "version_id": version["version_id"],
            "run_id": "run_persona_skill",
            "blogger_name": "测试博主",
            "profile": "测试博主是一名创作者。",
            "dialogue_samples": "测试博主：别急，马上。",
            "stage_json": "{}",
        }

        service._generate_from_distillation_run(
            run,
            [
                {
                    "content": "测试博主：别急，马上。",
                    "extraction": {"replyText": "别急，马上。", "quality": {"score": 0.8}},
                }
            ],
        )

        request_text = dumps(client.messages_by_call[0])
        self.assertIn("persona_style_extraction", request_text)
        self.assertIn("Role separation", request_text)

    def test_persona_distillation_prompt_reads_two_layer_persona_skill_contract(self) -> None:
        version = self._active_version_with_persona_skill_and_provider()
        client = CapturingJsonClient()
        service = PersonaAIService(self.database_url)
        service._active_distillation_client = lambda: client  # type: ignore[assignment]
        run = {
            "version_id": version["version_id"],
            "run_id": "run_two_layer_persona_skill",
            "blogger_name": "测试博主",
            "profile": "测试博主是一名创作者。",
            "dialogue_samples": "测试博主：别急，马上。",
            "stage_json": "{}",
        }

        service._generate_from_distillation_run(
            run,
            [
                {
                    "content": "测试博主：别急，马上。",
                    "extraction": {"replyText": "别急，马上。", "quality": {"score": 0.8}},
                }
            ],
        )

        request_text = dumps(client.messages_by_call[0])
        self.assertIn("publicPersona", request_text)
        self.assertIn("dailyPersonaCandidates", request_text)
        self.assertIn("sourceTreatment", request_text)
        self.assertIn("商业口播", request_text)
        self.assertIn("待人工确认", request_text)

    def test_persona_distillation_uses_deterministic_source_treatment_counts(self) -> None:
        version = self._active_version_with_persona_skill_and_provider()
        client = CapturingJsonClient()
        service = PersonaAIService(self.database_url)
        service._active_distillation_client = lambda: client  # type: ignore[assignment]
        normalized, _ = service._generate_from_distillation_run(
            {
                "version_id": version["version_id"],
                "run_id": "run_source_treatment",
                "blogger_name": "贱笑",
                "profile": "公开视频创作者。",
                "dialogue_samples": """
### 【自然互动】
**老婆**：你是不是又忘了？
**贱笑**：等下，听我解释。
### 【产品体验】
**贱笑**：（口播）大家点赞，这个产品现在免费试用。
### 【严肃场景】
**贱笑&老婆**：（合声）警钟长鸣，勿忘国耻。
""",
                "stage_json": "{}",
            },
            [],
        )

        treatment = normalized["persona_insights"]["sourceTreatment"]
        self.assertEqual(treatment["commercialReadCount"], 1)
        self.assertEqual(treatment["coSpeechCount"], 1)
        self.assertEqual(treatment["otherRoleCount"], 1)
        self.assertEqual(treatment["seriousSceneCount"], 1)
        self.assertIn("素材预处理统计", dumps(client.messages_by_call[0]))

    def test_normalized_persona_keeps_daily_candidates_pending_by_default(self) -> None:
        normalized = PersonaAIService(self.database_url)._normalize_generated_persona(
            {
                "persona_result": {
                    "identity": "公开视频创作者",
                    "dailyPersonaCandidates": [
                        {
                            "trait": "冲突时用玩笑缓和",
                            "confidence": "中",
                            "evidence": ["晚归场景"],
                            "risk": "可能是脚本表演",
                        }
                    ],
                },
                "persona_insights": {"sourceTreatment": {"commercialReadCount": 2}},
            },
            "贱笑",
        )

        candidate = normalized["persona_result"]["dailyPersonaCandidates"][0]
        self.assertTrue(candidate["candidate_id"].startswith("daily_trait_"))
        self.assertEqual(candidate["status"], "pending")
        self.assertEqual(normalized["persona_insights"]["sourceTreatment"]["commercialReadCount"], 2)

    def test_confirmed_persona_save_applies_only_accepted_daily_candidates_to_chat(self) -> None:
        version = self._active_version_with_persona_skill_and_provider()
        generated = _minimal_persona_ai_json()
        generated["persona_result"]["dailyPersonaCandidates"] = [
            {
                "candidate_id": "daily_trait_1",
                "trait": "冲突时先用玩笑缓和",
                "status": "accepted",
            },
            {
                "candidate_id": "daily_trait_2",
                "trait": "脚本桥段外推",
                "status": "pending",
            },
        ]
        saved = PersonaAIService(self.database_url).save(
            {
                "blogger_name": "贱笑",
                "profile": "公开视频创作者",
                "dialogue_samples": "贱笑：等下，听我解释。",
                **generated,
            }
        )

        self.assertEqual(
            saved["persona_result"]["acceptedDailyPersonaTraits"],
            ["冲突时先用玩笑缓和"],
        )
        persona = PersonaService(self.database_url).list_personas(version["version_id"])
        context = AgentService(self.database_url, LocalStubModelClient())._build_chat_persona_context(
            version["version_id"],
            persona,
        )
        self.assertIn("已确认日常人格：冲突时先用玩笑缓和", context)
        self.assertNotIn("脚本桥段外推", context)

    def test_confirm_distillation_run_accepts_reviewed_candidates_and_updates_saved_record(self) -> None:
        self._active_version_with_persona_skill_and_provider()
        service = PersonaAIService(self.database_url)
        run = service.create_distillation_run(
            {
                "blogger_name": "贱笑",
                "profile": "公开视频创作者",
                "dialogue_samples": "贱笑：等下，听我解释。",
            }
        )
        generated = _minimal_persona_ai_json()
        generated["persona_result"]["dailyPersonaCandidates"] = [
            {
                "candidate_id": "daily_trait_1",
                "trait": "冲突时先用玩笑缓和",
                "status": "pending",
            }
        ]
        service._update_run(
            run["run_id"],
            status="review_ready",
            stage="review_ready",
            progress=100,
            result_json=dumps(generated["persona_result"]),
            insights_json=dumps(generated["persona_insights"]),
        )
        reviewed = loads(dumps(generated), {})
        reviewed["persona_result"]["dailyPersonaCandidates"][0]["status"] = "accepted"

        confirmed = service.confirm_distillation_run(run["run_id"], reviewed)

        self.assertEqual(
            confirmed["save_result"]["persona_result"]["acceptedDailyPersonaTraits"],
            ["冲突时先用玩笑缓和"],
        )
        stored = service.get_distillation_run(run["run_id"])
        self.assertEqual(stored["status"], "saved")
        self.assertEqual(
            stored["persona_result"]["acceptedDailyPersonaTraits"],
            ["冲突时先用玩笑缓和"],
        )

    def test_confirm_distillation_run_remains_compatible_without_review_payload(self) -> None:
        self._active_version_with_persona_skill_and_provider()
        service = PersonaAIService(self.database_url)
        run = service.create_distillation_run(
            {
                "blogger_name": "贱笑",
                "profile": "公开视频创作者",
                "dialogue_samples": "贱笑：收到。",
            }
        )
        generated = _minimal_persona_ai_json()
        service._update_run(
            run["run_id"],
            status="review_ready",
            stage="review_ready",
            progress=100,
            result_json=dumps(generated["persona_result"]),
            insights_json=dumps(generated["persona_insights"]),
        )

        confirmed = service.confirm_distillation_run(run["run_id"])

        self.assertEqual(confirmed["status"], "saved")
        self.assertEqual(confirmed["save_result"]["persona_result"]["acceptedDailyPersonaTraits"], [])

    def test_persona_training_material_evaluator_separates_contamination_risks(self) -> None:
        metrics = evaluate_material_text(
            """
### 【场景一：自然互动】
**老婆**：你是不是又忘了？
**贱笑**：等下，听我解释。
### 【场景二：产品体验】
**贱笑**：（口播）大家点赞，一键三连，这个产品现在免费试用。
### 【场景三：纪念馆】
**贱笑**：（对镜头，语气庄重）勿忘国耻。
**贱笑&老婆**：（合声）警钟长鸣。
""",
            "贱笑",
            "fixture.md",
        )

        self.assertEqual(metrics["scene_count"], 3)
        self.assertEqual(metrics["turn_count"], 5)
        self.assertEqual(metrics["target_turn_count"], 4)
        self.assertEqual(metrics["other_role_count"], 1)
        self.assertGreaterEqual(metrics["commercial_read_count"], 1)
        self.assertGreaterEqual(metrics["camera_presentation_count"], 1)
        self.assertEqual(metrics["co_speech_count"], 1)
        self.assertGreaterEqual(metrics["serious_scene_count"], 1)
        self.assertEqual(
            validate_expectations(metrics, {"minimums": {"target_turn_count": 4, "co_speech_count": 1}}),
            [],
        )

    def test_persona_consolidation_prompt_reads_consolidation_skill_content(self) -> None:
        version = self._active_version_with_persona_skill_and_provider()
        client = CapturingJsonClient()
        service = PersonaAIService(self.database_url)
        service._active_distillation_client = lambda: client  # type: ignore[assignment]
        run = {
            "version_id": version["version_id"],
            "run_id": "run_persona_consolidation_skill",
            "blogger_name": "测试博主",
            "profile": "global consolidation",
            "dialogue_samples": "",
            "stage_json": dumps({"mode": "global_consolidation", "stats": {"confirmed_runs": 2}}),
        }

        service._generate_from_distillation_run(
            run,
            [
                {
                    "content": "第一批人设：短句接梗。",
                    "extraction": {"replyText": "短句接梗", "quality": {"score": 0.8}},
                }
            ],
        )

        request_text = dumps(client.messages_by_call[0])
        self.assertIn("persona-consolidation", request_text)
        self.assertIn("不要平均化所有批次", request_text)

    def test_dream_worker_prompts_read_three_dream_skill_files(self) -> None:
        version = self._active_version_with_persona_skill_and_provider()
        self._seed_synced_dream_observation(version["version_id"], "兄弟")
        base_client = self._mock_dream_organization_client()

        class CapturingDreamClient:
            def __init__(self) -> None:
                self.messages_by_call: list[list[dict[str, str]]] = []

            def complete(self, messages, safety):  # noqa: ANN001
                self.messages_by_call.append(messages)
                return base_client.complete(messages, safety)

        capture = CapturingDreamClient()
        dreams = DreamWorkerService(self.database_url)
        dreams._dream_organization_client = lambda: capture  # type: ignore[assignment]

        dreams.create_run({"curator_note": "测试 Skill 文件读取"})

        self.assertEqual(len(capture.messages_by_call), 3)
        self.assertIn("dream-memory-point-condensation", dumps(capture.messages_by_call[0]))
        self.assertIn("dream-persona-correction-judge", dumps(capture.messages_by_call[1]))
        self.assertIn("dream-skill-candidate-generator", dumps(capture.messages_by_call[2]))

    def test_v1_baseline_flow_persists_trace_and_snapshot(self) -> None:
        versions = VersionService(self.database_url)
        version = versions.create_version(
            {"version_id": "v1_0", "version_no": "V1.0", "version_name": "基础人设智能体版"}
        )
        versions.activate(version["version_id"])

        PersonaService(self.database_url).create_persona(
            {
                "version_id": version["version_id"],
                "profile_type": "basic",
                "content": "谨慎、自然，不编造经历。",
                "source": "test:user_provided",
            }
        )
        PromptService(self.database_url).save_prompt(
            {
                "version_id": version["version_id"],
                "prompt_type": "system_safety",
                "content": "药品问题不得给确定性结论。",
            }
        )
        memory = MemoryService(self.database_url)
        index = memory.ensure_index(version["version_id"], "core_persona", "核心人设")
        memory.create_memory_item(
            {
                "version_id": version["version_id"],
                "memory_index_id": index["memory_index_id"],
                "category": "core_persona",
                "topic": "药品边界",
                "content": "遇到药品问题先提醒咨询医生或药师。",
            }
        )

        chat = AgentService(self.database_url, LocalStubModelClient()).chat(
            {
                "version_id": version["version_id"],
                "channel": "test_console",
                "user_input": "这个药能不能吃？",
            }
        )

        self.assertEqual(chat["risk_level"], "high")
        self.assertTrue(chat["trace_id"].startswith("trace_"))
        self.assertGreaterEqual(len(chat["retrieved_memory_ids"]), 1)
        self.assertNotIn("explanation", chat)
        trace_log = None
        for path in self.chat_log_dir.glob("agent-chat-trace-*.jsonl"):
            for line in path.read_text(encoding="utf-8").splitlines():
                if chat["trace_id"] in line:
                    trace_log = loads(line, {})
                    break
            if trace_log:
                break
        self.assertIsNotNone(trace_log)
        self.assertEqual(trace_log["explanation"]["trace_id"], chat["trace_id"])
        self.assertGreaterEqual(len(trace_log["explanation"]["retrieved_memories"]), 1)
        self.assertEqual(trace_log["explanation"]["source_lineage"][1]["label"], "命中记忆")
        self.assertIn("不能直接", chat["response"])

        trace = ObservationService(self.database_url)
        observation = trace.create_observation(
            {
                "conversation_id": chat["conversation_id"],
                "event_type": "hallucination",
                "notes": "测试标注",
            }
        )
        self.assertEqual(observation["event_type"], "hallucination")

        snapshot = versions.create_snapshot(version["version_id"])
        self.assertEqual(snapshot["snapshot_type"], "v1_baseline")
        self.assertIn("persona_profiles", snapshot["snapshot_json"])
        self.assertIn("skill_registry", snapshot["snapshot_json"])
        with self.assertRaises(ServiceError) as ctx:
            versions.create_snapshot(version["version_id"])
        self.assertEqual(ctx.exception.code, "snapshot_exists")

    def test_production_cannot_use_stub_is_enforced_by_config(self) -> None:
        os.environ["APP_ENV"] = "production"
        os.environ["USE_LLM_STUB"] = "true"
        from aidream.config import get_settings

        with self.assertRaises(RuntimeError):
            get_settings()
        os.environ["APP_ENV"] = "development"

    def test_model_provider_config_masks_key_and_new_chat_requires_active_provider(self) -> None:
        versions = VersionService(self.database_url)
        version = versions.create_version(
            {"version_id": "v1_0", "version_no": "V1.0", "version_name": "基础人设智能体版"}
        )
        versions.activate(version["version_id"])

        providers = ModelProviderService(self.database_url)
        saved = providers.save_provider(
            {
                "provider_id": "openai",
                "provider_type": "openai",
                "display_name": "OpenAI",
                "base_url": "https://api.openai.com/v1/chat/completions",
                "api_key": "sk-test-1234",
                "model": "gpt-test",
            }
        )
        self.assertTrue(saved["configured"])
        self.assertEqual(saved["masked_key"], "****1234")
        self.assertNotIn("api_key", saved)

        listing = providers.list_providers()
        openai = next(item for item in listing["providers"] if item["provider_id"] == "openai")
        self.assertEqual(openai["masked_key"], "****1234")
        self.assertNotIn("api_key", openai)

        providers.clear_provider("openai")
        with self.assertRaises(ServiceError) as ctx:
            AgentService(self.database_url, LocalStubModelClient()).chat({"message": "你好"})
        self.assertEqual(ctx.exception.code, "model_provider_required")
        with connect(self.database_url) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM conversation_record").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM conversation_message").fetchone()[0], 0)

    def test_model_provider_saves_responses_options(self) -> None:
        providers = ModelProviderService(self.database_url)
        saved = providers.save_provider(
            {
                "provider_id": "gpt55-proxy",
                "provider_type": "custom",
                "display_name": "GPT-5.5 中转",
                "base_url": "https://api.86gamestore.com",
                "api_key": "sk-test-secret",
                "model": "gpt-5.5",
                "wire_api": "responses",
                "reasoning_effort": "xhigh",
                "disable_response_storage": True,
            }
        )
        active = providers.activate_provider("gpt55-proxy")

        self.assertEqual(saved["wire_api"], "responses")
        self.assertEqual(saved["reasoning_effort"], "xhigh")
        self.assertTrue(saved["disable_response_storage"])
        self.assertTrue(active["is_active"])

    def test_chat_context_sync_toggle_controls_memory_capture_and_reuses_conversation(self) -> None:
        versions = VersionService(self.database_url)
        version = versions.create_version(
            {"version_id": "v1_0", "version_no": "V1.0", "version_name": "基础人设智能体版"}
        )
        versions.activate(version["version_id"])
        agent = AgentService(self.database_url, LocalStubModelClient())

        first = agent.chat(
            {
                "version_id": version["version_id"],
                "channel": "test_console",
                "user_input": "这轮不要进记忆",
                "sync_context": False,
            }
        )
        self.assertFalse(first["context_sync_enabled"])
        self.assertEqual(first["memory_capture_status"], "skipped")

        with connect(self.database_url) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM observation_log").fetchone()[0], 0)
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM memory_item WHERE category = 'conversation_context'").fetchone()[0],
                0,
            )

        second = agent.chat(
            {
                "version_id": version["version_id"],
                "channel": "test_console",
                "conversation_id": first["conversation_id"],
                "user_input": "这轮可以同步上下文",
                "sync_context": True,
            }
        )
        self.assertEqual(second["conversation_id"], first["conversation_id"])
        self.assertTrue(second["context_sync_enabled"])
        self.assertEqual(second["memory_capture_status"], "captured")
        self.assertTrue(second["captured_memory_id"].startswith("mem_"))

        trace = ConversationService(self.database_url).trace(first["conversation_id"])
        self.assertEqual(len(trace["messages"]), 4)
        self.assertTrue(trace["conversation"]["context_sync_enabled"])
        with connect(self.database_url) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM observation_log").fetchone()[0], 1)
            memory = conn.execute(
                """
                SELECT * FROM memory_item
                WHERE category = 'conversation_context' AND source_conversation_id = ?
                """,
                (first["conversation_id"],),
            ).fetchone()
        self.assertIsNotNone(memory)

    def test_chat_speaker_identity_is_added_to_prompt_and_memory(self) -> None:
        versions = VersionService(self.database_url)
        version = versions.create_version(
            {"version_id": "v1_0", "version_no": "V1.0", "version_name": "基础人设智能体版"}
        )
        versions.activate(version["version_id"])
        PersonaService(self.database_url).create_persona(
            {
                "version_id": version["version_id"],
                "profile_type": "basic",
                "content": "贱笑：口语化、接梗强。",
                "source": "test",
            }
        )

        result = AgentService(self.database_url, LocalStubModelClient()).chat(
            {
                "version_id": version["version_id"],
                "channel": "test_console",
                "user_input": "你是不是怕老婆？",
                "speaker_identity": "兄弟",
                "sync_context": True,
            }
        )

        self.assertEqual(result["speaker_identity"], "兄弟")
        self.assertEqual(result["speaker_relationship"], "熟人朋友")
        with connect(self.database_url) as conn:
            trace_row = conn.execute(
                "SELECT request_json FROM model_trace WHERE conversation_id = ?",
                (result["conversation_id"],),
            ).fetchone()
            memory_row = conn.execute(
                "SELECT content FROM memory_item WHERE source_conversation_id = ?",
                (result["conversation_id"],),
            ).fetchone()
        request = loads(trace_row["request_json"])
        request_text = dumps(request)
        self.assertIn("当前对话者身份：兄弟", request_text)
        self.assertIn("关系类型：熟人朋友", request_text)
        self.assertIn("默认按真实聊天回，不写小作文", request_text)
        self.assertIn("最多约 80 个中文字", request_text)
        self.assertIn("当前身份：兄弟", memory_row["content"])
        self.assertEqual(_classify_chat_identity_relationship("妈妈"), "家庭成员")

    def test_dream_worker_creates_patch_from_synced_context_and_applies_memory(self) -> None:
        version = self._active_version_with_persona_skill_and_provider()
        self._seed_synced_dream_observation(version["version_id"], "兄弟")
        dreams = DreamWorkerService(self.database_url)
        dreams._dream_organization_client = lambda: self._mock_dream_organization_client()  # type: ignore[assignment]
        run = dreams.create_run({"curator_note": "???????????????"})
        self.assertEqual(run["status"], "ready")
        self.assertIsNotNone(run["patch"])
        patch = run["patch"]["patch"]
        self.assertEqual(run["summary"]["patch_status"], "generated")
        self.assertEqual(run["summary"]["remembered"]["memory_change_count"], len(patch["memory_changes"]))
        self.assertEqual(patch["organization"]["mode"], "ai")
        self.assertEqual(patch["organization"]["skill_key"], DREAM_MEMORY_ORGANIZATION_SKILL_KEY)
        self.assertEqual(len(patch["organization"].get("task_lineage", [])), 3)
        self.assertGreater(patch["organization"].get("total_latency_ms", 0), 0)
        self.assertIn("prompt_brief", patch["organization"]["task_lineage"][0])
        self.assertGreater(len(patch["brief_memory_points"]), 0)
        self.assertLess(len(patch["brief_memory_points"][0]), 60)
        self.assertTrue(patch["needs_persona_adjustment"])
        self.assertIn("????", patch["persona_judge_reason"])
        self.assertTrue(patch["needs_new_skill"])
        self.assertIn("????", patch["skill_judge_reason"])
        self.assertGreater(len(patch["skill_purpose"]), 0)
        self.assertGreater(len(patch["skill_test_plan"]), 0)
        self.assertEqual(patch["memory_changes"][0]["write_target"], "memory_item:dream_consolidated")
        self.assertEqual(patch["memory_changes"][0]["review_status"], "pending")
        self.assertLess(len(patch["memory_changes"][0]["content"]), 80)
        self.assertEqual(patch["new_skill_candidates"][0]["write_target"], "skill_candidate:sandbox")
        self.assertEqual(patch["new_skill_candidates"][0]["review_status"], "pending")
        self.assertIn("skill_purpose", patch["new_skill_candidates"][0])
        self.assertIn("application_scenarios", patch["new_skill_candidates"][0])
        memory_items = MemoryService(self.database_url).list_memory_items(version["version_id"])
        self.assertEqual(len(memory_items), 0)
        applied = dreams.apply_patch(run["patch_id"])
        self.assertEqual(applied["status"], "applied")
        memory_items = MemoryService(self.database_url).list_memory_items(version["version_id"])
        self.assertEqual(len(memory_items), 1)
        dream_logs = sorted(self.dream_log_dir.glob("agent-dream-trace-*.jsonl"))
        self.assertTrue(dream_logs)
        log_lines = [line for path in dream_logs for line in path.read_text(encoding="utf-8").splitlines() if run["run_id"] in line]
        self.assertTrue(log_lines)
        dream_log = loads(log_lines[-1], {})
        self.assertEqual(dream_log["trace_type"], "dream_run")
        self.assertEqual(dream_log["run_id"], run["run_id"])
        self.assertGreaterEqual(len(dream_log.get("task_lineage", [])), 3)

    def test_dream_worker_does_not_generate_skill_when_ai_says_no(self) -> None:
        version = self._active_version_with_persona_skill_and_provider()
        self._seed_synced_dream_observation(version["version_id"], "兄弟")
        dreams = DreamWorkerService(self.database_url)
        dreams._dream_organization_client = lambda: self._mock_dream_organization_client(needs_new_skill=False)  # type: ignore[assignment]
        run = dreams.create_run({"curator_note": "???????????????"})
        patch = run["patch"]["patch"]
        self.assertFalse(patch["needs_new_skill"])
        self.assertEqual(patch["skill_judge_reason"], "本次做梦没有生成skill。")
        self.assertEqual(patch["new_skill_candidates"], [])
        self.assertFalse(run["summary"]["needs_new_skill"])
        self.assertEqual(run["summary"]["skill_judge_reason"], "本次做梦没有生成skill。")
        self.assertEqual(patch["review_plan"]["skill"]["count"], 0)

    def test_v12_upgrade_preserves_v10_dream_history_and_is_idempotent(self) -> None:
        versions = VersionService(self.database_url)
        version = versions.create_version(
            {"version_id": "v1_0", "version_no": "V1.0", "version_name": "基础人设智能体版"}
        )
        versions.activate(version["version_id"])
        SkillService(self.database_url).register_skill(
            {
                "version_id": version["version_id"],
                "skill_key": PERSONA_STYLE_SKILL_KEY,
                "display_name": "人设语言风格提取",
                "skill_md_path": "skills/persona_style_extraction/SKILL.md",
                "status": "enabled",
            }
        )
        AgentService(self.database_url, LocalStubModelClient()).chat(
            {
                "version_id": version["version_id"],
                "channel": "test_console",
                "user_input": "兄弟今晚又催我了。",
                "speaker_identity": "兄弟",
                "sync_context": True,
            }
        )
        dreams = DreamWorkerService(self.database_url)
        dreams._dream_organization_client = lambda: self._mock_dream_organization_client()  # type: ignore[assignment]
        dreams.create_run({})
        with connect(self.database_url) as conn:
            before = conn.execute("SELECT COUNT(*) FROM dream_run WHERE version_id = 'v1_0'").fetchone()[0]

        upgrade_v12(self.database_url)
        upgrade_v12(self.database_url)

        self.assertEqual({item["version_no"] for item in versions.list_versions()}, {"V1.0", "V1.1", "V1.2"})
        self.assertEqual(versions.active_version()["version_no"], "V1.2")
        with connect(self.database_url) as conn:
            after = conn.execute("SELECT COUNT(*) FROM dream_run WHERE version_id = 'v1_0'").fetchone()[0]
            version_count = conn.execute("SELECT COUNT(*) FROM agent_version").fetchone()[0]
        self.assertEqual(before, after)
        self.assertEqual(version_count, 3)
        self.assertEqual(len(SkillService(self.database_url).list_skills("v1_2")), 1)

    def test_dream_persona_judge_can_skip_adjustment(self) -> None:
        version = self._active_version_with_persona_skill_and_provider()
        self._seed_synced_dream_observation(version["version_id"], "兄弟")
        dreams = DreamWorkerService(self.database_url)
        dreams._dream_organization_client = lambda: self._mock_dream_organization_client(needs_adjustment=False)  # type: ignore[assignment]
        run = dreams.create_run({"curator_note": "?????????????"})
        patch = run["patch"]["patch"]
        self.assertFalse(patch["needs_persona_adjustment"])
        self.assertEqual(patch["persona_adjustments"], [])
        self.assertIn("??????????", patch["persona_judge_reason"])

    def test_dream_worker_uses_configured_timeout_and_light_reasoning(self) -> None:
        providers = ModelProviderService(self.database_url)
        provider = providers.save_provider(
            {
                "provider_id": "dream-test",
                "provider_type": "custom",
                "display_name": "Dream Test",
                "base_url": "https://example.com",
                "api_key": "sk-test",
                "model": "test-model",
                "wire_api": "responses",
                "reasoning_effort": "xhigh",
                "disable_response_storage": False,
            }
        )
        providers.activate_provider(provider["provider_id"])

        dreams = DreamWorkerService(self.database_url, SimpleNamespace(llm_timeout_seconds=180))
        client = dreams._dream_organization_client()

        self.assertIsNotNone(client)
        self.assertEqual(client.config.timeout_seconds, 180)
        self.assertEqual(client.config.reasoning_effort, "low")
        self.assertTrue(client.config.disable_response_storage)

    def test_dream_worker_skips_over_skill_generation_failure(self) -> None:
        version = self._active_version_with_persona_skill_and_provider()
        self._seed_synced_dream_observation(version["version_id"], "兄弟")

        base_client = self._mock_dream_organization_client()

        class FlakyDreamClient:
            def complete(self, messages, safety):  # noqa: ANN001
                prompt_text = dumps(messages)
                if "dream_skill_candidate_generator" in prompt_text:
                    raise RuntimeError("simulated skill relay failure")
                return base_client.complete(messages, safety)

        dreams = DreamWorkerService(self.database_url, SimpleNamespace(llm_timeout_seconds=180))
        dreams._dream_organization_client = lambda: FlakyDreamClient()  # type: ignore[assignment]

        run = dreams.create_run({"curator_note": "测试 skill 失败降级"})
        patch = run["patch"]["patch"]

        self.assertEqual(run["status"], "ready")
        self.assertEqual(patch["organization"]["task_lineage"][2]["mode"], "fallback")
        self.assertIn("降级", patch["skill_judge_reason"])
        self.assertGreaterEqual(len(patch["new_skill_candidates"]), 0)

    def test_skill_candidate_sandbox_promote_and_chat_runtime(self) -> None:
        versions = VersionService(self.database_url)
        version = versions.create_version(
            {"version_id": "v1_2", "version_no": "V1.2", "version_name": "Skill 成长验证版"}
        )
        versions.activate(version["version_id"])
        AgentService(self.database_url, LocalStubModelClient()).chat(
            {
                "version_id": version["version_id"],
                "channel": "test_console",
                "user_input": "兄弟今晚又催我了。",
                "speaker_identity": "兄弟",
                "sync_context": True,
            }
        )
        dreams = DreamWorkerService(self.database_url)
        dreams._dream_organization_client = lambda: self._mock_dream_organization_client()  # type: ignore[assignment]
        first = dreams.create_run({})
        second = dreams.create_run({})
        first_candidate = first["patch"]["patch"]["new_skill_candidates"][0]
        self.assertEqual(second["status"], "skipped")
        self.assertEqual(second["summary"]["headline"], "没有新增聊天记录，本次没有重新处理")
        self.assertEqual(first_candidate["write_target"], "skill_candidate:sandbox")

        service = SkillCandidateService(self.database_url)
        candidate = service.get_candidate(first_candidate["candidate_id"])
        self.assertEqual(candidate["status"], "candidate")
        with self.assertRaises(ServiceError) as ctx:
            service.run_sandbox(candidate["candidate_id"])
        self.assertEqual(ctx.exception.code, "model_provider_required")

        class ComparisonModelClient:
            def complete(self, messages, safety):  # noqa: ANN001
                has_skill = "关系场景口吻适配已启用" in dumps(messages)
                content = "行行行，别催了，今晚到。" if has_skill else "我会按约定时间出席。"
                return ModelResult(
                    content=content,
                    provider="fake",
                    model="comparison-model",
                    latency_ms=1,
                    token_usage={},
                    is_stub=False,
                    raw_response={"candidate": has_skill},
                )

        service._active_model_client = lambda: ComparisonModelClient()  # type: ignore[method-assign]
        tested = service.run_sandbox(candidate["candidate_id"])
        self.assertEqual(tested["status"], "ready_for_review")
        comparison = tested["latest_sandbox"]["case_results"][0]
        self.assertNotEqual(comparison["baseline_response"], comparison["candidate_response"])

        promoted = service.promote(candidate["candidate_id"])
        self.assertEqual(promoted["status"], "enabled")
        self.assertEqual(promoted["registered_skill"]["skill_key"], CONVERSATION_STYLE_SKILL_KEY)

        chat = AgentService(self.database_url, LocalStubModelClient()).chat(
            {
                "version_id": version["version_id"],
                "channel": "test_console",
                "user_input": "今晚你还来不来？",
                "speaker_identity": "兄弟",
                "sync_context": True,
            }
        )
        self.assertEqual(chat["used_skills"], [CONVERSATION_STYLE_SKILL_KEY])
        logs = SkillService(self.database_url).list_call_logs(version["version_id"], CONVERSATION_STYLE_SKILL_KEY)
        self.assertEqual(logs[0]["caller"], "agent.chat")
        with connect(self.database_url) as conn:
            used = conn.execute(
                "SELECT used_skills FROM observation_log WHERE trace_id = ?", (chat["trace_id"],)
            ).fetchone()[0]
        self.assertEqual(loads(used), [CONVERSATION_STYLE_SKILL_KEY])


if __name__ == "__main__":
    unittest.main()
