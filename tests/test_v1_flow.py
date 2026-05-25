from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from aidream.database import connect, initialize_database
from aidream.model_client import LocalStubModelClient, extract_responses_text, normalize_chat_completions_url, normalize_responses_url
from aidream.services import (
    PERSONA_STYLE_SKILL_KEY,
    AgentService,
    ConversationService,
    MemoryService,
    ModelProviderService,
    ObservationService,
    PersonaAIService,
    PersonaService,
    PromptService,
    ServiceError,
    SkillService,
    VersionService,
    _build_persona_source_chunks,
    _classify_chat_identity_relationship,
    _classify_trigger_relationship,
    _extract_chunk_signals,
)
from aidream.utils import dumps, loads


class V1FlowTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.database_url = f"sqlite:///{Path(self.tmp.name) / 'test.sqlite3'}"
        os.environ["DATABASE_URL"] = self.database_url
        os.environ["USE_LLM_STUB"] = "true"
        initialize_database(self.database_url)

    def tearDown(self) -> None:
        self.tmp.cleanup()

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

    def test_delete_conversation_removes_messages_observations_and_synced_memory(self) -> None:
        versions = VersionService(self.database_url)
        version = versions.create_version(
            {"version_id": "v1_0", "version_no": "V1.0", "version_name": "基础人设智能体版"}
        )
        versions.activate(version["version_id"])
        chat = AgentService(self.database_url, LocalStubModelClient()).chat(
            {
                "version_id": version["version_id"],
                "channel": "test_console",
                "user_input": "请记住这轮测试上下文",
                "sync_context": True,
            }
        )
        deleted = ConversationService(self.database_url).delete_conversation(chat["conversation_id"])
        self.assertTrue(deleted["deleted"])
        self.assertEqual(deleted["memory_items_deleted"], 1)
        with self.assertRaises(ServiceError) as ctx:
            ConversationService(self.database_url).trace(chat["conversation_id"])
        self.assertEqual(ctx.exception.code, "conversation_not_found")
        with connect(self.database_url) as conn:
            self.assertEqual(
                conn.execute(
                    "SELECT COUNT(*) FROM memory_item WHERE source_conversation_id = ?",
                    (chat["conversation_id"],),
                ).fetchone()[0],
                0,
            )
            self.assertEqual(
                conn.execute(
                    "SELECT COUNT(*) FROM observation_log WHERE conversation_id = ?",
                    (chat["conversation_id"],),
                ).fetchone()[0],
                0,
            )

    def test_openai_compatible_root_base_url_is_normalized(self) -> None:
        self.assertEqual(
            normalize_chat_completions_url("https://api.deepseek.com"),
            "https://api.deepseek.com/chat/completions",
        )
        self.assertEqual(
            normalize_chat_completions_url("https://api.openai.com/v1"),
            "https://api.openai.com/v1/chat/completions",
        )
        self.assertEqual(
            normalize_chat_completions_url("https://api.deepseek.com/chat/completions"),
            "https://api.deepseek.com/chat/completions",
        )
        self.assertEqual(
            normalize_responses_url("https://api.openai.com/v1"),
            "https://api.openai.com/v1/responses",
        )
        self.assertEqual(
            normalize_responses_url("https://api.86gamestore.com"),
            "https://api.86gamestore.com/v1/responses",
        )
        self.assertEqual(
            extract_responses_text(
                {
                    "output": [
                        {
                            "type": "message",
                            "content": [{"type": "output_text", "text": "连接成功"}],
                        }
                    ]
                }
            ),
            "连接成功",
        )

    def test_skill_registry_status_and_call_logs(self) -> None:
        versions = VersionService(self.database_url)
        version = versions.create_version(
            {"version_id": "v1_0", "version_no": "V1.0", "version_name": "基础人设智能体版"}
        )
        versions.activate(version["version_id"])

        skills = SkillService(self.database_url)
        skill = skills.register_skill(
            {
                "version_id": version["version_id"],
                "skill_key": PERSONA_STYLE_SKILL_KEY,
                "display_name": "人设语言风格提取",
                "skill_md_path": "skills/persona_style_extraction/SKILL.md",
                "description": "测试注册",
                "config": {"requires_active_model": True},
            }
        )
        self.assertEqual(skill["status"], "enabled")
        self.assertEqual(skill["config"]["requires_active_model"], True)
        self.assertEqual(len(skills.list_skills(version["version_id"])), 1)

        skills.set_status(version["version_id"], PERSONA_STYLE_SKILL_KEY, "disabled")
        with self.assertRaises(ServiceError) as ctx:
            skills.require_enabled(version["version_id"], PERSONA_STYLE_SKILL_KEY)
        self.assertEqual(ctx.exception.code, "skill_disabled")

        skills.set_status(version["version_id"], PERSONA_STYLE_SKILL_KEY, "enabled")
        call = skills.record_call(
            {
                "version_id": version["version_id"],
                "skill_key": PERSONA_STYLE_SKILL_KEY,
                "caller": "persona.generate",
                "status": "success",
                "input_summary": "blogger=贱笑",
                "output_summary": "style=2",
                "trace_id": "trace_test",
                "metadata": {"model": "test-model"},
            }
        )
        self.assertTrue(call["skill_call_id"].startswith("skillcall_"))
        logs = skills.list_call_logs(version["version_id"], PERSONA_STYLE_SKILL_KEY)
        self.assertEqual(len(logs), 1)
        self.assertEqual(logs[0]["metadata"]["model"], "test-model")

    def test_persona_generate_respects_disabled_skill_before_model_config(self) -> None:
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
                "status": "disabled",
            }
        )

        with self.assertRaises(ServiceError) as ctx:
            PersonaAIService(self.database_url).generate(
                {
                    "blogger_name": "贱笑",
                    "profile": "性格直接，表达幽默。",
                    "dialogue_samples": "用户：你好\n贱笑：哈哈，先说重点。",
                }
            )
        self.assertEqual(ctx.exception.code, "skill_disabled")

    def test_persona_distillation_run_records_chunks(self) -> None:
        version = self._active_version_with_persona_skill_and_provider()
        run = PersonaAIService(self.database_url).create_distillation_run(
            {
                "blogger_name": "贱笑",
                "profile": "出生地未知。性格直接，表达轻松，内容领域是自媒体观察。",
                "dialogue_samples": "用户：怎么提高内容质量？\n贱笑：先说重点，别端着，先把一个观点讲清楚。\n用户：脚本怎么写？\n贱笑：直接从普通人的真实场景切进去。",
            }
        )

        self.assertEqual(run["version_id"], version["version_id"])
        self.assertEqual(run["status"], "queued")
        self.assertGreaterEqual(run["chunk_count"], 2)
        self.assertEqual(len(run["source_chunks"]), run["chunk_count"])
        self.assertEqual(run["source_chunks"][0]["status"], "pending")
        self.assertIn(run["source_chunks"][0]["source_type"], {"profile", "target_dialogue", "trigger_response", "dialogue"})

    def test_persona_dialogue_chunks_separate_target_and_triggers(self) -> None:
        chunks = _build_persona_source_chunks(
            "贱笑是目标博主。",
            """
### 【场景一：灵魂拷问】
**老婆**：你有没有跟前女友逛过家具？
**贱笑**：你想听真话还是假话？不是不是，听我解释！
**路人**：嫂子好。
**贱笑**：哎嫂子，你看这个怎么样啊，哈哈哈。
""",
            "贱笑",
        )

        source_types = {chunk["source_type"] for chunk in chunks}
        self.assertIn("target_dialogue", source_types)
        self.assertIn("trigger_response", source_types)

        target_chunk = next(chunk for chunk in chunks if chunk["source_type"] == "target_dialogue")
        trigger_chunk = next(chunk for chunk in chunks if chunk["source_type"] == "trigger_response")
        self.assertIn("贱笑：你想听真话还是假话", target_chunk["content"])
        self.assertNotIn("老婆：你有没有", target_chunk["content"])
        self.assertIn("触发：老婆（亲密关系）：你有没有", trigger_chunk["content"])

        extraction = _extract_chunk_signals(trigger_chunk["content"], "trigger_response", "贱笑")
        self.assertGreaterEqual(len(extraction["targetUtterances"]), 1)
        self.assertGreaterEqual(len(extraction["triggerResponsePairs"]), 1)
        self.assertEqual(extraction["triggerResponsePairs"][0]["relationshipType"], "亲密关系")
        self.assertTrue(any(item["triggerType"] == "亲密关系调侃或灵魂拷问" for item in extraction["interactionPatterns"]))
        self.assertIn("已按目标人物台词与其他角色触发语分离", extraction["roleSeparation"])

    def test_trigger_relationship_classification_handles_friends_and_public_roles(self) -> None:
        self.assertEqual(_classify_trigger_relationship("朋友A", "你这也太怂了吧？"), "熟人朋友")
        self.assertEqual(_classify_trigger_relationship("兄弟阿强", "今晚喝不喝？"), "熟人朋友")
        self.assertEqual(_classify_trigger_relationship("粉丝", "你是不是那个拍视频的？"), "公共互动")
        self.assertEqual(_classify_trigger_relationship("导购", "这个洗衣机很适合你。"), "服务场景")

        chunks = _build_persona_source_chunks(
            "贱笑是目标博主。",
            """
### 场景：朋友聚会
**朋友A**：你这也太怂了吧？
**贱笑**：不是我怂，我这是战术性观察，懂不懂？
**兄弟阿强**：今晚喝不喝？
**贱笑**：喝什么喝，我现在是养生局。
""",
            "贱笑",
        )
        trigger_chunk = next(chunk for chunk in chunks if chunk["source_type"] == "trigger_response")
        extraction = _extract_chunk_signals(trigger_chunk["content"], "trigger_response", "贱笑")

        relationships = {pair["relationshipType"] for pair in extraction["triggerResponsePairs"]}
        self.assertIn("熟人朋友", relationships)
        self.assertTrue(any(item["relationshipType"] == "熟人朋友" for item in extraction["interactionPatterns"]))

    def test_persona_distillation_worker_recovers_interrupted_runs(self) -> None:
        self._active_version_with_persona_skill_and_provider()
        service = PersonaAIService(self.database_url)
        run = service.create_distillation_run(
            {
                "blogger_name": "贱笑",
                "profile": "性格直接。内容领域是自媒体观察。",
                "dialogue_samples": "贱笑：先说重点，别端着。",
            }
        )
        with connect(self.database_url) as conn:
            conn.execute(
                """
                UPDATE persona_distillation_run
                SET status = 'synthesizing', stage = 'synthesizing', progress = 70
                WHERE run_id = ?
                """,
                (run["run_id"],),
            )
            conn.execute(
                "UPDATE persona_source_chunk SET status = 'extracted' WHERE run_id = ?",
                (run["run_id"],),
            )
            conn.commit()

        recovered = service.resume_distillation_runs(start_workers=False)
        resumed = service.get_distillation_run(run["run_id"])

        self.assertEqual(recovered["resumed_count"], 1)
        self.assertEqual(resumed["status"], "queued")
        self.assertEqual(resumed["progress"], 0)
        self.assertTrue(all(chunk["status"] == "pending" for chunk in resumed["source_chunks"]))
        self.assertEqual(service.distillation_worker_status()["queued_runs"], 1)

    def test_persona_distillation_retry_failed_run_requeues_without_worker(self) -> None:
        self._active_version_with_persona_skill_and_provider()
        service = PersonaAIService(self.database_url)
        run = service.create_distillation_run(
            {
                "blogger_name": "贱笑",
                "profile": "性格直接。内容领域是自媒体观察。",
                "dialogue_samples": "贱笑：先说重点，别端着。",
            }
        )
        with connect(self.database_url) as conn:
            conn.execute(
                """
                UPDATE persona_distillation_run
                SET status = 'failed', stage = 'failed', progress = 100, error_message = 'read timeout'
                WHERE run_id = ?
                """,
                (run["run_id"],),
            )
            conn.commit()

        retried = service.retry_distillation_run(run["run_id"], start_worker=False)

        self.assertEqual(retried["status"], "queued")
        self.assertEqual(retried["progress"], 0)
        self.assertEqual(retried["error_message"], "")
        self.assertIn("重新排队", retried["stage_detail"]["message"])

    def test_persona_distillation_confirm_saves_review_ready_run(self) -> None:
        self._active_version_with_persona_skill_and_provider()
        service = PersonaAIService(self.database_url)
        run = service.create_distillation_run(
            {
                "blogger_name": "贱笑",
                "profile": "性格直接。内容领域是自媒体观察。",
                "dialogue_samples": "贱笑：先说重点，别端着。",
            }
        )
        persona_result = {
            "identity": "贱笑：直接、轻松，先把观点说清楚。",
            "character": ["直接"],
            "style": ["先结论后展开"],
            "preferences": ["生活观察"],
            "mentalModels": [],
            "decisionHeuristics": [],
            "antiPatterns": [],
            "tensions": [],
            "boundaries": ["不要补未提供的家庭背景"],
            "memoryCandidates": ["从普通人真实场景切入观点"],
        }
        persona_insights = {
            "languageStyle": {
                "tone": ["轻松"],
                "patterns": ["先结论"],
                "emotions": [],
                "rhythm": "短句开头",
                "forbidden": ["宏大空话"],
                "sentenceFingerprint": {},
                "signaturePhrases": ["先说重点"],
                "styleTags": ["口语"],
            },
            "memoryIndex": [{"category": "表达方式", "keywords": ["先结论"], "importance": "高", "sourceSummary": "对话样本"}],
            "baseMemory": {"background": "用户提供资料", "domain": "自媒体", "values": [], "commonTopics": [], "interactionStyle": "直接"},
            "qualityChecklist": {"mentalModelsCount": "0", "evidenceCoverage": "基础覆盖", "uncertaintyNotes": [], "sourceWarnings": []},
        }
        with connect(self.database_url) as conn:
            conn.execute(
                """
                UPDATE persona_distillation_run
                SET status = 'review_ready', stage = 'review_ready', progress = 100,
                    result_json = ?, insights_json = ?
                WHERE run_id = ?
                """,
                (dumps(persona_result), dumps(persona_insights), run["run_id"]),
            )
            conn.commit()

        confirmed = service.confirm_distillation_run(run["run_id"])
        self.assertEqual(confirmed["status"], "saved")
        self.assertEqual(service.current()["name"], "贱笑")
        insights = service.insights()
        self.assertEqual(insights["latestRun"]["status"], "saved")
        self.assertGreaterEqual(len(insights["sourceChunks"]), 1)

    def test_persona_consolidation_run_uses_saved_batches_and_memory(self) -> None:
        self._active_version_with_persona_skill_and_provider()
        service = PersonaAIService(self.database_url)

        batches = [
            (
                "性格直接。内容领域是自媒体观察。",
                "老婆：你是不是嘴硬？\n贱笑：不是，我这是在认真分析问题。",
                {
                    "identity": "贱笑：直接、嘴硬但会接梗。",
                    "character": ["嘴硬", "接梗"],
                    "style": ["先否认再解释"],
                    "preferences": ["生活观察"],
                    "mentalModels": [],
                    "decisionHeuristics": [],
                    "interactionPatterns": [
                        {
                            "relationshipType": "亲密关系",
                            "triggerType": "亲密关系调侃",
                            "responseMode": "先嘴硬否认，再顺着对方节奏接梗。",
                            "evidence": ["不是，我这是在认真分析问题。"],
                            "confidence": "高",
                        }
                    ],
                    "antiPatterns": [],
                    "tensions": [],
                    "boundaries": ["不要编造家庭背景"],
                    "memoryCandidates": ["面对亲密关系调侃时容易嘴硬接梗"],
                },
            ),
            (
                "表达轻松，常从普通人场景切入。",
                "兄弟：你这也太怂了吧？\n贱笑：你懂不懂，这叫理性判断。",
                {
                    "identity": "贱笑：轻松、嘴硬，会用普通人视角解释。",
                    "character": ["轻松", "自我解释"],
                    "style": ["用反问和解释接住调侃"],
                    "preferences": ["普通人场景"],
                    "mentalModels": [
                        {
                            "name": "普通人视角",
                            "summary": "先把问题落到普通人的真实反应。",
                            "evidence": ["这叫理性判断"],
                            "usage": "回应朋友调侃或解释选择时使用。",
                            "limitation": "事实不足时不能补背景。",
                            "confidence": "中",
                        }
                    ],
                    "decisionHeuristics": [],
                    "interactionPatterns": [
                        {
                            "relationshipType": "熟人朋友",
                            "triggerType": "朋友互怼",
                            "responseMode": "用嘴硬解释和反问接住朋友调侃。",
                            "evidence": ["你懂不懂，这叫理性判断。"],
                            "confidence": "高",
                        }
                    ],
                    "antiPatterns": [],
                    "tensions": [],
                    "boundaries": ["不要学其他角色口吻"],
                    "memoryCandidates": ["面对兄弟互怼时用解释和反问接梗"],
                },
            ),
        ]
        persona_insights = {
            "languageStyle": {
                "tone": ["轻松"],
                "patterns": ["先否认再解释"],
                "emotions": ["被调侃时轻微破防"],
                "rhythm": "短句反击后补解释",
                "forbidden": ["宏大空话"],
                "sentenceFingerprint": {},
                "signaturePhrases": ["你懂不懂"],
                "styleTags": ["口语", "接梗"],
            },
            "memoryIndex": [{"category": "表达方式", "keywords": ["嘴硬"], "importance": "高", "sourceSummary": "对话样本"}],
            "baseMemory": {"background": "用户提供资料", "domain": "自媒体", "values": [], "commonTopics": ["生活观察"], "interactionStyle": "直接接梗"},
            "qualityChecklist": {"mentalModelsCount": "1", "evidenceCoverage": "基础覆盖", "uncertaintyNotes": [], "sourceWarnings": []},
        }

        for profile, dialogue, persona_result in batches:
            run = service.create_distillation_run(
                {"blogger_name": "贱笑", "profile": profile, "dialogue_samples": dialogue}
            )
            with connect(self.database_url) as conn:
                conn.execute(
                    """
                    UPDATE persona_distillation_run
                    SET status = 'review_ready', stage = 'review_ready', progress = 100,
                        result_json = ?, insights_json = ?
                    WHERE run_id = ?
                    """,
                    (dumps(persona_result), dumps(persona_insights), run["run_id"]),
                )
                conn.commit()
            service.confirm_distillation_run(run["run_id"])

        consolidation = service.create_consolidation_run()
        source_types = {chunk["source_type"] for chunk in consolidation["source_chunks"]}

        self.assertEqual(consolidation["status"], "queued")
        self.assertEqual(consolidation["blogger_name"], "贱笑")
        self.assertEqual(consolidation["stage_detail"]["mode"], "global_consolidation")
        self.assertGreaterEqual(consolidation["chunk_count"], 3)
        self.assertIn("consolidation_summary", source_types)
        self.assertIn("consolidation_memory", source_types)

    def test_persona_distillation_contract_preserves_thinking_fields(self) -> None:
        generated = PersonaAIService(self.database_url)._normalize_generated_persona(
            {
                "persona_result": {
                    "identity": "贱笑：直接、轻松，先把观点说清楚。",
                    "character": ["直接", "自嘲"],
                    "style": ["先结论后展开"],
                    "preferences": ["生活观察"],
                    "mentalModels": [
                        {
                            "name": "先说重点",
                            "summary": "回答时优先给结论，再补背景。",
                            "evidence": ["多次先给结论", "解释前先提醒重点"],
                            "usage": "用户问建议或选题时先给判断。",
                            "limitation": "需要事实核验的问题不能直接断言。",
                            "confidence": "high",
                        }
                    ],
                    "decisionHeuristics": [
                        {
                            "rule": "如果内容太散，先压成一个观点。",
                            "scenario": "短视频脚本构思",
                            "evidence": ["要求先说重点"],
                            "confidence": "中",
                        }
                    ],
                    "interactionPatterns": [
                        {
                            "relationshipType": "亲密关系",
                            "triggerType": "亲密关系调侃",
                            "responseMode": "先嘴硬否认，再接梗破防",
                            "evidence": ["等下等下，不是这个意思"],
                            "confidence": "medium",
                        }
                    ],
                    "antiPatterns": ["不要端着说教"],
                    "tensions": [{"tension": "真诚 vs 调侃", "evidence": ["会自嘲"], "handling": "先真诚后轻轻调侃"}],
                    "boundaries": ["资料不足时不要补家庭背景"],
                    "memoryCandidates": ["喜欢从生活细节切入观点"],
                },
                "persona_insights": {
                    "languageStyle": {
                        "tone": ["轻松"],
                        "patterns": ["先结论"],
                        "emotions": ["克制幽默"],
                        "rhythm": "短句开头，后面补解释",
                        "forbidden": ["宏大空话"],
                        "sentenceFingerprint": {
                            "avgSentenceLength": "偏短",
                            "questionRatio": "低",
                            "analogyDensity": "中",
                            "firstPersonUsage": "中",
                            "certaintyLevel": "中",
                            "transitionHabits": "常用但是/不过",
                        },
                        "signaturePhrases": ["先说重点"],
                        "styleTags": ["口语", "具体"],
                    },
                    "memoryIndex": [{"category": "表达方式", "keywords": ["先结论"], "importance": "high", "sourceSummary": "对话反复出现"}],
                    "baseMemory": {
                        "background": "用户提供的博主资料",
                        "domain": "自媒体内容",
                        "values": ["真实"],
                        "commonTopics": ["短视频脚本"],
                        "interactionStyle": "像朋友一样直接交流",
                    },
                    "distillationMethod": {
                        "sourceMode": "用户粘贴资料",
                        "evidenceQuality": "中",
                        "phases": ["资料拆分", "表达DNA", "心智模型验证"],
                        "tripleVerification": "资料较少，只能部分验证",
                        "roleSeparation": "只学习贱笑台词，其他角色作为触发器",
                    },
                    "qualityChecklist": {
                        "mentalModelsCount": "1",
                        "evidenceCoverage": "覆盖表达和部分判断方式",
                        "uncertaintyNotes": ["无法证明长期稳定性"],
                        "sourceWarnings": ["缺少长视频语料"],
                    },
                },
            },
            "贱笑",
        )

        self.assertEqual(generated["persona_result"]["mentalModels"][0]["confidence"], "高")
        self.assertEqual(generated["persona_result"]["decisionHeuristics"][0]["rule"], "如果内容太散，先压成一个观点。")
        self.assertEqual(generated["persona_result"]["interactionPatterns"][0]["confidence"], "中")
        self.assertEqual(generated["persona_insights"]["languageStyle"]["sentenceFingerprint"]["avgSentenceLength"], "偏短")
        self.assertIn("心智模型验证", generated["persona_insights"]["distillationMethod"]["phases"])
        self.assertIn("只学习贱笑台词", generated["persona_insights"]["distillationMethod"]["roleSeparation"])
        self.assertIn("缺少长视频语料", generated["persona_insights"]["qualityChecklist"]["sourceWarnings"])

    def test_persona_save_writes_distilled_memory_indexes(self) -> None:
        versions = VersionService(self.database_url)
        version = versions.create_version(
            {"version_id": "v1_0", "version_no": "V1.0", "version_name": "基础人设智能体版"}
        )
        versions.activate(version["version_id"])

        persona_result = {
            "identity": "贱笑：直接、轻松，先把观点说清楚。",
            "character": ["直接"],
            "style": ["先结论后展开"],
            "preferences": ["生活观察"],
            "mentalModels": [
                {
                    "name": "先说重点",
                    "summary": "回答时优先给结论。",
                    "evidence": ["多次先给结论"],
                    "usage": "用户问建议时先给判断。",
                    "limitation": "事实不足时不硬断言。",
                    "confidence": "高",
                }
            ],
            "decisionHeuristics": [
                {"rule": "先压成一个观点", "scenario": "脚本构思", "evidence": ["对话样本"], "confidence": "中"}
            ],
            "interactionPatterns": [
                        {
                            "relationshipType": "亲密关系",
                            "triggerType": "亲密关系调侃",
                            "responseMode": "先否认解释，再顺着接梗",
                            "evidence": ["不是不是，听我解释"],
                    "confidence": "中",
                }
            ],
            "antiPatterns": ["不要端着说教"],
            "tensions": [{"tension": "真诚 vs 调侃", "evidence": ["会自嘲"], "handling": "先真诚后调侃"}],
            "boundaries": ["不要补未提供的家庭背景"],
            "memoryCandidates": ["从生活细节切入观点"],
        }
        persona_insights = {
            "languageStyle": {
                "tone": ["轻松"],
                "patterns": ["先结论"],
                "emotions": [],
                "rhythm": "短句开头",
                "forbidden": ["宏大空话"],
                "sentenceFingerprint": {"avgSentenceLength": "偏短"},
                "signaturePhrases": ["先说重点"],
                "styleTags": ["口语"],
            },
            "memoryIndex": [],
            "baseMemory": {"background": "用户提供资料", "domain": "自媒体", "values": [], "commonTopics": [], "interactionStyle": "直接"},
        }

        saved = PersonaAIService(self.database_url).save(
            {
                "blogger_name": "贱笑",
                "profile": "性格直接。",
                "dialogue_samples": "贱笑：先说重点。",
                "persona_result": persona_result,
                "persona_insights": persona_insights,
            }
        )

        self.assertTrue(saved["ok"])
        indexes = {item["index_key"] for item in MemoryService(self.database_url).list_indexes(version["version_id"])}
        self.assertIn("mental_models", indexes)
        self.assertIn("decision_heuristics", indexes)
        self.assertIn("interaction_patterns", indexes)
        self.assertIn("persona_boundaries", indexes)
        logs = SkillService(self.database_url).list_call_logs(version["version_id"], PERSONA_STYLE_SKILL_KEY)
        self.assertEqual(logs[0]["metadata"]["mental_model_count"], 1)
        self.assertEqual(logs[0]["metadata"]["interaction_pattern_count"], 1)
        current = PersonaAIService(self.database_url).current()
        self.assertTrue(current["configured"])
        self.assertEqual(current["name"], "贱笑")

    def test_persona_current_falls_back_to_confirmed_basic_profile(self) -> None:
        versions = VersionService(self.database_url)
        version = versions.create_version(
            {"version_id": "v1_0", "version_no": "V1.0", "version_name": "基础人设智能体版"}
        )
        versions.activate(version["version_id"])
        PersonaService(self.database_url).create_persona(
            {
                "version_id": version["version_id"],
                "profile_type": "basic",
                "content": "贱笑：一个表达直接的自媒体博主。",
                "source": "ai_generated:confirmed",
            }
        )

        current = PersonaAIService(self.database_url).current()
        self.assertTrue(current["configured"])
        self.assertEqual(current["name"], "贱笑")


if __name__ == "__main__":
    unittest.main()
