# V1.4 梦境能力源自动交接实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让梦境页在发现成长方向后，可以自动创建或复用梦境模拟分支，完成能力源探索，并把成长页能力源抽屉直接打开到对应任务。

**Architecture:** 在已有能力源服务上增加一个“梦境交接”编排方法和路由，不改变 V1.3 的候选、应用、知识包绑定模型。后端负责解析梦境触发文本、选择目标节点、创建或复用梦境模拟分支、创建并探索能力源任务；前端负责保存一次性成长页交接信息，进入成长页后自动选中目标节点并打开能力源抽屉。

**Tech Stack:** Python 标准库 HTTP 服务、SQLite、`unittest`、React、TypeScript、Vite、现有 `api`/`postJson` 请求封装、现有人生树和能力源服务。

---

## 边界

- 主分支只能作为模拟分支的来源节点，不能承载能力源任务、知识包绑定或外部候选应用。
- 自动创建的目标分支必须是 `dream_simulation`。
- 如果梦境页已经有有效的非主分支选择，就复用该分支和节点。
- 如果梦境页没有有效选择，或当前选择是主分支，就从目标人生树的主分支节点创建梦境模拟分支。
- 首版目标节点选择规则：文本包含“大学”或“专业”时优先选择主分支 `college` 节点；否则优先选择主分支 `college` 节点作为默认成长方向起点。
- 自动探索只生成候选能力源，不自动点击“一键应用”。
- 本轮不执行外部工具，不下载模型权重，不把外部来源注册成可调用系统工具。

## 文件结构

- 修改 `D:\AI_dream\ai-dream-agent\backend\aidream\capability_services.py`：增加梦境交接编排方法、目标分支解析、主分支来源节点选择和复用逻辑。
- 修改 `D:\AI_dream\ai-dream-agent\backend\aidream\web.py`：增加 `POST /api/capability/explorations/from-dream`。
- 修改 `D:\AI_dream\ai-dream-agent\tests\test_capability_source_exploration.py`：先写后端失败测试，覆盖自动建分支、复用非主分支、主分支不被污染、路由存在。
- 修改 `D:\AI_dream\ai-dream-agent\frontend\src\types.ts`：增加梦境能力源交接响应类型。
- 修改 `D:\AI_dream\ai-dream-agent\frontend\src\pages\config\capabilitySourceModel.ts`：增加一次性成长页交接信息的规范化、读写、消费函数。
- 修改 `D:\AI_dream\ai-dream-agent\frontend\src\pages\config\capabilitySourceModel.test.ts`：先写前端模型失败测试。
- 修改 `D:\AI_dream\ai-dream-agent\frontend\src\pages\Dream.tsx`：调用新交接接口，并写入成长页交接信息。
- 修改 `D:\AI_dream\ai-dream-agent\frontend\src\pages\config\LifeTreePanel.tsx`：消费交接信息，选中目标节点，并打开能力源抽屉。
- 修改 `D:\AI_dream\ai-dream-agent\frontend\src\pages\config\CapabilitySourcePanel.tsx`：支持指定初始任务，避免同一节点多个任务时打开错任务。

---

## Task 1: 后端梦境交接失败测试

**Files:**
- Modify: `D:\AI_dream\ai-dream-agent\tests\test_capability_source_exploration.py`

- [ ] **Step 1: 写自动建分支测试**

在 `CapabilitySourceExplorationTest` 中增加：

```python
    def test_dream_handoff_creates_simulation_branch_and_finance_candidates(self) -> None:
        from aidream.capability_services import CapabilitySourceService

        tree, root_branch, college_node = self._create_tree()
        service = CapabilitySourceService(self.database_url)

        result = service.create_from_dream(
            {
                "version_id": tree["version_id"],
                "tree_id": tree["tree_id"],
                "node_id": college_node["node_id"],
                "branch_id": root_branch["branch_id"],
                "trigger_source": "dream_run",
                "trigger_ref": "run_finance",
                "trigger_text": "梦里我大学选择金融专业，后来做量化投资。",
            }
        )

        self.assertEqual(result["target"]["branch_role"], "dream_simulation")
        self.assertTrue(result["target"]["created_branch"])
        self.assertNotEqual(result["target"]["branch_id"], root_branch["branch_id"])
        self.assertEqual(result["task"]["direction_key"], "finance")
        self.assertEqual(result["task"]["branch_id"], result["target"]["branch_id"])
        self.assertEqual(result["task"]["node_id"], result["target"]["node_id"])
        self.assertEqual(result["task"]["status"], "ready")
        self.assertGreaterEqual(len(result["candidates"]), 3)
        with connect(self.database_url) as conn:
            root = conn.execute(
                "SELECT branch_role FROM life_branch WHERE branch_id = ?",
                (root_branch["branch_id"],),
            ).fetchone()
            root_bindings = conn.execute(
                "SELECT * FROM knowledge_pack_binding WHERE branch_id = ?",
                (root_branch["branch_id"],),
            ).fetchall()
        self.assertEqual(root["branch_role"], "main")
        self.assertEqual(len(root_bindings), 0)
```

- [ ] **Step 2: 写复用非主分支测试**

```python
    def test_dream_handoff_reuses_selected_non_main_branch(self) -> None:
        from aidream.capability_services import CapabilitySourceService

        tree, _root_branch, branch, node = self._create_branch("dream_simulation")
        service = CapabilitySourceService(self.database_url)
        with connect(self.database_url) as conn:
            before_count = conn.execute("SELECT COUNT(*) FROM life_branch").fetchone()[0]

        result = service.create_from_dream(
            {
                "version_id": tree["version_id"],
                "tree_id": tree["tree_id"],
                "branch_id": branch["branch_id"],
                "node_id": node["node_id"],
                "branch_role": "dream_simulation",
                "trigger_source": "dream_run",
                "trigger_ref": "run_existing_branch",
                "trigger_text": "大学选择金融专业",
            }
        )

        with connect(self.database_url) as conn:
            after_count = conn.execute("SELECT COUNT(*) FROM life_branch").fetchone()[0]
        self.assertEqual(before_count, after_count)
        self.assertFalse(result["target"]["created_branch"])
        self.assertEqual(result["target"]["branch_id"], branch["branch_id"])
        self.assertEqual(result["target"]["node_id"], node["node_id"])
        self.assertEqual(result["task"]["direction_key"], "finance")
```

- [ ] **Step 3: 写路由存在测试补充**

在 `test_web_routes_include_capability_source_endpoints` 中增加：

```python
        self.assertIn("/api/capability/explorations/from-dream", handler_source)
```

- [ ] **Step 4: 运行测试确认失败**

Run:

```powershell
python -m unittest tests.test_capability_source_exploration -v
```

Expected: FAIL，错误原因是 `CapabilitySourceService` 还没有 `create_from_dream`，路由字符串也还不存在。

---

## Task 2: 后端梦境交接实现

**Files:**
- Modify: `D:\AI_dream\ai-dream-agent\backend\aidream\capability_services.py`
- Modify: `D:\AI_dream\ai-dream-agent\backend\aidream\web.py`

- [ ] **Step 1: 在能力源服务中导入人生树和干预服务**

```python
from .life_services import (
    BRANCH_ROLE_DIRECTED_GROWTH,
    BRANCH_ROLE_DREAM_SIMULATION,
    BRANCH_ROLE_MAIN,
    InterventionService,
    LifeTreeService,
    normalize_branch_role,
)
```

- [ ] **Step 2: 增加 `create_from_dream`**

把方法放在 `CapabilitySourceService.create_task` 前：

```python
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
```

- [ ] **Step 3: 增加目标解析辅助方法**

把这些方法放在 `_get_branch` 前：

```python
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
        source_node = self._resolve_source_node(tree["tree_id"], node_id)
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
```

- [ ] **Step 4: 增加数据库查询辅助方法**

```python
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

    def _resolve_source_node(self, tree_id: str, preferred_node_id: str = "") -> dict[str, Any]:
        if preferred_node_id:
            try:
                node = self._get_node(preferred_node_id)
                branch = self._get_branch(str(node.get("branch_id", "")))
                if node.get("tree_id") == tree_id and normalize_branch_role(str(branch.get("branch_role", ""))) == BRANCH_ROLE_MAIN:
                    return node
            except ServiceError:
                pass
        with connect(self.database_url) as conn:
            row = row_to_dict(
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
            if not row:
                row = row_to_dict(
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
        if not row:
            raise ServiceError(404, "life_node_not_found", "No main branch source node was found")
        return row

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
```

- [ ] **Step 5: 增加后端路由**

在普通 `POST /api/capability/explorations` 前增加：

```python
            if path == "/api/capability/explorations/from-dream" and method == "POST":
                self._send_json(capability_sources.create_from_dream(payload), status=HTTPStatus.CREATED)
                return
```

- [ ] **Step 6: 运行后端测试确认通过**

Run:

```powershell
python -m unittest tests.test_capability_source_exploration -v
```

Expected: PASS。

---

## Task 3: 前端交接模型失败测试

**Files:**
- Modify: `D:\AI_dream\ai-dream-agent\frontend\src\pages\config\capabilitySourceModel.test.ts`

- [ ] **Step 1: 增加导入**

```typescript
  consumeCapabilitySourceHandoff,
  normalizeCapabilitySourceHandoff,
  writeCapabilitySourceHandoff,
```

- [ ] **Step 2: 增加测试**

```typescript
test('capability source handoff stores one growth drawer target and consumes it once', () => {
  const store = new Map<string, string>();
  const storage = {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => store.set(key, value),
    removeItem: (key: string) => store.delete(key),
  };

  writeCapabilitySourceHandoff(storage, {
    taskId: 'cap_task_1',
    treeId: 'tree_1',
    branchId: 'branch_1',
    nodeId: 'node_1',
    branchRole: 'dream_simulation',
    triggerText: '大学选择金融专业',
  });

  const first = consumeCapabilitySourceHandoff(storage);
  assert.equal(first?.taskId, 'cap_task_1');
  assert.equal(first?.branchRole, 'dream_simulation');
  assert.equal(first?.openPanel, true);
  assert.equal(consumeCapabilitySourceHandoff(storage), null);
});

test('capability source handoff rejects incomplete or main branch payloads', () => {
  assert.equal(normalizeCapabilitySourceHandoff({ taskId: 'x', branchRole: 'main' }), null);
  assert.equal(normalizeCapabilitySourceHandoff({ taskId: 'x', treeId: 't', branchId: 'b', branchRole: 'dream_simulation' }), null);
});
```

- [ ] **Step 3: 运行前端测试确认失败**

Run:

```powershell
cd frontend
npm.cmd run test
```

Expected: FAIL，错误原因是交接函数还不存在。

---

## Task 4: 前端交接实现

**Files:**
- Modify: `D:\AI_dream\ai-dream-agent\frontend\src\types.ts`
- Modify: `D:\AI_dream\ai-dream-agent\frontend\src\pages\config\capabilitySourceModel.ts`
- Modify: `D:\AI_dream\ai-dream-agent\frontend\src\pages\Dream.tsx`
- Modify: `D:\AI_dream\ai-dream-agent\frontend\src\pages\config\LifeTreePanel.tsx`
- Modify: `D:\AI_dream\ai-dream-agent\frontend\src\pages\config\CapabilitySourcePanel.tsx`

- [ ] **Step 1: 增加类型**

在 `types.ts` 的能力源类型后增加：

```typescript
export interface CapabilityDreamTarget {
  tree_id: string;
  branch_id: string;
  node_id: string;
  branch_role: string;
  created_branch: boolean;
  source_node_id: string;
}

export interface CapabilityDreamHandoffResponse {
  target: CapabilityDreamTarget;
  task: CapabilityExplorationTask;
  candidates: CapabilitySourceCandidate[];
}
```

- [ ] **Step 2: 增加交接模型函数**

在 `capabilitySourceModel.ts` 增加：

```typescript
export interface CapabilitySourceHandoff {
  taskId: string;
  treeId: string;
  branchId: string;
  nodeId: string;
  branchRole: string;
  triggerText: string;
  openPanel: boolean;
}

export const CAPABILITY_SOURCE_HANDOFF_STORAGE_KEY = 'app_capability_source_handoff';

interface HandoffStorage {
  getItem: (key: string) => string | null;
  setItem: (key: string, value: string) => unknown;
  removeItem: (key: string) => unknown;
}

export const normalizeCapabilitySourceHandoff = (value: unknown): CapabilitySourceHandoff | null => {
  if (!value || typeof value !== 'object') return null;
  const payload = value as Record<string, unknown>;
  const handoff: CapabilitySourceHandoff = {
    taskId: String(payload.taskId || ''),
    treeId: String(payload.treeId || ''),
    branchId: String(payload.branchId || ''),
    nodeId: String(payload.nodeId || ''),
    branchRole: normalizeUiBranchRole(String(payload.branchRole || '')),
    triggerText: String(payload.triggerText || ''),
    openPanel: payload.openPanel !== false,
  };
  if (!handoff.taskId || !handoff.treeId || !handoff.branchId || !handoff.nodeId) return null;
  if (!canApplyCapabilitySource(handoff.branchRole)) return null;
  return handoff;
};

export const writeCapabilitySourceHandoff = (storage: HandoffStorage, handoff: Omit<CapabilitySourceHandoff, 'openPanel'> & { openPanel?: boolean }) => {
  storage.setItem(CAPABILITY_SOURCE_HANDOFF_STORAGE_KEY, JSON.stringify({ ...handoff, openPanel: handoff.openPanel !== false }));
};

export const consumeCapabilitySourceHandoff = (storage: HandoffStorage): CapabilitySourceHandoff | null => {
  try {
    const raw = storage.getItem(CAPABILITY_SOURCE_HANDOFF_STORAGE_KEY);
    storage.removeItem(CAPABILITY_SOURCE_HANDOFF_STORAGE_KEY);
    return raw ? normalizeCapabilitySourceHandoff(JSON.parse(raw)) : null;
  } catch {
    storage.removeItem(CAPABILITY_SOURCE_HANDOFF_STORAGE_KEY);
    return null;
  }
};
```

- [ ] **Step 3: 让能力源抽屉支持初始任务**

在 `CapabilitySourcePanelProps` 中增加：

```typescript
  initialTaskId?: string;
```

在组件参数中接收 `initialTaskId`，并把加载任务的 effect 改为：

```typescript
    if (initialTaskId) {
      refreshTask(initialTaskId).catch(() => {
        if (!cancelled) setMessage('能力源任务读取失败');
      });
      return () => {
        cancelled = true;
      };
    }
```

这段要放在查询同分支任务列表之前。

- [ ] **Step 4: 梦境页调用新接口并写交接信息**

把 `exploreDreamCapabilitySources` 中直接调用 `/api/capability/explorations` 的逻辑替换为：

```typescript
      const result = await postJson<CapabilityDreamHandoffResponse>('/api/capability/explorations/from-dream', {
        version_id: activeRun.version_id,
        tree_id: lifeSelection.treeId,
        branch_id: lifeSelection.branchId,
        node_id: lifeSelection.nodeId,
        branch_role: lifeSelection.branchRole,
        trigger_source: 'dream_run',
        trigger_ref: activeRun.patch_id || activeRun.run_id,
        trigger_text: dreamCapabilityTriggerText || activeRun.summary?.headline || '',
      });
      setLifeSelection({
        treeId: result.target.tree_id,
        branchId: result.target.branch_id,
        nodeId: result.target.node_id,
        branchRole: result.target.branch_role,
      });
      writeCapabilitySourceHandoff(window.localStorage, {
        taskId: result.task.task_id,
        treeId: result.target.tree_id,
        branchId: result.target.branch_id,
        nodeId: result.target.node_id,
        branchRole: result.target.branch_role,
        triggerText: result.task.trigger_text,
      });
      setMessage(`已生成 ${result.candidates.length} 个能力源候选，正在打开成长页。`);
      navigate('/growth');
```

同时移除“必须先在成长页选中梦境模拟分支或定向成长分支节点”的前置拦截。

- [ ] **Step 5: 成长页消费交接信息**

在 `LifeTreePanel.tsx` 中：

```typescript
import { buildCapabilityTriggerText, consumeCapabilitySourceHandoff, CapabilitySourceHandoff } from './capabilitySourceModel';
```

增加状态和引用：

```typescript
  const [capabilityInitialTaskId, setCapabilityInitialTaskId] = useState('');
  const capabilityHandoffRef = useRef<CapabilitySourceHandoff | null>(
    typeof window === 'undefined' ? null : consumeCapabilitySourceHandoff(window.localStorage),
  );
```

在 `loadTreeDetail` 中优先选择交接节点，选中后打开面板：

```typescript
    const handoff = capabilityHandoffRef.current;
    const nextNode =
      (handoff?.treeId === treeId ? nextNodes.find((node) => node.node_id === handoff.nodeId) : null) ||
      nextNodes.find((node) => node.node_id === preferredNodeId) ||
      nextNodes.find((node) => node.node_id === lifeSelection.nodeId) ||
      nextNodes.find((node) => node.branch_id === preferredBranchId) ||
      nextNodes[0];
```

在 `selectNode` 后增加：

```typescript
      if (handoff?.treeId === treeId && nextNode.node_id === handoff.nodeId && handoff.openPanel) {
        setCapabilityInitialTaskId(handoff.taskId);
        setCapabilityPanelOpen(true);
        setMessage('已打开梦境能力源候选');
        capabilityHandoffRef.current = null;
      }
```

手动能力源按钮改为：

```typescript
              onClick={() => {
                setCapabilityInitialTaskId('');
                setCapabilityPanelOpen(true);
              }}
```

传给抽屉：

```typescript
          initialTaskId={capabilityInitialTaskId}
```

- [ ] **Step 6: 运行前端测试确认通过**

Run:

```powershell
cd frontend
npm.cmd run test
```

Expected: PASS。

---

## Task 5: 全量验证和 QA

**Files:**
- No source edit unless verification exposes defects.

- [ ] **Step 1: 后端全量单元测试**

```powershell
python -m unittest discover -s tests -v
```

Expected: PASS。

- [ ] **Step 2: 前端测试、类型检查、构建**

```powershell
cd frontend
npm.cmd run test
npm.cmd run lint
npm.cmd run build
```

Expected: all PASS。

- [ ] **Step 3: 启动本地服务做页面 QA**

如果 `8877` 空闲：

```powershell
$env:APP_PORT='8877'
$env:USE_LLM_STUB='true'
Start-Process -WindowStyle Hidden -FilePath python -ArgumentList '-m','scripts.run_dev' -WorkingDirectory 'D:\AI_dream\ai-dream-agent'
```

打开：

```text
http://127.0.0.1:8877/dream
```

检查：

- 梦境页按钮仍然显示“探索能力源”。
- 点击后不会要求用户先去成长页选分支。
- 成长页打开后选中自动生成的梦境模拟分支节点。
- 能力源抽屉自动打开，并展示金融能力源候选。
- 不点击“一键应用”时主分支没有知识包绑定。

- [ ] **Step 4: 收尾检查**

```powershell
git diff --check
git status --short
```

Expected: no whitespace errors；只出现本轮计划内文件修改和既有未跟踪临时文件。

## 自检

- 主分支隔离：Task 1 和 Task 2 明确要求主分支不能承载任务或知识绑定。
- 梦境到成长页联动：Task 4 通过一次性交接信息完成自动选中和自动开抽屉。
- 外部能力源：复用 V1.3 已有连接器和候选模型，本轮只补自动触发，不扩大下载执行边界。
- 页面拥挤问题：继续使用成长页二级抽屉，不向主画布塞新大模块。
- TDD：后端和前端都先写失败测试，再写实现。
