# V1.3 Life Node Action Loop Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the minimum closed loop for life-node actions: readable node chat context, reusable node-specific conversations, explain-before-generate simulation actions, destructive overwrite confirmation, and two-level skill management.

**Architecture:** Keep life-node UI state in the existing React app context and use local node-to-conversation mapping for the MVP. Backend simulation accepts an optional generation note and explicit destructive confirmation, then prunes future nodes before generating replacement future stages. Config skill management remains one page but gains a top-level split between system skills and distilled skills.

**Tech Stack:** React 19, TypeScript, Tailwind CSS, Python services, SQLite, existing `api/postJson` helpers, existing unittest and Node test runner.

---

### Task 1: Backend Simulation Contract

**Files:**
- Modify: `backend/aidream/life_services.py`
- Modify: `backend/aidream/web.py`
- Test: `tests/test_v13_life_tree_rag.py`

- [ ] Add tests proving simulation requires confirmation when future nodes exist, prunes future nodes after confirmation, and includes the optional generation note in the model prompt/fallback output.
- [ ] Change `LifeSimulationService.simulate_next()` and `simulate_to_work()` to accept `payload`.
- [ ] If the selected node has later nodes in the same branch, require `confirm_destructive: true`.
- [ ] Before generating from a node with later branch future, call `FuturePruningService.prune_after_node()`.
- [ ] Pass `generation_note` into `_generate_stage_payload()` and include it in the model input contract.
- [ ] Update web routes to pass the POST payload into simulation service.

### Task 2: Frontend Life Action Modal

**Files:**
- Modify: `frontend/src/pages/config/LifeTreePanel.tsx`
- Modify: `frontend/src/pages/config/LifeInspector.tsx`
- Modify: `frontend/src/types.ts`

- [ ] Add a generation modal opened by "生成下一阶段" and "一键生成到工作".
- [ ] Show target stages, current context sources, generated outputs, overwrite warning, and optional generation note.
- [ ] Confirming the modal calls the existing endpoints with `{ confirm_destructive: true, generation_note }`.
- [ ] Keep action buttons disabled while a request is running and show success/error text.

### Task 3: Node Chat Context

**Files:**
- Modify: `frontend/src/types.ts`
- Modify: `frontend/src/store/AppContext.tsx`
- Modify: `frontend/src/pages/config/LifeTreePanel.tsx`
- Modify: `frontend/src/pages/Chat.tsx`

- [ ] Extend `LifeSelection` with optional readable node labels.
- [ ] When selecting/chatting a node, save branch role/name and node age/milestone labels.
- [ ] In Chat, show a clear banner: "正在和：主分支 · 幼年 / 基础性格形成 · age 6 对话".
- [ ] Store a local `nodeId -> conversationId` map. When a node chat returns `conversation_id`, save it; when entering the same node, load the stored conversation.
- [ ] Keep non-node chat behavior unchanged.

### Task 4: Skill Management Split

**Files:**
- Modify: `frontend/src/pages/Config.tsx`
- Modify: `frontend/src/pages/config/SkillDistillationPanel.tsx`
- Optionally create: `frontend/src/pages/config/SystemSkillPanel.tsx`

- [ ] Keep Config top tab as "skill管理".
- [ ] Add second-level tabs: "系统内置 Skill" and "skill沉淀".
- [ ] System tab lists built-in platform skills and explains their role without mixing them with user-distilled candidates.
- [ ] Distillation tab preserves current candidate/sandbox/call-log workflow.

### Task 5: Verification

**Files:**
- Verify backend tests: `tests/test_v13_life_tree_rag.py`
- Verify frontend type/build: `frontend`

- [ ] Run `python -m unittest tests.test_v13_life_tree_rag`.
- [ ] Run `npm.cmd run lint`.
- [ ] Run `npm.cmd run build`.
- [ ] Browser-check `/growth`, `/chat`, and `/config` for the new closed loop.
