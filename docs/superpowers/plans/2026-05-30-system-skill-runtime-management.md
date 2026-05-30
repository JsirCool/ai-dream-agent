# Runtime-backed System Skill Management Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the static browser-only system Skill editor with a backend-owned catalog whose saved overrides are read by the actual AI prompt runtime.

**Architecture:** `backend/aidream/skill_content.py` owns the canonical 15-Skill catalog, built-in file resolution, override file resolution, validation, save, and reset behavior. The web layer exposes a narrow catalog API. The React configuration panel loads that API dynamically and saves through it, so previews and AI calls share one effective Skill content source.

**Tech Stack:** Python standard library, existing `ThreadingHTTPServer` web layer, React, TypeScript, Node test runner, Vite.

---

## File Map

| File | Responsibility |
| --- | --- |
| `backend/aidream/skill_content.py` | Define the canonical runtime Skill catalog, read built-in or override content, save validated override files, and restore defaults. |
| `backend/aidream/web.py` | Expose list, save, and restore-default HTTP endpoints for system Skills. |
| `tests/test_v1_flow.py` | Lock catalog completeness, override runtime behavior, validation, and idempotent reset behavior. |
| `scripts/smoke.py` | Keep a durable smoke assertion that all expected runtime Skills remain exposed. |
| `frontend/src/lib/api.ts` | Add typed JSON helpers for `PATCH` and `DELETE`. |
| `frontend/src/pages/config/skillManagementModel.ts` | Convert backend API records into presentation models and build save/reset confirmations. |
| `frontend/src/pages/config/skillManagementModel.test.ts` | Lock mapping and confirmation behavior without depending on browser storage. |
| `frontend/src/pages/config/SkillManagementPanel.tsx` | Replace static definitions and `localStorage` with backend-loaded state and API-backed save/reset actions. |

## Runtime Contract

The backend catalog contains these 15 visible system Skills:

```text
ai_dream_generation_orchestrator
persona_style_extraction
persona_consolidation
life_stage_simulation
life_event_expansion
intervention_branch_simulation
life_node_chat_context
node_chat_memory_condensation
knowledge_pack_definition
knowledge_pack_unlock
knowledge_mastery_evaluation
scoped_rag_evidence_composition
dream_memory_organization
dream_persona_correction_judge
dream_skill_candidate_generator
```

The conceptual umbrella `dream_memory_refinement` is not a visible runtime Skill because no AI call loads a file with that key.

---

### Task 1: Add Backend Catalog And Override-aware Runtime Reads

**Files:**
- Modify: `tests/test_v1_flow.py`
- Modify: `backend/aidream/skill_content.py`

- [ ] **Step 1: Write failing service tests**

Add these tests near the existing `GenerationSkillService` coverage:

```python
def test_system_skill_catalog_lists_all_runtime_skills_without_conceptual_umbrella(self) -> None:
    from aidream.skill_content import SystemSkillService

    service = SystemSkillService(
        skills_dir=ROOT / "skills",
        overrides_dir=Path(self.tmp.name) / "skill_overrides",
    )
    keys = [item["skill_key"] for item in service.list_skills()["skills"]]

    self.assertEqual(len(keys), 15)
    self.assertIn("persona_style_extraction", keys)
    self.assertIn("dream_skill_candidate_generator", keys)
    self.assertNotIn("dream_memory_refinement", keys)

def test_system_skill_override_changes_runtime_payload_and_reset_restores_default(self) -> None:
    from aidream.skill_content import GenerationSkillService, SystemSkillService

    overrides_dir = Path(self.tmp.name) / "skill_overrides"
    system_skills = SystemSkillService(
        skills_dir=ROOT / "skills",
        overrides_dir=overrides_dir,
    )
    runtime = GenerationSkillService(
        skills_dir=ROOT / "skills",
        overrides_dir=overrides_dir,
    )

    saved = system_skills.save_override(
        "persona_style_extraction",
        {"content": "# Custom persona extraction\n\nUse reviewed traits only."},
    )
    loaded = runtime.prompt_payload("persona_style_extraction")

    self.assertTrue(saved["is_customized"])
    self.assertTrue(loaded["is_customized"])
    self.assertEqual(loaded["content"], "# Custom persona extraction\n\nUse reviewed traits only.")

    reset = system_skills.reset_override("persona_style_extraction")
    restored = runtime.prompt_payload("persona_style_extraction")

    self.assertFalse(reset["is_customized"])
    self.assertFalse(restored["is_customized"])
    self.assertIn("# persona_style_extraction", restored["content"])

def test_system_skill_override_rejects_unknown_empty_and_oversized_content(self) -> None:
    from aidream.skill_content import SystemSkillError, SystemSkillService

    service = SystemSkillService(
        skills_dir=ROOT / "skills",
        overrides_dir=Path(self.tmp.name) / "skill_overrides",
        max_override_chars=30,
    )

    with self.assertRaisesRegex(SystemSkillError, "Unknown system skill"):
        service.save_override("not_a_runtime_skill", {"content": "# invalid"})
    with self.assertRaisesRegex(SystemSkillError, "must not be empty"):
        service.save_override("life_stage_simulation", {"content": "  "})
    with self.assertRaisesRegex(SystemSkillError, "too long"):
        service.save_override("life_stage_simulation", {"content": "x" * 31})

def test_system_skill_reset_is_idempotent(self) -> None:
    from aidream.skill_content import SystemSkillService

    service = SystemSkillService(
        skills_dir=ROOT / "skills",
        overrides_dir=Path(self.tmp.name) / "skill_overrides",
    )

    first = service.reset_override("life_stage_simulation")
    second = service.reset_override("life_stage_simulation")

    self.assertFalse(first["is_customized"])
    self.assertFalse(second["is_customized"])
```

- [ ] **Step 2: Run the focused tests and verify they fail**

Run:

```powershell
python -m unittest tests.test_v1_flow.V1FlowTest.test_system_skill_catalog_lists_all_runtime_skills_without_conceptual_umbrella tests.test_v1_flow.V1FlowTest.test_system_skill_override_changes_runtime_payload_and_reset_restores_default tests.test_v1_flow.V1FlowTest.test_system_skill_override_rejects_unknown_empty_and_oversized_content tests.test_v1_flow.V1FlowTest.test_system_skill_reset_is_idempotent
```

Expected: failures because `SystemSkillService`, `SystemSkillError`, and override-aware constructor arguments do not exist.

- [ ] **Step 3: Add the canonical catalog and override-aware loader**

In `backend/aidream/skill_content.py`, add:

```python
@dataclass(frozen=True)
class SystemSkillDefinition:
    skill_key: str
    display_name: str
    category: str
    description: str
    trigger_rule: str


SYSTEM_SKILL_DEFINITIONS = [
    SystemSkillDefinition("ai_dream_generation_orchestrator", "AI Dream 生成编排", "生成编排", "统一组织人设生成阶段和输入输出。", "创建或更新人设生成任务时。"),
    SystemSkillDefinition("persona_style_extraction", "人设风格提取", "人设生成", "从训练素材中提取稳定表达风格和可审核特征。", "解析训练素材并形成待确认人设特征时。"),
    SystemSkillDefinition("persona_consolidation", "人设特征合并", "人设生成", "只把审核通过的特征合并到正式人设。", "用户确认训练素材提取结果后。"),
    SystemSkillDefinition("life_stage_simulation", "人生阶段模拟", "人生树", "根据节点上下文生成下一阶段小传。", "生成下一阶段或一路生成到工作时。"),
    SystemSkillDefinition("life_event_expansion", "阶段经历展开", "人生树", "把阶段小传展开为可查看的具体事件列表。", "查看或生成节点详细经历时。"),
    SystemSkillDefinition("intervention_branch_simulation", "干预分支模拟", "人生树", "把节点干预转换成新的分支起点和后续模拟上下文。", "从节点创建干预分支时。"),
    SystemSkillDefinition("life_node_chat_context", "节点对话上下文", "节点对话", "把对话限定到选中人生节点。", "进入人生树节点对话时。"),
    SystemSkillDefinition("node_chat_memory_condensation", "节点聊天记忆提炼", "节点对话", "只在同一节点内提炼可复用长期记忆。", "节点对话完成后沉淀记忆时。"),
    SystemSkillDefinition("knowledge_pack_definition", "知识包定义", "知识库", "约束知识包范围、来源和边界。", "创建或发布知识包时。"),
    SystemSkillDefinition("knowledge_pack_unlock", "知识包自动解锁", "知识库", "根据人物经历判断可以绑定的知识包。", "人生阶段更新后重新判断知识包时。"),
    SystemSkillDefinition("knowledge_mastery_evaluation", "知识掌握程度评估", "知识库", "根据经历评估知识掌握梯度。", "知识包解锁后评估节点掌握程度时。"),
    SystemSkillDefinition("scoped_rag_evidence_composition", "节点知识证据编排", "知识库", "只组合当前节点允许访问的检索证据。", "启用节点上下文的对话进行知识召回时。"),
    SystemSkillDefinition("dream_memory_organization", "做梦记忆整理", "做梦", "整理做梦阶段产生的记忆点。", "做梦阶段整理记忆时。"),
    SystemSkillDefinition("dream_persona_correction_judge", "梦境人设修正判断", "做梦", "判断梦境证据是否足以修正人设。", "做梦阶段判断长期影响时。"),
    SystemSkillDefinition("dream_skill_candidate_generator", "梦境 Skill 候选生成", "Skill 沉淀", "把稳定行为模式整理成候选 Skill。", "做梦阶段产生可复用行为能力时。"),
]

SYSTEM_SKILL_DEFINITION_BY_KEY = {item.skill_key: item for item in SYSTEM_SKILL_DEFINITIONS}


class SystemSkillError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
```

Extend `SkillContent`:

```python
@dataclass(frozen=True)
class SkillContent:
    skill_key: str
    skill_name: str
    status: str
    path: str
    content: str
    error: str = ""
    default_path: str = ""
    is_customized: bool = False

    def to_prompt_dict(self) -> dict[str, object]:
        return asdict(self)
```

Replace the `SkillContentService` constructor and path selection with:

```python
class SkillContentService:
    def __init__(
        self,
        skills_dir: Path | str | None = None,
        overrides_dir: Path | str | None = None,
        max_chars: int = 12000,
    ) -> None:
        configured = Path(skills_dir) if skills_dir is not None else self._configured_skills_dir()
        self.skills_dir = configured if configured.is_absolute() else project_root() / configured
        override_root = Path(overrides_dir) if overrides_dir is not None else project_root() / "data" / "system_skill_overrides"
        self.overrides_dir = override_root if override_root.is_absolute() else project_root() / override_root
        self.max_chars = max_chars

    def load(self, skill_key: str) -> SkillContent:
        normalized_key = self._normalize_key(skill_key)
        skill_name = SKILL_CONTENT_PATHS.get(normalized_key, skill_key.replace("_", "-"))
        default_path = self.skills_dir / skill_name / "SKILL.md"
        override_path = self._override_path(normalized_key) if normalized_key in SKILL_CONTENT_PATHS else None
        path = override_path if override_path is not None and override_path.exists() else default_path
        is_customized = override_path is not None and path == override_path
        if not path.exists():
            return SkillContent(
                skill_key=normalized_key,
                skill_name=skill_name,
                status="missing",
                path=str(path),
                content="",
                error="SKILL.md not found",
                default_path=str(default_path),
                is_customized=is_customized,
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
                default_path=str(default_path),
                is_customized=is_customized,
            )
        return SkillContent(
            skill_key=normalized_key,
            skill_name=skill_name,
            status="loaded",
            path=str(path),
            content=content[: self.max_chars],
            default_path=str(default_path),
            is_customized=is_customized,
        )

    def _override_path(self, skill_key: str) -> Path:
        root = self.overrides_dir.resolve()
        path = (root / skill_key / "SKILL.md").resolve()
        path.relative_to(root)
        return path
```

Extend `GenerationSkillService` as follows, and change the existing `prompt_payload()` return annotation from `dict[str, str]` to `dict[str, object]` because the runtime payload now contains `is_customized: bool`:

```python
class GenerationSkillService:
    def __init__(
        self,
        skills_dir: Path | str | None = None,
        overrides_dir: Path | str | None = None,
        max_chars: int = 12000,
    ) -> None:
        self.content = SkillContentService(
            skills_dir=skills_dir,
            overrides_dir=overrides_dir,
            max_chars=max_chars,
        )
```

Include `default_path` and `is_customized` in `GenerationSkillService.prompt_payload()`:

```python
            "default_path": skill.default_path,
            "is_customized": skill.is_customized,
```

- [ ] **Step 4: Add the write/reset service**

Append:

```python
class SystemSkillService:
    def __init__(
        self,
        skills_dir: Path | str | None = None,
        overrides_dir: Path | str | None = None,
        max_override_chars: int = 100_000,
    ) -> None:
        self.content = SkillContentService(
            skills_dir=skills_dir,
            overrides_dir=overrides_dir,
            max_chars=max_override_chars,
        )
        self.max_override_chars = max_override_chars

    def list_skills(self) -> dict[str, list[dict[str, object]]]:
        return {"skills": [self.get_skill(item.skill_key) for item in SYSTEM_SKILL_DEFINITIONS]}

    def get_skill(self, skill_key: str) -> dict[str, object]:
        definition = self._require_definition(skill_key)
        loaded = self.content.load(definition.skill_key)
        return {
            "skill_key": definition.skill_key,
            "display_name": definition.display_name,
            "category": definition.category,
            "description": definition.description,
            "trigger_rule": definition.trigger_rule,
            "runtime_status": loaded.status,
            "content": loaded.content,
            "error": loaded.error,
            "default_path": loaded.default_path,
            "active_path": loaded.path,
            "is_customized": loaded.is_customized,
        }

    def save_override(self, skill_key: str, payload: dict[str, object]) -> dict[str, object]:
        definition = self._require_definition(skill_key)
        content = payload.get("content")
        if not isinstance(content, str) or not content.strip():
            raise SystemSkillError(400, "invalid_system_skill_content", "System skill content must not be empty")
        if len(content) > self.max_override_chars:
            raise SystemSkillError(400, "system_skill_content_too_long", "System skill content is too long")
        path = self.content._override_path(definition.skill_key)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(content, encoding="utf-8")
        temporary.replace(path)
        return self.get_skill(definition.skill_key)

    def reset_override(self, skill_key: str) -> dict[str, object]:
        definition = self._require_definition(skill_key)
        path = self.content._override_path(definition.skill_key)
        if path.exists():
            path.unlink()
        return self.get_skill(definition.skill_key)

    @staticmethod
    def _require_definition(skill_key: str) -> SystemSkillDefinition:
        normalized = SkillContentService._normalize_key(skill_key)
        definition = SYSTEM_SKILL_DEFINITION_BY_KEY.get(normalized)
        if definition is None:
            raise SystemSkillError(404, "system_skill_not_found", f"Unknown system skill: {normalized}")
        return definition
```

- [ ] **Step 5: Run the focused tests and verify they pass**

Run the Step 2 command again.

Expected: `Ran 4 tests ... OK`.

- [ ] **Step 6: Commit the backend runtime service**

```powershell
git add backend/aidream/skill_content.py tests/test_v1_flow.py
git commit -m "feat: add runtime-backed system skill overrides"
```

---

### Task 2: Expose System Skill Management API

**Files:**
- Modify: `backend/aidream/web.py`
- Modify: `scripts/smoke.py`

- [ ] **Step 1: Run route impact analysis before editing the handler**

Call `mcp__gitnexus.api_impact` with:

```json
{"repo":"D:\\AI_dream\\ai-dream-agent","route":"/api/system-skills"}
```

Expected in the current workspace: GitNexus reports that the repository is not indexed. Record that result in the implementation update and use local route search as the fallback.

- [ ] **Step 2: Add an API-independent smoke assertion**

In `scripts/smoke.py`, import `SystemSkillService`, create an isolated override directory under the smoke temporary directory, and add:

```python
system_skills = SystemSkillService(
    skills_dir=ROOT / "skills",
    overrides_dir=Path(tmp) / "system_skill_overrides",
)
catalog = system_skills.list_skills()["skills"]
assert_true(len(catalog) == 15, "system skill catalog exposes 15 runtime skills")
assert_true(
    all(item["skill_key"] != "dream_memory_refinement" for item in catalog),
    "system skill catalog excludes conceptual umbrella",
)
```

- [ ] **Step 3: Run smoke and verify the catalog assertion passes before route wiring**

Run:

```powershell
python scripts\smoke.py
```

Expected: existing smoke checks plus the two new system Skill catalog checks pass.

- [ ] **Step 4: Add narrow HTTP routes**

In `backend/aidream/web.py`, import:

```python
from .skill_content import SystemSkillError, SystemSkillService
```

Where the request handler creates its per-request services, add:

```python
system_skills = SystemSkillService()
```

Near the existing `/api/skills` route group, add:

```python
        if path == "/api/system-skills" and method == "GET":
            self._send_json(system_skills.list_skills())
            return

        match = re.fullmatch(r"/api/system-skills/([^/]+)", path)
        if match and method == "PATCH":
            self._send_json(system_skills.save_override(match.group(1), payload))
            return

        match = re.fullmatch(r"/api/system-skills/([^/]+)/override", path)
        if match and method == "DELETE":
            self._send_json(system_skills.reset_override(match.group(1)))
            return
```

Extend the existing API exception boundary so `SystemSkillError` is serialized with the same `{error: {code, message}}` shape as `ServiceError`:

```python
        except (ServiceError, SystemSkillError) as exc:
            self._send_json(
                {"error": {"code": exc.code, "message": exc.message}},
                status=exc.status,
            )
```

- [ ] **Step 5: Run backend regression tests and smoke**

Run:

```powershell
python -m unittest tests.test_v1_flow tests.test_v13_life_tree_rag
python scripts\smoke.py
```

Expected: all unit tests and smoke checks pass.

- [ ] **Step 6: Commit the API**

```powershell
git add backend/aidream/web.py scripts/smoke.py
git commit -m "feat: expose system skill management api"
```

---

### Task 3: Replace Browser Draft Modeling With Backend API Modeling

**Files:**
- Modify: `frontend/src/lib/api.ts`
- Modify: `frontend/src/pages/config/skillManagementModel.ts`
- Modify: `frontend/src/pages/config/skillManagementModel.test.ts`

- [ ] **Step 1: Replace the static-model test with a failing API mapping test**

In `frontend/src/pages/config/skillManagementModel.test.ts`, replace the static system Skill test with:

```ts
import {
  buildSystemSkillResetConfirmation,
  buildSystemSkillSaveConfirmation,
  toSystemSkillDefinition,
} from './skillManagementModel';

test('system skill API records map runtime state into editor presentation state', () => {
  const skill = toSystemSkillDefinition({
    skill_key: 'persona_style_extraction',
    display_name: '人设风格提取',
    category: '人设生成',
    description: '从训练素材中提取稳定表达风格和可审核特征。',
    trigger_rule: '解析训练素材并形成待确认人设特征时。',
    runtime_status: 'loaded',
    content: '# Custom persona extraction',
    error: '',
    default_path: 'D:/AI_dream/ai-dream-agent/skills/persona_style_extraction/SKILL.md',
    active_path: 'D:/AI_dream/ai-dream-agent/data/system_skill_overrides/persona_style_extraction/SKILL.md',
    is_customized: true,
  });

  assert.equal(skill.key, 'persona_style_extraction');
  assert.equal(skill.statusLabel, '已自定义');
  assert.equal(skill.isCustomized, true);
  assert.match(buildSystemSkillSaveConfirmation(skill), /确认保存/);
  assert.match(buildSystemSkillResetConfirmation(skill), /恢复默认/);
});
```

Keep the distilled Skill preview test unchanged.

- [ ] **Step 2: Run frontend tests and verify the new imports fail**

Run:

```powershell
npm.cmd test
```

Working directory: `frontend`

Expected: failure because the API record mapper and reset confirmation do not exist.

- [ ] **Step 3: Add API helpers**

In `frontend/src/lib/api.ts`, append:

```ts
export function patchJson<T>(path: string, payload: unknown): Promise<T> {
  return api<T>(path, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  });
}

export function deleteJson<T>(path: string): Promise<T> {
  return api<T>(path, {
    method: 'DELETE',
  });
}
```

- [ ] **Step 4: Replace static draft helpers with API record mapping**

In `frontend/src/pages/config/skillManagementModel.ts`, retain the distilled Skill preview helpers and replace the system Skill definitions, browser draft storage constant, and merge helper with:

```ts
export type SystemSkillRuntimeStatus = 'loaded' | 'missing' | 'error';

export interface SystemSkillApiItem {
  skill_key: string;
  display_name: string;
  category: string;
  description: string;
  trigger_rule: string;
  runtime_status: SystemSkillRuntimeStatus;
  content: string;
  error: string;
  default_path: string;
  active_path: string;
  is_customized: boolean;
}

export interface SystemSkillListResponse {
  skills: SystemSkillApiItem[];
}

export interface SystemSkillDefinition {
  key: string;
  name: string;
  category: string;
  description: string;
  triggerRule: string;
  runtimeStatus: SystemSkillRuntimeStatus;
  statusLabel: string;
  content: string;
  error: string;
  defaultPath: string;
  activePath: string;
  isCustomized: boolean;
}

const statusLabel = (skill: SystemSkillApiItem): string => {
  if (skill.is_customized) return '已自定义';
  if (skill.runtime_status === 'missing') return '文件缺失';
  if (skill.runtime_status === 'error') return '读取失败';
  return '内置默认';
};

export const toSystemSkillDefinition = (skill: SystemSkillApiItem): SystemSkillDefinition => ({
  key: skill.skill_key,
  name: skill.display_name,
  category: skill.category,
  description: skill.description,
  triggerRule: skill.trigger_rule,
  runtimeStatus: skill.runtime_status,
  statusLabel: statusLabel(skill),
  content: skill.content,
  error: skill.error,
  defaultPath: skill.default_path,
  activePath: skill.active_path,
  isCustomized: skill.is_customized,
});

export const buildSystemSkillSaveConfirmation = (skill: SystemSkillDefinition): string =>
  `确认保存「${skill.name}」的新版本吗？保存后，后端下一次调用该 Skill 时会直接读取这个版本。`;

export const buildSystemSkillResetConfirmation = (skill: SystemSkillDefinition): string =>
  `确认将「${skill.name}」恢复为内置默认版本吗？当前自定义版本会被移除。`;
```

- [ ] **Step 5: Run frontend tests**

Run:

```powershell
npm.cmd test
```

Working directory: `frontend`

Expected: all frontend tests pass.

- [ ] **Step 6: Commit the frontend model**

```powershell
git add frontend/src/lib/api.ts frontend/src/pages/config/skillManagementModel.ts frontend/src/pages/config/skillManagementModel.test.ts
git commit -m "feat: model backend-managed system skills"
```

---

### Task 4: Connect The System Skill Editor To The Backend

**Files:**
- Modify: `frontend/src/pages/config/SkillManagementPanel.tsx`

- [ ] **Step 1: Replace static imports and browser drafts**

Use these imports:

```ts
import React, { useEffect, useState } from 'react';
import { AlertCircle, BrainCircuit, CheckCircle2, Edit3, Layers3, RotateCcw, Save } from 'lucide-react';
import { api, deleteJson, patchJson } from '../../lib/api';
import { SkillDistillationPanel } from './SkillDistillationPanel';
import {
  SystemSkillApiItem,
  SystemSkillDefinition,
  SystemSkillListResponse,
  buildSystemSkillResetConfirmation,
  buildSystemSkillSaveConfirmation,
  toSystemSkillDefinition,
} from './skillManagementModel';
```

Remove `loadDrafts`, `SYSTEM_SKILL_DEFINITIONS`, `SYSTEM_SKILL_DRAFTS_STORAGE_KEY`, `SystemSkillDraft`, `mergeSystemSkillDrafts`, `useMemo`, and every `localStorage` access.

- [ ] **Step 2: Add dynamic catalog state and loading**

At the top of `SkillManagementPanel`, use:

```ts
  const [tab, setTab] = useState<SkillManagementTab>('distilled');
  const [skills, setSkills] = useState<SystemSkillDefinition[]>([]);
  const [selectedKey, setSelectedKey] = useState('');
  const selectedSkill = skills.find((skill) => skill.key === selectedKey) || skills[0];
  const [isEditing, setIsEditing] = useState(false);
  const [editorContent, setEditorContent] = useState('');
  const [pendingAction, setPendingAction] = useState<'save' | 'reset' | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  const replaceSkill = (next: SystemSkillDefinition) => {
    setSkills((current) => current.map((item) => (item.key === next.key ? next : item)));
    setSelectedKey(next.key);
    setEditorContent(next.content);
  };

  useEffect(() => {
    if (tab !== 'system') return;
    let cancelled = false;
    setIsLoading(true);
    setError('');
    api<SystemSkillListResponse>('/api/system-skills')
      .then((response) => {
        if (cancelled) return;
        const next = response.skills.map(toSystemSkillDefinition);
        setSkills(next);
        setSelectedKey((current) => (next.some((item) => item.key === current) ? current : next[0]?.key || ''));
        setEditorContent((current) => current || next[0]?.content || '');
      })
      .catch((caught: Error) => {
        if (!cancelled) setError(caught.message);
      })
      .finally(() => {
        if (!cancelled) setIsLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [tab]);
```

- [ ] **Step 3: Replace save/reset behavior with API calls**

Use:

```ts
  const confirmSave = async () => {
    if (!selectedSkill) return;
    setIsSaving(true);
    setError('');
    try {
      const saved = await patchJson<SystemSkillApiItem>(
        `/api/system-skills/${encodeURIComponent(selectedSkill.key)}`,
        { content: editorContent },
      );
      replaceSkill(toSystemSkillDefinition(saved));
      setIsEditing(false);
      setPendingAction(null);
      setMessage(`已保存「${selectedSkill.name}」，运行时会读取这个版本。`);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : '保存失败');
      setPendingAction(null);
    } finally {
      setIsSaving(false);
    }
  };

  const confirmReset = async () => {
    if (!selectedSkill) return;
    setIsSaving(true);
    setError('');
    try {
      const reset = await deleteJson<SystemSkillApiItem>(
        `/api/system-skills/${encodeURIComponent(selectedSkill.key)}/override`,
      );
      replaceSkill(toSystemSkillDefinition(reset));
      setIsEditing(false);
      setPendingAction(null);
      setMessage(`已恢复「${selectedSkill.name}」的内置默认版本。`);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : '恢复默认失败');
      setPendingAction(null);
    } finally {
      setIsSaving(false);
    }
  };
```

When selecting a Skill, clear stale messages and load the selected content:

```ts
  const selectSkill = (key: string) => {
    const next = skills.find((skill) => skill.key === key);
    if (!next) return;
    setSelectedKey(key);
    setIsEditing(false);
    setPendingAction(null);
    setEditorContent(next.content);
    setMessage('');
    setError('');
  };
```

- [ ] **Step 4: Update UI states and confirmations**

Use `skill.statusLabel` instead of `skill.status`.

Render list loading, empty, and error states:

```tsx
{isLoading && <div className="px-3 py-4 text-[12px] text-gray-500">正在读取系统 Skill...</div>}
{!isLoading && skills.length === 0 && (
  <div className="px-3 py-4 text-[12px] text-gray-500">暂时没有可用的系统 Skill。</div>
)}
{error && (
  <div className="mx-3 mt-3 inline-flex items-center gap-2 rounded-[8px] border border-red-100 bg-red-50 px-3 py-2 text-[12px] font-semibold text-red-700">
    <AlertCircle size={14} /> {error}
  </div>
)}
```

Change reset click handling:

```tsx
onClick={() => setPendingAction('reset')}
```

Change save click handling:

```tsx
onClick={() => setPendingAction('save')}
```

Replace the existing save-only dialog with:

```tsx
{pendingAction && selectedSkill && (
  <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/35 px-4">
    <div className="w-full max-w-[420px] rounded-[8px] border border-black/[0.08] bg-white p-5 shadow-[0_24px_80px_rgba(15,23,42,0.22)]">
      <h3 className="text-[17px] font-bold text-gray-950">
        {pendingAction === 'save' ? '确认保存' : '恢复默认版本'}
      </h3>
      <p className="mt-2 text-[13px] leading-6 text-gray-600">
        {pendingAction === 'save'
          ? buildSystemSkillSaveConfirmation(selectedSkill)
          : buildSystemSkillResetConfirmation(selectedSkill)}
      </p>
      <div className="mt-4 flex justify-end gap-2">
        <button
          type="button"
          onClick={() => setPendingAction(null)}
          disabled={isSaving}
          className="h-9 rounded-[8px] px-4 text-[13px] font-semibold text-gray-600 hover:bg-black/[0.04]"
        >
          取消
        </button>
        <button
          type="button"
          onClick={pendingAction === 'save' ? confirmSave : confirmReset}
          disabled={isSaving}
          className="h-9 rounded-[8px] bg-black px-4 text-[13px] font-semibold text-white disabled:opacity-50"
        >
          {isSaving ? '处理中...' : pendingAction === 'save' ? '确认保存' : '确认恢复'}
        </button>
      </div>
    </div>
  </div>
)}
```

- [ ] **Step 5: Run frontend validation**

Run:

```powershell
npm.cmd run lint
npm.cmd test
npm.cmd run build
```

Working directory: `frontend`

Expected: lint, tests, and production build pass.

- [ ] **Step 6: Commit the connected editor**

```powershell
git add frontend/src/pages/config/SkillManagementPanel.tsx
git commit -m "feat: connect system skill editor to runtime api"
```

---

### Task 5: Run Full Regression And Restart The Demo Server

**Files:**
- No source changes expected.

- [ ] **Step 1: Run the complete backend regression**

Run:

```powershell
python -m unittest tests.test_v1_flow tests.test_v13_life_tree_rag
python scripts\smoke.py
```

Expected: all unit tests and smoke checks pass.

- [ ] **Step 2: Run the complete frontend regression**

Run:

```powershell
npm.cmd run lint
npm.cmd test
npm.cmd run build
```

Working directory: `frontend`

Expected: lint, Node tests, and Vite build pass.

- [ ] **Step 3: Restart the local demo server**

Verify the port owner before stopping the prior development server:

```powershell
Get-NetTCPConnection -State Listen -LocalPort 8765 -ErrorAction SilentlyContinue |
  Select-Object LocalAddress, LocalPort, OwningProcess
```

If the listener is the project development server, restart it:

```powershell
$server = Get-NetTCPConnection -State Listen -LocalPort 8765 -ErrorAction SilentlyContinue
if ($server) { Stop-Process -Id $server.OwningProcess }
Start-Process -FilePath 'python' -ArgumentList @('scripts\run_dev.py') -WorkingDirectory 'D:\AI_dream\ai-dream-agent' -WindowStyle Hidden
```

- [ ] **Step 4: Verify the running API**

Run:

```powershell
Invoke-RestMethod -Uri 'http://127.0.0.1:8765/api/system-skills' |
  ConvertTo-Json -Depth 4
Invoke-RestMethod -Uri 'http://127.0.0.1:8765/api/health' |
  ConvertTo-Json -Depth 4
```

Expected:
- `/api/system-skills` returns `skills` with 15 records.
- `dream_memory_refinement` is absent.
- `/api/health` reports the configured cloud provider as active.

- [ ] **Step 5: Inspect the final diff**

Run:

```powershell
git status --short
git diff --check HEAD~4..HEAD
```

Expected:
- no whitespace errors;
- unrelated pre-existing untracked files remain untouched;
- exactly four implementation commits follow the design and plan commits.
