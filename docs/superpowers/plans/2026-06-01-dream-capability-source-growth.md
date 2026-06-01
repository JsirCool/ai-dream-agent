# 梦境能力源探索与成长页联动实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 做出第一版“梦境/定向成长发现方向后，自动到外部来源寻找能力源，并允许用户一键应用到模拟分支”的闭环。首个验证场景固定为：梦境未来节点出现“大学选择金融专业”后，系统识别金融成长方向，检索 Hugging Face、论文检索、Wiki 百科等外部来源，把可用资料或模型/工具元信息作为候选能力源展示，并在用户点击“一键应用”后只写入目标模拟分支，不污染主分支。

**Architecture:** 新增独立的“能力源探索”后端服务和数据库表，不复用现有内部 `skill_candidate` 表，避免把外部资料误当成系统技能。探索服务负责方向识别、外部连接器、候选落库、下载状态和应用状态；应用时复用现有知识包和知识绑定，把资料类来源写入知识包并绑定到目标分支/节点；模型和工具类来源先保存元信息、说明和入口，不注册为可执行工具。前端在成长页用二级抽屉承载能力源面板，在梦境页提供轻量入口。

**Tech Stack:** Python 标准库 HTTP 服务、SQLite、`unittest`、React、TypeScript、Vite、现有 `api`/`postJson` 请求封装、现有生命树和知识包服务。

---

## 当前约束

- 主分支是原点和基准，任何梦境结果、能力源、外部资料、模型和工具都不能应用到主分支。
- 分支类型固定表达为：主分支、梦境模拟分支、定向成长分支。代码里需要兼容旧数据的 `simulation`，但新逻辑要把它视为“梦境模拟分支”。
- “获取 skill”在这个功能里指外部能力源获取，不是让大模型自我总结并打包成内部系统技能。
- 梦境分支如果发现“大学选择金融专业”，必须能映射到金融能力方向，并触发金融相关能力源探索。
- 资料类来源自动下载全文；模型/工具类来源先下载元信息，用户点击“一键应用”时再下载说明、入口清单和可落地内容。
- 一键应用等同用户审核通过，但不是保证全部成功；允许部分候选成功、部分失败，并给出逐项报告。
- 外部工具硬沙箱暂时不做。本轮不执行外部工具、不加载模型权重、不把外部工具注册为可调用系统工具。
- 成本和存储膨胀暂时不作为阻断条件。

## 现有代码入口

- 后端路由集中在 `D:\AI_dream\ai-dream-agent\backend\aidream\web.py`，生命树接口和知识包接口都在这里分发。
- 生命树服务在 `D:\AI_dream\ai-dream-agent\backend\aidream\life_services.py`，目前根分支写入 `main`，干预分支写入旧值 `simulation`。
- 知识包服务在 `D:\AI_dream\ai-dream-agent\backend\aidream\knowledge_services.py`，可以创建知识包、导入来源、发布高风险知识包、绑定到树/分支/节点。
- 数据库主结构在 `D:\AI_dream\ai-dream-agent\backend\migrations\001_v1_schema.sql`，轻量迁移在 `D:\AI_dream\ai-dream-agent\backend\aidream\database.py`。
- 成长页入口是 `D:\AI_dream\ai-dream-agent\frontend\src\pages\Growth.tsx`，主要画布是 `D:\AI_dream\ai-dream-agent\frontend\src\pages\config\LifeTreePanel.tsx`。
- 梦境页入口是 `D:\AI_dream\ai-dream-agent\frontend\src\pages\Dream.tsx`，现有内容偏梦境整理和内部技能候选。
- 前端通用类型在 `D:\AI_dream\ai-dream-agent\frontend\src\types.ts`，请求封装在 `D:\AI_dream\ai-dream-agent\frontend\src\lib\api.ts`。

## 数据模型

新增三张表，全部放进主迁移文件，同时在轻量迁移里用 `CREATE TABLE IF NOT EXISTS` 兼容旧库。

### `capability_exploration_task`

记录一次能力源探索任务。

```sql
CREATE TABLE IF NOT EXISTS capability_exploration_task (
  task_id TEXT PRIMARY KEY,
  version_id TEXT NOT NULL,
  tree_id TEXT NOT NULL,
  branch_id TEXT NOT NULL,
  node_id TEXT NOT NULL DEFAULT '',
  branch_role TEXT NOT NULL DEFAULT '',
  direction_key TEXT NOT NULL,
  direction_label TEXT NOT NULL,
  trigger_source TEXT NOT NULL DEFAULT 'manual',
  trigger_ref TEXT NOT NULL DEFAULT '',
  trigger_text TEXT NOT NULL DEFAULT '',
  search_plan_json TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'pending',
  status_reason TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY (tree_id) REFERENCES life_tree(tree_id) ON DELETE CASCADE,
  FOREIGN KEY (branch_id) REFERENCES life_branch(branch_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_capability_task_scope
ON capability_exploration_task(version_id, tree_id, branch_id, node_id);

CREATE INDEX IF NOT EXISTS idx_capability_task_direction
ON capability_exploration_task(direction_key, status);
```

状态取值：

- `pending`：已创建，尚未开始搜索。
- `exploring`：正在搜索或下载。
- `ready`：候选已生成，等待用户一键应用。
- `partial`：部分候选失败，但有可用候选。
- `applied`：至少一个候选已成功应用。
- `failed`：没有可用候选或服务失败。

### `capability_source_candidate`

记录外部候选能力源。

```sql
CREATE TABLE IF NOT EXISTS capability_source_candidate (
  candidate_id TEXT PRIMARY KEY,
  task_id TEXT NOT NULL,
  source_kind TEXT NOT NULL,
  platform TEXT NOT NULL,
  title TEXT NOT NULL,
  source_url TEXT NOT NULL DEFAULT '',
  license_text TEXT NOT NULL DEFAULT '',
  risk_level TEXT NOT NULL DEFAULT 'medium',
  summary TEXT NOT NULL DEFAULT '',
  content TEXT NOT NULL DEFAULT '',
  metadata_json TEXT NOT NULL DEFAULT '{}',
  download_status TEXT NOT NULL DEFAULT 'metadata_only',
  check_status TEXT NOT NULL DEFAULT 'pending',
  apply_status TEXT NOT NULL DEFAULT 'pending',
  score REAL NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY (task_id) REFERENCES capability_exploration_task(task_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_capability_candidate_task
ON capability_source_candidate(task_id, apply_status, check_status);
```

`source_kind` 首版取值：

- `material`：资料、教程、百科正文、论文摘要或全文。
- `model`：模型仓库、模型卡、模型文件清单。
- `tool`：工具仓库、工具说明、可安装入口。
- `paper`：论文检索结果。
- `wiki`：百科结果。

下载状态：

- `metadata_only`：只有元信息。
- `full_text_downloaded`：资料类已下载全文，模型/工具类已下载说明和入口清单。
- `download_failed`：下载失败但候选仍保留。

检查状态：

- `pending`：尚未检查。
- `checked`：基础检查通过。
- `needs_attention`：许可证、内容完整性或风险提示需要用户注意。

### `capability_application`

记录一键应用后的实际落点。

```sql
CREATE TABLE IF NOT EXISTS capability_application (
  application_id TEXT PRIMARY KEY,
  candidate_id TEXT NOT NULL,
  task_id TEXT NOT NULL,
  version_id TEXT NOT NULL,
  tree_id TEXT NOT NULL,
  branch_id TEXT NOT NULL,
  node_id TEXT NOT NULL DEFAULT '',
  direction_key TEXT NOT NULL,
  target_type TEXT NOT NULL,
  target_id TEXT NOT NULL,
  effect_type TEXT NOT NULL DEFAULT 'branch_knowledge',
  is_callable INTEGER NOT NULL DEFAULT 0,
  apply_status TEXT NOT NULL DEFAULT 'applied',
  apply_report_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY (candidate_id) REFERENCES capability_source_candidate(candidate_id) ON DELETE CASCADE,
  FOREIGN KEY (task_id) REFERENCES capability_exploration_task(task_id) ON DELETE CASCADE,
  FOREIGN KEY (tree_id) REFERENCES life_tree(tree_id) ON DELETE CASCADE,
  FOREIGN KEY (branch_id) REFERENCES life_branch(branch_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_capability_application_scope
ON capability_application(version_id, tree_id, branch_id, node_id, direction_key);
```

`target_type` 首版取值：

- `knowledge_pack`：创建或复用了知识包。
- `knowledge_source`：导入了知识来源。
- `knowledge_binding`：绑定到了目标分支/节点。
- `artifact_manifest`：保存了模型/工具的说明和入口清单，但不可执行。

## 后端实现

### 1. 先写后端失败测试

- [ ] 新建 `D:\AI_dream\ai-dream-agent\tests\test_capability_source_exploration.py`。
- [ ] 测试文件复用 `tests\test_v13_life_tree_rag.py` 的临时库、`initialize_database`、`VersionService`、`LifeTreeService` 模式。
- [ ] 写 `test_schema_has_capability_source_tables`：初始化数据库后断言三张新表存在。
- [ ] 写 `test_main_branch_cannot_start_capability_exploration`：创建树后拿根分支，调用能力源服务创建探索任务，断言抛出 `ServiceError`，错误码为 `capability_source_main_branch_forbidden`。
- [ ] 写 `test_finance_dream_trigger_creates_finance_task_and_external_candidates`：创建梦境模拟分支，触发文本为“梦里我大学选择金融专业，后来做量化投资”，断言方向是 `finance`，候选平台包含 `wiki`、`paper`、`huggingface`，资料类候选是全文下载状态，模型类候选是元信息状态。
- [ ] 写 `test_one_click_apply_binds_material_to_simulation_branch_only`：选择资料类候选一键应用，断言新增知识包、知识来源、知识绑定都指向模拟分支，主分支没有新增绑定。
- [ ] 写 `test_formal_direction_copy_resets_candidate_check_status`：把梦境任务另存为定向成长任务时，候选复制为待重新检查，`check_status` 回到 `pending`，`apply_status` 回到 `pending`，目标分支为定向成长分支。

建议测试辅助函数：

```python
def _create_version(self) -> dict:
    from aidream.services import VersionService

    versions = VersionService(self.database_url)
    version = versions.create_version(
        {"version_id": "v_capability", "version_no": "V-capability", "version_name": "能力源测试"}
    )
    versions.activate(version["version_id"])
    return version


def _create_tree_and_branch(self, branch_role: str = "dream_simulation") -> tuple[dict, dict, dict]:
    from aidream.life_services import InterventionService, LifeTreeService

    version = self._create_version()
    trees = LifeTreeService(self.database_url)
    tree = trees.create_tree({"version_id": version["version_id"], "life_seed": {"name": "测试人生"}})
    root_branch = trees.list_branches(tree["tree_id"])[0]
    college_node = [node for node in trees.list_nodes(root_branch["branch_id"]) if node["stage_key"] == "college"][0]
    result = InterventionService(self.database_url).create_intervention(
        college_node["node_id"],
        {
            "intervention_type": "dream",
            "prompt": "大学选择金融专业",
            "branch_name": "金融梦境分支",
            "branch_role": branch_role,
        },
    )
    branch = result["branch"]
    node = trees.list_nodes(branch["branch_id"])[0]
    return tree, branch, node
```

预期首次运行：

```powershell
python -m unittest tests.test_capability_source_exploration -v
```

应失败在模块不存在或表不存在。

### 2. 增加数据库结构

- [ ] 修改 `D:\AI_dream\ai-dream-agent\backend\migrations\001_v1_schema.sql`，在知识包相关表之后加入三张能力源表和索引。
- [ ] 修改 `D:\AI_dream\ai-dream-agent\backend\aidream\database.py`，在 `_run_lightweight_migrations` 末尾增加同样的 `CREATE TABLE IF NOT EXISTS` 脚本。
- [ ] 不删除旧表、不改现有主键、不迁移历史 `simulation` 数据。
- [ ] 运行：

```powershell
python -m unittest tests.test_capability_source_exploration.CapabilitySourceExplorationTest.test_schema_has_capability_source_tables -v
```

通过后再进入服务层。

### 3. 增加分支角色兼容辅助

- [ ] 在 `D:\AI_dream\ai-dream-agent\backend\aidream\life_services.py` 新增函数：

```python
BRANCH_ROLE_MAIN = "main"
BRANCH_ROLE_DREAM_SIMULATION = "dream_simulation"
BRANCH_ROLE_DIRECTED_GROWTH = "directed_growth"
BRANCH_ROLE_LEGACY_SIMULATION = "simulation"


def normalize_branch_role(role: str) -> str:
    value = str(role or "").strip()
    if value == BRANCH_ROLE_LEGACY_SIMULATION:
        return BRANCH_ROLE_DREAM_SIMULATION
    if value in {BRANCH_ROLE_MAIN, BRANCH_ROLE_DREAM_SIMULATION, BRANCH_ROLE_DIRECTED_GROWTH}:
        return value
    return value


def display_branch_role(role: str) -> str:
    normalized = normalize_branch_role(role)
    if normalized == BRANCH_ROLE_MAIN:
        return "主分支"
    if normalized == BRANCH_ROLE_DIRECTED_GROWTH:
        return "定向成长分支"
    if normalized == BRANCH_ROLE_DREAM_SIMULATION:
        return "梦境模拟分支"
    return "模拟分支"
```

- [ ] 修改 `InterventionService.create_intervention`，允许 payload 传入 `branch_role`。
- [ ] 只允许写入 `dream_simulation` 或 `directed_growth`；非法值回退为 `dream_simulation`。
- [ ] 兼容旧调用：没有传 `branch_role` 时仍然写 `simulation` 或改为写 `dream_simulation`。推荐写 `dream_simulation`，并同步更新现有测试期望。
- [ ] 修改 `D:\AI_dream\ai-dream-agent\tests\test_v13_life_tree_rag.py` 中对干预分支角色的断言，使用 `normalize_branch_role` 后等于 `dream_simulation`，避免旧值兼容问题。

验证：

```powershell
python -m unittest discover -s tests -p test_v13_life_tree_rag.py -v
```

### 4. 新增能力源服务

- [ ] 新建 `D:\AI_dream\ai-dream-agent\backend\aidream\capability_services.py`。
- [ ] 服务类命名为 `CapabilitySourceService`。
- [ ] 数据类命名为 `CapabilityDirection` 和 `CapabilityCandidateDraft`。
- [ ] 连接器基类命名为 `CapabilitySourceConnector`。
- [ ] 首版连接器：
  - `WikiCapabilityConnector`
  - `PaperCapabilityConnector`
  - `HuggingFaceCapabilityConnector`
  - `ModelScopeCapabilityConnector`
  - `StaticFinanceFixtureConnector`
- [ ] `StaticFinanceFixtureConnector` 用于测试和离线兜底，不作为最终“自我总结打包”来源；它返回带外部 URL、平台、标题和内容片段的固定候选。
- [ ] 默认探索流程优先调用真实连接器，真实连接器失败时记录失败原因并追加静态兜底候选，保证离线测试可重复。

核心公共方法：

```python
class CapabilitySourceService:
    def __init__(self, database_url: str, connectors: list[CapabilitySourceConnector] | None = None) -> None:
        ...

    def create_task(self, payload: dict[str, Any]) -> dict[str, Any]:
        ...

    def explore_task(self, task_id: str) -> dict[str, Any]:
        ...

    def get_task(self, task_id: str) -> dict[str, Any]:
        ...

    def list_tasks(self, version_id: str, branch_id: str | None = None, node_id: str | None = None) -> list[dict[str, Any]]:
        ...

    def apply_candidates(self, task_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        ...

    def copy_task_to_branch(self, task_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        ...
```

方向识别规则：

```python
FINANCE_KEYWORDS = {
    "金融",
    "金融专业",
    "投资",
    "量化",
    "股票",
    "银行",
    "证券",
    "基金",
    "会计",
    "风控",
    "portfolio",
    "risk management",
}
```

如果触发文本或节点内容命中这些词，返回：

```python
CapabilityDirection(
    direction_key="finance",
    direction_label="金融能力",
    risk_level="finance",
    queries=[
        "金融学 入门 原理",
        "投资组合 风险管理",
        "量化金融 数据分析",
        "finance portfolio risk model",
    ],
)
```

主分支保护：

- [ ] `create_task` 必须读取 `life_branch`。
- [ ] `normalize_branch_role(branch["branch_role"]) == "main"` 时抛出：

```python
ServiceError(409, "capability_source_main_branch_forbidden", "能力源只能应用到梦境模拟分支或定向成长分支")
```

- [ ] `apply_candidates` 再次做同样保护，不能只在创建任务时检查。
- [ ] `copy_task_to_branch` 也必须拒绝主分支。

下载策略：

- [ ] 资料、论文、百科：创建候选时尽量写入 `content`，状态设为 `full_text_downloaded`。
- [ ] 模型、工具：创建候选时写入 `metadata_json`，状态设为 `metadata_only`。
- [ ] 一键应用模型/工具时下载说明、模型卡、仓库入口或文件清单，状态可更新为 `full_text_downloaded`，但 `capability_application.is_callable` 必须为 `0`。

### 5. 一键应用接入知识包

- [ ] 在 `CapabilitySourceService.apply_candidates` 中复用 `KnowledgePackService`。
- [ ] 资料类候选应用时创建知识包：

```python
pack_payload = {
    "version_id": task["version_id"],
    "pack_key": f"capability_{task['direction_key']}_{task['task_id'][:8]}",
    "pack_type": "professional_domain",
    "display_name": f"{task['direction_label']}能力源",
    "domain_key": task["direction_key"],
    "risk_level": task.get("risk_level") or "finance",
    "boundary_policy": {
        "allowed_scope": "仅用于目标模拟分支的人生推演、学习资料检索和能力成长参考。",
        "disallowed_scope": "不得作为现实投资建议、不得污染主分支、不得自动执行外部工具。",
    },
    "manifest": {
        "source": "capability_source",
        "task_id": task["task_id"],
        "branch_id": task["branch_id"],
        "node_id": task["node_id"],
    },
}
```

- [ ] 调用 `create_pack` 后再调用 `publish_pack`。金融风险知识包必须带边界，否则发布会失败。
- [ ] 调用 `import_source` 写入候选内容：

```python
source_payload = {
    "source_type": "capability_source",
    "title": candidate["title"],
    "content": candidate["content"] or candidate["summary"],
    "metadata": {
        "candidate_id": candidate["candidate_id"],
        "platform": candidate["platform"],
        "source_url": candidate["source_url"],
        "license_text": candidate["license_text"],
    },
    "available_from_node_id": task["node_id"],
}
```

- [ ] 调用 `bind_pack` 绑定到目标树/分支/节点：

```python
binding_payload = {
    "tree_id": task["tree_id"],
    "branch_id": task["branch_id"],
    "node_id": task["node_id"],
    "pack_id": pack["pack_id"],
    "effect_type": "inherit",
    "weight": 1.0,
    "binding_source": "capability_source",
    "unlock_reason": "一键应用能力源",
    "mastery_tier": 25,
    "mastery_reason": "外部能力源初始绑定",
}
```

- [ ] 每创建一个包、来源、绑定，都写入 `capability_application`。
- [ ] 候选成功后更新 `capability_source_candidate.apply_status = 'applied'`。
- [ ] 任务至少一个成功时更新为 `applied`，全部失败时更新为 `failed`，部分失败时返回 `partial` 报告。
- [ ] 模型/工具类候选应用时只写 `artifact_manifest` 记录，并将 `is_callable` 设为 `0`。

验证：

```powershell
python -m unittest tests.test_capability_source_exploration -v
```

### 6. 增加 API 路由

- [ ] 修改 `D:\AI_dream\ai-dream-agent\backend\aidream\web.py`。
- [ ] 导入 `CapabilitySourceService`。
- [ ] 在 `_handle_api` 中实例化：

```python
capability_sources = CapabilitySourceService(context.settings.database_url)
```

- [ ] 新增接口：

```text
POST /api/capability/explorations
GET  /api/capability/explorations?version_id=...&branch_id=...&node_id=...
GET  /api/capability/explorations/{task_id}
POST /api/capability/explorations/{task_id}/explore
POST /api/capability/explorations/{task_id}/apply
POST /api/capability/explorations/{task_id}/copy-to-branch
```

创建任务请求：

```json
{
  "version_id": "v1_3",
  "tree_id": "tree_x",
  "branch_id": "branch_dream",
  "node_id": "node_college",
  "trigger_source": "dream_node",
  "trigger_ref": "dream_run_or_node_id",
  "trigger_text": "大学选择金融专业，后来进入投行和量化研究"
}
```

创建任务响应：

```json
{
  "task": {
    "task_id": "cap_task_x",
    "direction_key": "finance",
    "direction_label": "金融能力",
    "status": "pending"
  },
  "candidates": []
}
```

一键应用请求：

```json
{
  "candidate_ids": ["cap_src_1", "cap_src_2"],
  "apply_mode": "one_click"
}
```

一键应用响应：

```json
{
  "task": {"task_id": "cap_task_x", "status": "applied"},
  "applied": [
    {
      "candidate_id": "cap_src_1",
      "target_type": "knowledge_binding",
      "target_id": "kbind_x",
      "status": "applied"
    }
  ],
  "failed": []
}
```

- [ ] 在 `tests\test_capability_source_exploration.py` 增加 `test_web_routes_include_capability_source_endpoints`，用 `inspect.getsource(web.create_handler)` 断言接口字符串存在。

## 前端实现

### 7. 增加类型和前端纯逻辑测试

- [ ] 修改 `D:\AI_dream\ai-dream-agent\frontend\src\types.ts`，新增：

```ts
export interface CapabilityExplorationTask {
  task_id: string;
  version_id: string;
  tree_id: string;
  branch_id: string;
  node_id: string;
  branch_role: string;
  direction_key: string;
  direction_label: string;
  trigger_source: string;
  trigger_ref: string;
  trigger_text: string;
  search_plan?: Record<string, unknown>;
  status: string;
  status_reason: string;
  created_at: string;
  updated_at: string;
}

export interface CapabilitySourceCandidate {
  candidate_id: string;
  task_id: string;
  source_kind: string;
  platform: string;
  title: string;
  source_url: string;
  license_text: string;
  risk_level: string;
  summary: string;
  content?: string;
  metadata?: Record<string, unknown>;
  download_status: string;
  check_status: string;
  apply_status: string;
  score: number;
  created_at: string;
  updated_at: string;
}
```

- [ ] 新建 `D:\AI_dream\ai-dream-agent\frontend\src\pages\config\capabilitySourceModel.ts`。
- [ ] 新建 `D:\AI_dream\ai-dream-agent\frontend\src\pages\config\capabilitySourceModel.test.ts`。
- [ ] 纯逻辑函数：
  - `formatCapabilityStatus(status: string): string`
  - `formatSourceKind(kind: string): string`
  - `formatDownloadStatus(status: string): string`
  - `canApplyCapabilitySource(branchRole: string): boolean`
  - `normalizeUiBranchRole(role: string): 'main' | 'dream_simulation' | 'directed_growth' | string`
- [ ] 测试断言：
  - `main` 不能应用。
  - `simulation` 被显示和判断为梦境模拟分支。
  - `dream_simulation`、`directed_growth` 可以应用。
  - `metadata_only` 显示为“仅元信息”。

验证：

```powershell
cd frontend
npm.cmd run test
```

### 8. 成长页二级抽屉

- [ ] 新建 `D:\AI_dream\ai-dream-agent\frontend\src\pages\config\CapabilitySourcePanel.tsx`。
- [ ] 面板只作为二级抽屉或右侧栏出现，不占用生命树主画布默认空间。
- [ ] 面板 props：

```ts
interface CapabilitySourcePanelProps {
  versionId: string;
  treeId: string;
  branchId: string;
  nodeId: string;
  branchRole: string;
  triggerText: string;
  onClose: () => void;
}
```

- [ ] 面板功能：
  - 当前方向卡：显示识别出的方向、来源节点、分支类型。
  - “开始探索”按钮：调用 `POST /api/capability/explorations`，随后调用 `POST /api/capability/explorations/{task_id}/explore`。
  - 候选列表：按平台、类型、下载状态、检查状态展示。
  - “一键应用”按钮：默认应用已检查或可用的候选；点击后调用 apply 接口。
  - 应用报告：显示成功、失败、知识包绑定目标。
  - 主分支保护态：如果当前分支是主分支，只显示说明和禁用按钮。
- [ ] 修改 `D:\AI_dream\ai-dream-agent\frontend\src\pages\config\LifeTreePanel.tsx`。
- [ ] 在当前选中节点的操作区增加“能力源”图标按钮，图标用 `lucide-react` 里的 `Search` 或 `Sparkles`。
- [ ] 打开按钮时把当前选中的 `tree_id`、`branch_id`、`node_id`、`branch_role` 和节点文本作为 `CapabilitySourcePanel` 的 props。
- [ ] 抽屉宽度桌面端 360 到 420 像素；移动端使用底部弹层。
- [ ] 不在主画布里新增大卡片，避免成长页拥挤。

### 9. 梦境页联动入口

- [ ] 修改 `D:\AI_dream\ai-dream-agent\frontend\src\pages\Dream.tsx`。
- [ ] 在梦境结果区域或梦境补丁区域增加轻量入口：“探索能力源”。
- [ ] 入口只在当前梦境结果能定位到模拟分支或用户选择目标模拟分支后启用。
- [ ] 请求体 `trigger_source` 使用 `dream_run` 或 `dream_patch`。
- [ ] `trigger_text` 使用梦境摘要、未来节点文本、梦境补丁描述拼接后的短文本。
- [ ] 不把梦境结果写入主分支，不调用内部 `skill_candidate` 晋升逻辑。
- [ ] 成功创建任务后跳转或打开能力源抽屉，展示候选。

## 外部连接器策略

### 10. 连接器细节

- [ ] `WikiCapabilityConnector`：
  - 首版调用百科搜索或摘要接口。
  - 成功时返回 `source_kind='wiki'`，`platform='wiki'`。
  - 对金融方向优先查“金融学”“投资组合”“风险管理”。
  - 摘要或正文写入 `content`，状态为 `full_text_downloaded`。
- [ ] `PaperCapabilityConnector`：
  - 首版使用论文检索接口或可公开访问的论文元信息接口。
  - 成功时返回 `source_kind='paper'`，`platform='paper'`。
  - 有摘要写摘要，有可获取正文时写正文，否则 `download_status='metadata_only'` 并 `check_status='needs_attention'`。
- [ ] `HuggingFaceCapabilityConnector`：
  - 调用模型搜索接口。
  - 成功时返回 `source_kind='model'`，`platform='huggingface'`。
  - 搜索关键词来自方向查询，例如 `finance risk model`、`financial sentiment`。
  - 创建候选时只保存模型卡摘要和元信息，不下载权重。
- [ ] `ModelScopeCapabilityConnector`：
  - 使用与 Hugging Face 同样的候选结构。
  - 如果接口不可用或网络失败，返回空列表并记录失败，不影响其他连接器。
- [ ] 所有真实连接器都要设置短超时，失败后不能让整个任务失败。

### 11. 外部来源真实性要求

- [ ] 每个候选必须至少有一个外部可追踪字段：`source_url`、平台标识、仓库名、论文编号或百科标题。
- [ ] 候选的 `metadata_json` 必须记录 `connector_name` 和原始返回中的核心字段。
- [ ] 不允许只用大模型生成“金融能力包”后直接写为候选。
- [ ] 大模型后续最多只能用于摘要、排序和解释，不能替代外部来源本身。

## 定向成长另存逻辑

### 12. 梦境任务另存为正式方向

- [ ] 在 `CapabilitySourceService.copy_task_to_branch` 中实现复制。
- [ ] 输入必须包含 `target_branch_id` 和可选 `target_node_id`。
- [ ] 目标分支不能是主分支。
- [ ] 目标分支角色建议是 `directed_growth`；旧 `simulation` 允许兼容但返回警告。
- [ ] 新任务继承 `direction_key`、`direction_label`、`trigger_text`、`search_plan_json`。
- [ ] 候选复制时：
  - `candidate_id` 重新生成。
  - `check_status` 重置为 `pending`。
  - `apply_status` 重置为 `pending`。
  - `download_status` 保留，但模型/工具类如果只有元信息仍保持 `metadata_only`。
  - `metadata_json` 增加 `copied_from_candidate_id`。
- [ ] 不复制 `capability_application`，必须由用户在正式方向里重新一键应用。

## 验证清单

- [ ] 后端新增测试：

```powershell
python -m unittest tests.test_capability_source_exploration -v
```

- [ ] 旧生命树和知识包测试：

```powershell
python -m unittest discover -s tests -p test_v13_life_tree_rag.py -v
```

- [ ] 全部后端测试：

```powershell
python -m unittest discover -s tests -v
```

- [ ] 前端纯逻辑测试：

```powershell
cd frontend
npm.cmd run test
```

- [ ] 前端类型检查：

```powershell
cd frontend
npm.cmd run lint
```

- [ ] 前端构建：

```powershell
cd frontend
npm.cmd run build
```

- [ ] 手动体验：
  - 创建人生树。
  - 从大学节点创建梦境模拟分支，提示词包含“大学选择金融专业”。
  - 打开能力源抽屉，点击开始探索。
  - 确认候选包含百科、论文、Hugging Face。
  - 点击一键应用。
  - 回到知识包或节点检索，确认金融资料只对目标模拟分支可见。
  - 切回主分支，确认没有能力源绑定和知识检索污染。

## 非目标

- 本轮不实现外部工具执行沙箱。
- 本轮不把 Hugging Face 或 ModelScope 模型注册为可调用系统技能。
- 本轮不把能力源应用到主分支。
- 本轮不做成本配额和存储回收。
- 本轮不把所有成长方向一次性补全；金融方向是第一条端到端样板。

## 完成标准

- 梦境或成长节点文本包含“大学选择金融专业”时，系统能稳定识别为金融能力方向。
- 能力源候选来自外部连接器或带外部 URL 的离线兜底，不是纯模型自我生成。
- 用户点击一键应用后，资料类候选进入知识包并绑定到目标模拟分支/节点。
- 主分支创建和应用能力源都会被拒绝。
- 梦境任务另存为定向成长任务时，候选会复制为待重新检查状态。
- 成长页通过二级抽屉承载能力源，不让主画布继续拥挤。
- 所有验证命令通过。
