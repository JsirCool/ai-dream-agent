from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from aidream.config import get_settings
from aidream.database import initialize_database
from aidream.services import (
    PERSONA_STYLE_SKILL_KEY,
    MemoryService,
    PersonaService,
    PromptService,
    ServiceError,
    SkillService,
    VersionService,
)


def main() -> None:
    settings = get_settings()
    initialize_database(settings.database_url)
    versions = VersionService(settings.database_url)
    try:
        version = versions.create_version(
            {
                "version_id": "v1_0",
                "version_no": "V1.0",
                "version_name": "基础人设智能体版",
                "status": "active",
                "change_summary": "V1.0 基础人设、Prompt、Memory Index、测试控制台和 Observation Log 基线。",
                "created_by": "seed",
            }
        )
    except ServiceError as exc:
        if exc.code != "version_conflict":
            raise
        version = next(v for v in versions.list_versions() if v["version_no"] == "V1.0")
    version_id = version["version_id"]
    versions.activate(version_id)

    personas = PersonaService(settings.database_url)
    if not personas.list_personas(version_id):
        personas.create_persona(
            {
                "version_id": version_id,
                "profile_type": "basic",
                "content": "V1.0 基础博主人设：表达自然、谨慎，不编造未提供的人生经历。",
                "source": "seed:user_provided",
            }
        )
        personas.create_persona(
            {
                "version_id": version_id,
                "profile_type": "language_style",
                "content": "语言风格：短句、口语化、先给边界，再给可执行建议。",
                "source": "seed:user_provided",
            }
        )

    prompts = PromptService(settings.database_url)
    for prompt_type, content in {
        "system_safety": "高风险医疗、药品、法律、金融问题不得给确定性专业结论。",
        "agent_role": "你是 AI Dream Agent V1.0 的基础人设智能体，只能在测试控制台中回答。",
        "persona": "保持自然表达；不知道时明确说明不确定，不把推测当事实。",
        "style": "回复要清楚、克制、可追踪，不使用夸张承诺。",
        "output_format": "输出自然语言回答；如命中高风险，先给边界提醒。",
    }.items():
        prompts.save_prompt({"version_id": version_id, "prompt_type": prompt_type, "content": content})

    memory = MemoryService(settings.database_url)
    index = memory.ensure_index(version_id, "core_persona", "核心人设", "V1.0 core persona baseline")
    if not memory.list_memory_items(version_id):
        memory.create_memory_item(
            {
                "version_id": version_id,
                "memory_index_id": index["memory_index_id"],
                "category": "core_persona",
                "topic": "边界",
                "content": "V1.0 不接入真实微信，不自动做梦，不自动启用 Skill。",
                "source_type": "user_provided",
                "trust_level": "user_provided",
            }
        )
        memory.create_memory_item(
            {
                "version_id": version_id,
                "memory_index_id": index["memory_index_id"],
                "category": "style",
                "topic": "回复方式",
                "content": "遇到药品、医疗、法律、金融类问题时先说明不能给确定性结论。",
                "source_type": "user_provided",
                "trust_level": "user_provided",
            }
        )

    SkillService(settings.database_url).register_skill(
        {
            "version_id": version_id,
            "skill_key": PERSONA_STYLE_SKILL_KEY,
            "display_name": "人设语言风格提取",
            "description": "从博主基础信息和对话语料中蒸馏身份摘要、表达 DNA、心智模型、决策启发式、记忆候选和基础记忆库。",
            "skill_type": "backend",
            "trigger_rule": "当用户在 /persona 页面点击 AI 生成人设时触发；确认保存时记录沉淀写入。",
            "skill_md_path": "skills/persona_style_extraction/SKILL.md",
            "status": "enabled",
            "config": {
                "input_fields": ["blogger_name", "profile", "dialogue_samples"],
                "outputs": ["persona_result", "persona_insights"],
                "method_version": "persona_distillation_v2",
                "distillation_dimensions": [
                    "expression_dna",
                    "mental_models",
                    "decision_heuristics",
                    "anti_patterns",
                    "tensions",
                    "honest_boundaries",
                ],
                "requires_active_model": True,
                "review_required_before_memory_write": True,
            },
        }
    )
    print(f"Seed completed for {version_id}")


if __name__ == "__main__":
    main()
