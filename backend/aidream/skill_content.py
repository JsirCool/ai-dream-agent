from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from pathlib import Path

from .config import project_root


SKILL_CONTENT_PATHS: dict[str, str] = {
    "ai_dream_generation_orchestrator": "ai-dream-generation-orchestrator",
    "life_stage_simulation": "life-stage-simulation",
    "life_node_chat_context": "life-node-chat-context",
    "node_chat_memory_condensation": "node-chat-memory-condensation",
    "scoped_rag_evidence_composition": "scoped-rag-evidence-composition",
    "knowledge_mastery_evaluation": "knowledge-mastery-evaluation",
    "knowledge_pack_unlock": "knowledge-pack-unlock",
    "knowledge_pack_definition": "knowledge-pack-definition",
    "life_event_expansion": "life-event-expansion",
    "intervention_branch_simulation": "intervention-branch-simulation",
    "persona_style_extraction": "persona_style_extraction",
    "persona_consolidation": "persona-consolidation",
    "dream_memory_organization": "dream-memory-point-condensation",
    "dream_memory_point_condensation": "dream-memory-point-condensation",
    "dream_persona_correction_judge": "dream-persona-correction-judge",
    "dream_skill_candidate_generator": "dream-skill-candidate-generator",
}


@dataclass(frozen=True)
class SkillContent:
    skill_key: str
    skill_name: str
    status: str
    path: str
    content: str
    error: str = ""

    def to_prompt_dict(self) -> dict[str, str]:
        return asdict(self)


class SkillContentService:
    def __init__(self, skills_dir: Path | str | None = None, max_chars: int = 12000) -> None:
        configured = Path(skills_dir) if skills_dir is not None else self._configured_skills_dir()
        self.skills_dir = configured if configured.is_absolute() else project_root() / configured
        self.max_chars = max_chars

    def load(self, skill_key: str) -> SkillContent:
        normalized_key = self._normalize_key(skill_key)
        skill_name = SKILL_CONTENT_PATHS.get(normalized_key, skill_key.replace("_", "-"))
        path = self.skills_dir / skill_name / "SKILL.md"
        if not path.exists():
            return SkillContent(
                skill_key=normalized_key,
                skill_name=skill_name,
                status="missing",
                path=str(path),
                content="",
                error="SKILL.md not found",
            )
        try:
            content = path.read_text(encoding="utf-8")
        except OSError as exc:
            return SkillContent(
                skill_key=normalized_key,
                skill_name=skill_name,
                status="error",
                path=str(path),
                content="",
                error=str(exc),
            )
        return SkillContent(
            skill_key=normalized_key,
            skill_name=skill_name,
            status="loaded",
            path=str(path),
            content=content[: self.max_chars],
            error="",
        )

    def load_many(self, skill_keys: list[str]) -> list[SkillContent]:
        return [self.load(skill_key) for skill_key in skill_keys]

    def format_prompt_block(self, skill_keys: list[str]) -> str:
        sections: list[str] = []
        for skill in self.load_many(skill_keys):
            if skill.status == "loaded":
                body = skill.content
            else:
                body = f"Skill {skill.skill_name} 未加载，status={skill.status}，继续使用代码内置提示词兜底。"
            sections.append(
                "\n".join(
                    [
                        f"## {skill.skill_name}",
                        f"skill_key: {skill.skill_key}",
                        f"status: {skill.status}",
                        body,
                    ]
                )
            )
        return "\n\n".join(sections)

    @staticmethod
    def _normalize_key(skill_key: str) -> str:
        return skill_key.strip().replace("-", "_")

    @staticmethod
    def _configured_skills_dir() -> Path:
        configured = os.getenv("AIDREAM_SKILLS_DIR", "").strip()
        return Path(configured) if configured else project_root() / "skills"


class GenerationSkillService:
    def __init__(self, skills_dir: Path | str | None = None, max_chars: int = 12000) -> None:
        self.content = SkillContentService(skills_dir=skills_dir, max_chars=max_chars)

    def prompt_payload(self, skill_key: str) -> dict[str, str]:
        skill = self.content.load(skill_key)
        fallback_instruction = ""
        if skill.status != "loaded":
            fallback_instruction = (
                f"{skill.skill_name} 未加载，fallback 到代码内置 prompt；"
                "不要因为 Skill 缺失而中断用户流程。"
            )
        return {
            "skill_key": skill.skill_key,
            "skill_name": skill.skill_name,
            "status": skill.status,
            "path": skill.path,
            "content": skill.content,
            "error": skill.error,
            "fallback_instruction": fallback_instruction,
        }

    def instruction_text(self, skill_key: str) -> str:
        payload = self.prompt_payload(skill_key)
        if payload["status"] == "loaded":
            return "\n".join(
                [
                    f"## {payload['skill_name']}",
                    f"skill_key: {payload['skill_key']}",
                    payload["content"],
                ]
            )
        return "\n".join(
            [
                f"## {payload['skill_name']}",
                f"skill_key: {payload['skill_key']}",
                f"status: {payload['status']}",
                payload["fallback_instruction"],
            ]
        )
