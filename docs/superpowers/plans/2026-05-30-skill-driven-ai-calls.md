# Skill Driven AI Calls Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make backend AI generation calls read project Skill files instead of relying only on hardcoded prompts.

**Architecture:** Add a small Skill prompt adapter on top of `SkillContentService`, keep existing prompts as fallback, and migrate high-value AI calls incrementally. Missing `SKILL.md` files must not crash a user flow; they are included as `missing` metadata in the model request so traces stay auditable.

**Tech Stack:** Python backend, unittest, SQLite test database, project-local `skills/*/SKILL.md`.

---

### Task 1: Add Missing Runtime Skill Files

**Files:**
- Create: `skills/dream-memory-point-condensation/SKILL.md`
- Create: `skills/dream-persona-correction-judge/SKILL.md`
- Create: `skills/dream-skill-candidate-generator/SKILL.md`
- Create: `skills/persona-consolidation/SKILL.md`
- Modify: `backend/aidream/skill_content.py`

- [ ] **Step 1: Create concise Skill files**

Each Skill file must contain frontmatter, input rules, boundary rules, output contract, and quality checks.

- [ ] **Step 2: Add path mappings**

Add mappings for:

```python
"dream_memory_point_condensation": "dream-memory-point-condensation",
"dream_persona_correction_judge": "dream-persona-correction-judge",
"dream_skill_candidate_generator": "dream-skill-candidate-generator",
"persona_consolidation": "persona-consolidation",
```

### Task 2: Add a Reusable Prompt Adapter

**Files:**
- Modify: `backend/aidream/skill_content.py`
- Test: `tests/test_v1_flow.py`

- [ ] **Step 1: Write failing tests**

Add tests for:

```python
service = GenerationSkillService()
payload = service.prompt_payload("persona_consolidation")
self.assertEqual(payload["skill_key"], "persona_consolidation")
self.assertIn("persona-consolidation", payload["skill_name"])
self.assertEqual(payload["status"], "loaded")
```

And missing Skill fallback:

```python
service = GenerationSkillService(skills_dir=Path(self.tmp.name) / "empty")
payload = service.prompt_payload("persona_consolidation")
self.assertEqual(payload["status"], "missing")
```

- [ ] **Step 2: Implement minimal adapter**

Expose:

```python
class GenerationSkillService:
    def prompt_payload(self, skill_key: str) -> dict[str, str]: ...
    def instruction_text(self, skill_key: str) -> str: ...
```

### Task 3: Migrate Persona AI Prompts

**Files:**
- Modify: `backend/aidream/services.py`
- Test: `tests/test_v1_flow.py`

- [ ] **Step 1: Write failing prompt tests**

Patch the active model client, run `_generate_from_distillation_run()` and `_generate_from_consolidation_run()`, then assert request text includes:

```text
persona_style_extraction
persona_consolidation
```

- [ ] **Step 2: Inject Skill payloads**

Add `skill_context` to the user JSON and make system instructions say the model must prefer that Skill while keeping the old prompt as fallback.

### Task 4: Migrate Dream Worker AI Prompts

**Files:**
- Modify: `backend/aidream/services.py`
- Test: `tests/test_v1_flow.py`

- [ ] **Step 1: Write failing dream prompt tests**

Run `DreamWorkerService.create_run()` with a capturing dream client and assert the three calls include:

```text
dream-memory-point-condensation
dream-persona-correction-judge
dream-skill-candidate-generator
```

- [ ] **Step 2: Inject Skill payloads into three dream prompt payloads**

Add `skill_context` next to the existing `skill` field for memory, persona judge, and skill candidate generation.

### Task 5: Verification

**Files:**
- Test: `tests/test_v1_flow.py`
- Test: `tests/test_v13_life_tree_rag.py`

- [ ] **Step 1: Run focused tests**

```powershell
python -m unittest tests.test_v1_flow tests.test_v13_life_tree_rag
```

- [ ] **Step 2: Check fallback behavior**

Use an empty `AIDREAM_SKILLS_DIR` in at least one test and assert no crash plus `status == "missing"`.

- [ ] **Step 3: Inspect diff**

```powershell
git diff -- backend\aidream\skill_content.py backend\aidream\services.py tests\test_v1_flow.py
```
