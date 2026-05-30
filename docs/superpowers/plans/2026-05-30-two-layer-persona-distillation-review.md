# Two-Layer Persona Distillation Review Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Upgrade persona generation into a two-layer, human-audited workflow: public creator persona is ready for review by default, while inferred daily-persona traits only affect chat after explicit acceptance.

**Architecture:** Extend the existing `persona_style_extraction` contract instead of creating a parallel generation pipeline. Keep legacy persona fields compatible, add two-layer fields and source-treatment metadata, expose a focused `/persona/review/:run_id` page, and filter unaccepted daily-persona candidates before persistence. Add deterministic fixture analysis for the supplied transcript format so evaluation remains stable without requiring a cloud model.

**Tech Stack:** Python services and `unittest`, React + TypeScript, React Router, Node test runner, existing AI Dream API helpers.

---

## File Structure

- Modify: `skills/persona_style_extraction/SKILL.md`
  - Define the two-layer contract, source weighting, candidate risk fields, and review boundary.
- Modify: `backend/aidream/services.py`
  - Normalize the new fields, summarize source treatment, and sanitize persona payloads before confirmed persistence.
- Modify: `backend/aidream/web.py`
  - Accept reviewed persona payload when confirming a distillation run.
- Modify: `frontend/src/types.ts`
  - Add typed public-persona, daily-candidate, and source-treatment fields.
- Create: `frontend/src/pages/personaReviewModel.ts`
  - Pure helpers for review counts, candidate updates, and save payload construction.
- Test: `frontend/src/pages/personaReviewModel.test.ts`
  - Verify candidate state transitions and accepted-only save behavior.
- Create: `frontend/src/pages/PersonaReview.tsx`
  - Render the single-flow review page.
- Modify: `frontend/src/pages/Persona.tsx`
  - Replace dense side-card review with summary and `进入审核`.
- Modify: `frontend/src/App.tsx`
  - Register `/persona/review/:runId`.
- Create: `scripts/evaluate_persona_training_material.py`
  - Analyze transcript structure and emit deterministic fixture metrics.
- Create: `data/evals/persona_training_material_expectations.json`
  - Store minimum expected counts and required transcript checks.
- Test: `tests/test_v1_flow.py`
  - Lock new normalization, persistence filtering, prompt Skill loading, and material-evaluation behavior.
- Modify: `scripts/smoke.py`
  - Preserve an end-to-end regression check for accepted-only daily persona persistence.

### Task 1: Upgrade Persona Skill Contract

**Files:**
- Modify: `skills/persona_style_extraction/SKILL.md`
- Test: `tests/test_v1_flow.py`

- [ ] **Step 1: Write the failing prompt-contract test**

Add a test beside `test_persona_distillation_prompt_reads_persona_skill_content`:

```python
def test_persona_distillation_prompt_reads_two_layer_persona_skill_contract(self) -> None:
    from aidream.services import PersonaDistillationService

    client = CapturingModelClient(_persona_model_payload())
    service = PersonaDistillationService(self.database_url)
    service._active_distillation_client = lambda: client  # type: ignore[assignment]
    service._generate_from_distillation_run(
        {
            "blogger_name": "贱笑",
            "profile": "公开视频创作者",
            "dialogue_samples": "老婆：你又忘了？\n贱笑：等下，听我解释。",
            "stage_json": "{}",
        },
        [],
    )

    request_text = dumps(client.messages)
    self.assertIn("publicPersona", request_text)
    self.assertIn("dailyPersonaCandidates", request_text)
    self.assertIn("sourceTreatment", request_text)
    self.assertIn("商业口播", request_text)
    self.assertIn("待人工确认", request_text)
```

- [ ] **Step 2: Run the targeted test and verify red**

Run:

```powershell
python -m unittest tests.test_v1_flow.V1FlowTest.test_persona_distillation_prompt_reads_two_layer_persona_skill_contract
```

Expected: FAIL because the existing Skill and prompt do not mention the new fields.

- [ ] **Step 3: Rewrite `persona_style_extraction` as a two-layer Skill**

Keep its existing compatibility rules, then add:

```markdown
## Two-layer persona model

1. `publicPersona`: publicly observable creator persona. It may enter the default review draft.
2. `dailyPersonaCandidates`: inferred traits that may extend to private chat. Every item remains `pending` until a human accepts it.

## Source weighting

- Natural target-person interaction: high.
- Repeated target response across scenes: high.
- Camera presentation and audience hosting: medium.
- Serious scene expression: medium.
- Commercial reads and product specifications: low; learn rhythm only.
- Co-speech lines: low.
- Non-target roles: trigger context only.
- Transcript noise: exclude or warn.
```

Extend the output contract with `publicPersona`, `dailyPersonaCandidates`, and `sourceTreatment`.

- [ ] **Step 4: Extend the hard-coded fallback prompt**

In `PersonaDistillationService._generate_from_distillation_run`, add the same two-layer requirements and JSON fields so missing Skill files degrade safely.

- [ ] **Step 5: Run targeted tests**

Run:

```powershell
python -m unittest tests.test_v1_flow.V1FlowTest.test_persona_distillation_prompt_reads_persona_skill_content tests.test_v1_flow.V1FlowTest.test_persona_distillation_prompt_reads_two_layer_persona_skill_contract
```

Expected: PASS.

- [ ] **Step 6: Commit**

```powershell
git add skills\persona_style_extraction\SKILL.md backend\aidream\services.py tests\test_v1_flow.py
git commit -m "feat: define two-layer persona extraction skill"
```

### Task 2: Normalize and Persist Accepted Daily Traits Only

**Files:**
- Modify: `backend/aidream/services.py`
- Modify: `backend/aidream/web.py`
- Test: `tests/test_v1_flow.py`

- [ ] **Step 1: Write failing normalization and persistence tests**

Add:

```python
def test_normalized_persona_keeps_daily_candidates_pending_by_default(self) -> None:
    from aidream.services import PersonaDistillationService

    normalized = PersonaDistillationService(self.database_url)._normalize_generated_persona(
        {
            "persona_result": {
                "identity": "公开视频创作者",
                "dailyPersonaCandidates": [
                    {"trait": "冲突时用玩笑缓和", "confidence": "中", "evidence": ["晚归"], "risk": "可能是脚本"}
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

def test_confirmed_persona_save_applies_only_accepted_daily_candidates(self) -> None:
    from aidream.services import PersonaDistillationService

    self._seed_v1()
    service = PersonaDistillationService(self.database_url)
    saved = service.save(
        {
            "blogger_name": "贱笑",
            "profile": "公开视频创作者",
            "dialogue_samples": "贱笑：等下，听我解释。",
            "persona_result": {
                "identity": "公开视频创作者",
                "dailyPersonaCandidates": [
                    {"candidate_id": "daily_trait_1", "trait": "冲突时先用玩笑缓和", "status": "accepted"},
                    {"candidate_id": "daily_trait_2", "trait": "脚本桥段外推", "status": "pending"},
                ],
            },
            "persona_insights": _persona_model_payload()["persona_insights"],
        }
    )

    self.assertEqual(
        saved["persona_result"]["acceptedDailyPersonaTraits"],
        ["冲突时先用玩笑缓和"],
    )
```

- [ ] **Step 2: Run tests and verify red**

Run the two targeted tests. Expected: FAIL because normalization currently drops the fields and save does not filter candidates.

- [ ] **Step 3: Implement normalization helpers**

Add focused helpers near `_normalize_generated_persona`:

```python
def _normalize_daily_persona_candidate(item: dict[str, Any], index: int) -> dict[str, Any]:
    status = str(item.get("status", "pending")).strip()
    if status not in {"pending", "accepted", "ignored"}:
        status = "pending"
    return {
        "candidate_id": str(item.get("candidate_id") or f"daily_trait_{index + 1}"),
        "trait": str(item.get("trait", "")).strip(),
        "evidence": _as_string_list(item.get("evidence"))[:6],
        "reason": str(item.get("reason", "")).strip(),
        "risk": str(item.get("risk", "")).strip(),
        "confidence": _normalize_confidence(item.get("confidence")),
        "status": status,
        "edited_trait": str(item.get("edited_trait", "")).strip(),
    }
```

Normalize `publicPersona`, `dailyPersonaCandidates`, and `sourceTreatment`, preserving old fields.

- [ ] **Step 4: Sanitize before persistence**

Before `PersonaDistillationService.save` writes `generated_result`, calculate:

```python
accepted_daily_traits = [
    (item.get("edited_trait") or item.get("trait", "")).strip()
    for item in _as_dict_list(persona_result.get("dailyPersonaCandidates"))
    if item.get("status") == "accepted" and (item.get("edited_trait") or item.get("trait", "")).strip()
]
persona_result["acceptedDailyPersonaTraits"] = accepted_daily_traits
```

Keep pending and ignored items in the saved review record, but ensure chat context reads only `acceptedDailyPersonaTraits`.

- [ ] **Step 5: Allow confirm API to receive reviewed payload**

Change:

```python
def confirm_distillation_run(self, run_id: str, review_payload: dict[str, Any] | None = None) -> dict[str, Any]:
    review_payload = review_payload or {}
    persona_result = review_payload.get("persona_result") or decoded.get("persona_result")
    persona_insights = review_payload.get("persona_insights") or decoded.get("persona_insights")
```

and call it from `web.py`:

```python
self._send_json(persona_ai.confirm_distillation_run(match.group(1), payload))
```

Validate that overrides apply only to the matching `review_ready` run.

- [ ] **Step 6: Run backend regression**

Run:

```powershell
python -m unittest tests.test_v1_flow
```

Expected: PASS.

- [ ] **Step 7: Commit**

```powershell
git add backend\aidream\services.py backend\aidream\web.py tests\test_v1_flow.py
git commit -m "feat: persist accepted daily persona traits only"
```

### Task 3: Build Pure Frontend Review Model

**Files:**
- Create: `frontend/src/pages/personaReviewModel.ts`
- Create: `frontend/src/pages/personaReviewModel.test.ts`
- Modify: `frontend/src/types.ts`

- [ ] **Step 1: Write failing frontend model tests**

```ts
test('review summary separates public persona and optional daily candidates', () => {
  const summary = buildPersonaReviewSummary(result);
  assert.equal(summary.publicItemCount, 5);
  assert.equal(summary.dailyCandidateCount, 2);
  assert.equal(summary.acceptedCandidateCount, 0);
});

test('accepted-only payload excludes pending and ignored traits', () => {
  const updated = updateDailyCandidateStatus(result, 'daily_trait_1', 'accepted');
  const payload = buildPersonaReviewSavePayload(updated);
  assert.deepEqual(payload.acceptedDailyPersonaTraits, ['冲突时用玩笑缓和']);
});
```

- [ ] **Step 2: Run tests and verify red**

Run:

```powershell
cd frontend
npm.cmd test -- src/pages/personaReviewModel.test.ts
```

Expected: FAIL because the module does not exist.

- [ ] **Step 3: Add types and pure helper module**

Define:

```ts
export type DailyPersonaCandidateStatus = 'pending' | 'accepted' | 'ignored';

export interface DailyPersonaCandidate {
  candidate_id: string;
  trait: string;
  evidence: string[];
  reason: string;
  risk: string;
  confidence: string;
  status: DailyPersonaCandidateStatus;
  edited_trait?: string;
}
```

Implement `buildPersonaReviewSummary`, `updateDailyCandidateStatus`, `updateDailyCandidateText`, and `buildPersonaReviewSavePayload`.

- [ ] **Step 4: Run targeted tests**

Run the same command. Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add frontend\src\types.ts frontend\src\pages\personaReviewModel.ts frontend\src\pages\personaReviewModel.test.ts
git commit -m "feat: add persona review state model"
```

### Task 4: Add Lightweight Persona Review Page

**Files:**
- Create: `frontend/src/pages/PersonaReview.tsx`
- Modify: `frontend/src/pages/Persona.tsx`
- Modify: `frontend/src/App.tsx`
- Test: `frontend/src/pages/personaReviewModel.test.ts`

- [ ] **Step 1: Register review route**

Add:

```tsx
<Route path="persona/review/:runId" element={<PersonaReview />} />
```

- [ ] **Step 2: Replace dense generation preview**

In `Persona.tsx`, when `personaResult` and `currentRun?.run_id` exist, render:

```tsx
<button onClick={() => navigate(`/persona/review/${currentRun.run_id}`)}>
  进入审核
</button>
```

Show public count, daily candidate count, and warning count from `buildPersonaReviewSummary`.

- [ ] **Step 3: Implement review page**

Use one vertical page:

- Public persona section open by default.
- Optional daily candidate section collapsed by default.
- Source treatment section collapsed by default.
- Fixed footer with `保存并开始使用`.

For daily candidates provide `加入人设`, `编辑后加入`, and `忽略`.

- [ ] **Step 4: Save reviewed payload**

POST:

```ts
await postJson(`/api/persona/distillation-runs/${runId}/confirm`, {
  persona_result: buildPersonaReviewSavePayload(reviewResult),
  persona_insights: reviewInsights,
});
```

After success, navigate to `/persona/insights`.

- [ ] **Step 5: Run frontend verification**

```powershell
cd frontend
npm.cmd test
npm.cmd run lint
npm.cmd run build
```

Expected: PASS.

- [ ] **Step 6: Commit**

```powershell
git add frontend\src\App.tsx frontend\src\pages\Persona.tsx frontend\src\pages\PersonaReview.tsx
git commit -m "feat: add lightweight persona review flow"
```

### Task 5: Add Deterministic Real-Material Evaluation

**Files:**
- Create: `scripts/evaluate_persona_training_material.py`
- Create: `data/evals/persona_training_material_expectations.json`
- Test: `tests/test_v1_flow.py`

- [ ] **Step 1: Write a failing evaluator test**

```python
def test_persona_material_evaluator_covers_role_separation_and_risk_categories(self) -> None:
    from scripts.evaluate_persona_training_material import evaluate_material_text

    report = evaluate_material_text(
        "### 【场景】\n**老婆**：你又忘了？\n**贱笑**：等下，听我解释。\n"
        "**贱笑**：（口播）大家记得搜索品牌优惠。\n**老婆&贱笑**：Thank you～"
    )
    self.assertEqual(report["target_name"], "贱笑")
    self.assertGreaterEqual(report["target_turn_count"], 2)
    self.assertGreaterEqual(report["commercial_read_count"], 1)
    self.assertGreaterEqual(report["co_speech_count"], 1)
    self.assertGreaterEqual(report["other_role_count"], 1)
```

- [ ] **Step 2: Verify red**

Run the targeted test. Expected: FAIL because the evaluator script does not exist.

- [ ] **Step 3: Implement evaluator**

Build on existing `aidream.services` parsing helpers. Return:

```python
{
    "target_name": target_name,
    "scene_count": 0,
    "turn_count": 0,
    "target_turn_count": 0,
    "trigger_pair_count": 0,
    "natural_interaction_count": 0,
    "camera_presentation_count": 0,
    "commercial_read_count": 0,
    "co_speech_count": 0,
    "other_role_count": 0,
    "noise_count": 0,
    "warnings": [],
}
```

Support:

```powershell
python scripts\evaluate_persona_training_material.py --target 贱笑 --file "path1.md" --file "path2.md"
```

- [ ] **Step 4: Store fixture expectations**

Create JSON with minimum counts derived from the supplied files:

```json
{
  "target_name": "贱笑",
  "minimums": {
    "scene_count": 66,
    "turn_count": 511,
    "target_turn_count": 254,
    "trigger_pair_count": 212
  },
  "required_checks": [
    "commercial_read_detection",
    "co_speech_detection",
    "other_role_isolation",
    "serious_scene_detection"
  ]
}
```

- [ ] **Step 5: Run the evaluator on real materials**

Run:

```powershell
python scripts\evaluate_persona_training_material.py --target 贱笑 --file "D:\software\WeChat\xwechat_files\wxid_ocxuuf4gne4x22_3f08\msg\file\2026-05\人设对话场景.md" --file "D:\software\WeChat\xwechat_files\wxid_ocxuuf4gne4x22_3f08\msg\file\2026-05\人设对话场景2(1).md"
```

Expected: JSON report satisfying the fixture minimums.

- [ ] **Step 6: Commit**

```powershell
git add scripts\evaluate_persona_training_material.py data\evals\persona_training_material_expectations.json tests\test_v1_flow.py
git commit -m "test: evaluate persona training transcript quality"
```

### Task 6: Preserve Smoke Regression

**Files:**
- Modify: `scripts/smoke.py`

- [ ] **Step 1: Extend smoke fixture**

After creating a generated persona payload, include:

```python
"dailyPersonaCandidates": [
    {"candidate_id": "daily_trait_1", "trait": "冲突时先用玩笑缓和", "status": "accepted"},
    {"candidate_id": "daily_trait_2", "trait": "脚本桥段外推", "status": "pending"},
]
```

- [ ] **Step 2: Assert accepted-only result**

Verify saved `generated_result` includes:

```python
["冲突时先用玩笑缓和"]
```

and excludes `"脚本桥段外推"`.

- [ ] **Step 3: Run full verification**

```powershell
python -m unittest tests.test_v1_flow tests.test_v13_life_tree_rag
python scripts\smoke.py
cd frontend
npm.cmd test
npm.cmd run lint
npm.cmd run build
```

Expected: all PASS.

- [ ] **Step 4: Browser QA**

Start the dev server, open `/persona`, generate or load a review-ready run, open `/persona/review/:run_id`, and verify:

- Summary counts fit without overflow.
- Public persona is immediately visible.
- Optional enhancement and material-treatment sections start collapsed.
- Candidate accept/edit/ignore works.
- Save redirects to `/persona/insights`.
- No console errors at desktop and mobile widths.

- [ ] **Step 5: Commit**

```powershell
git add scripts\smoke.py
git commit -m "test: keep persona review flow in smoke regression"
```
