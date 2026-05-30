# 系统 Skill 运行时同源管理设计稿

## 目标

配置页中的“系统内置 Skill”必须展示平台实际运行时使用的 Skill。用户在页面中查看、编辑和恢复默认内容时，操作对象必须和后端模型调用读取的内容一致，不能继续维护只存在于浏览器 `localStorage` 的静态副本。

## 当前问题

当前前端 `SYSTEM_SKILL_DEFINITIONS` 仅展示 11 项，其中 `dream_memory_refinement` 是概念汇总，不是后端实际读取的专项 Skill。磁盘 `skills/` 目录中已有 15 个真实 Skill，前端遗漏了：

1. `persona_style_extraction`
2. `persona_consolidation`
3. `dream_memory_organization`
4. `dream_persona_correction_judge`
5. `dream_skill_candidate_generator`

当前页面保存编辑内容时只写入 `localStorage`。模型仍然读取磁盘 `skills/<name>/SKILL.md`，因此页面显示内容与实际运行内容可能不一致。

## 设计决策

### 单一事实来源

后端 `SkillContentService` 负责系统 Skill 目录和运行时内容读取。前端不再维护系统 Skill 正文副本。

系统 Skill 目录固定包含 15 个可运行 Skill：

| Skill Key | 页面名称 | 分类 |
| --- | --- | --- |
| `ai_dream_generation_orchestrator` | AI 生成总调度 | 生成编排 |
| `persona_style_extraction` | 人设生成蒸馏 | 人设 |
| `persona_consolidation` | 人设全局汇总整理 | 人设 |
| `life_stage_simulation` | 人生阶段模拟 | 人生树 |
| `life_event_expansion` | 经历事件展开 | 人生树 |
| `intervention_branch_simulation` | 干预分支模拟 | 人生树 |
| `life_node_chat_context` | 节点对话上下文 | 对话 |
| `node_chat_memory_condensation` | 节点聊天记忆整理 | 记忆 |
| `knowledge_pack_definition` | 知识包定义 | 知识库 |
| `knowledge_pack_unlock` | 知识包自动解锁 | 知识库 |
| `knowledge_mastery_evaluation` | 知识掌握度评估 | 知识库 |
| `scoped_rag_evidence_composition` | 节点 RAG 证据组装 | 知识库 |
| `dream_memory_organization` | 做梦：新记忆点压缩 | 做梦 |
| `dream_persona_correction_judge` | 做梦：人设修正判断 | 做梦 |
| `dream_skill_candidate_generator` | 做梦：Skill 候选生成 | 做梦 |

`dream_memory_refinement` 不再作为系统 Skill 展示。它只是三个做梦专项 Skill 的概念汇总。

### 可回退覆盖层

仓库内 `skills/<name>/SKILL.md` 保持为内置默认值，不由配置页直接覆盖。

用户保存自定义内容时，后端写入：

```text
data/system_skill_overrides/<skill_key>/SKILL.md
```

运行时读取顺序：

1. 已存在的覆盖文件。
2. 仓库内默认 `SKILL.md`。
3. 文件缺失时返回 `missing`，继续使用代码内置 prompt 兜底。

恢复默认值时只删除该 Skill 的覆盖文件，不修改仓库默认文件。

### API

新增：

```text
GET    /api/system-skills
PATCH  /api/system-skills/:skill_key
DELETE /api/system-skills/:skill_key/override
```

`GET` 返回目录项、有效正文、默认文件路径、当前读取路径、运行状态和是否已自定义。

`PATCH` 只接受目录中存在的 `skill_key`，正文不能为空，并设置长度上限。路径由后端固定映射，不能由客户端传入。

`DELETE` 只删除固定覆盖目录下对应 Skill 的覆盖文件。不存在覆盖时也返回当前默认状态，保持幂等。

### 前端交互

系统 Skill 页：

- 默认仍进入 `skill沉淀`。
- 切换到“系统内置 Skill”后，请求后端目录。
- 左侧列表展示全部 15 个真实 Skill。
- 右侧展示有效 `SKILL.md` 内容。
- 状态标记区分：`内置默认`、`已自定义`、`文件缺失`。
- 点击保存后弹出确认框，确认后请求后端写入覆盖层。
- 已自定义 Skill 显示“恢复默认”，确认后请求后端删除覆盖层。
- 请求失败时保留编辑内容，并展示错误提示。

不再使用 `localStorage` 保存系统 Skill 正文。旧的本地草稿可以忽略，不再作为运行时来源。

## 安全边界

- API 不接受客户端路径。
- Skill key 必须来自后端固定目录。
- 覆盖文件只能写入 `data/system_skill_overrides`。
- 正文必须为非空字符串，并限制最大长度。
- 恢复默认只删除单个固定 Skill 覆盖文件。
- 后端读取失败时保留现有代码 prompt 兜底，不中断用户流程。

## 测试

后端：

1. 目录返回 15 个真实 Skill，且不包含 `dream_memory_refinement`。
2. 覆盖保存后，`GenerationSkillService.prompt_payload()` 读取覆盖正文。
3. 恢复默认后，运行时重新读取仓库默认正文。
4. 未知 key、空正文、超长正文被拒绝。
5. 删除不存在覆盖文件保持幂等。

前端：

1. 后端目录映射为列表状态。
2. `已自定义` 状态显示恢复默认。
3. 保存和恢复默认均调用后端 API。
4. 请求失败时保留用户编辑内容并显示错误。

完整回归：

```powershell
python -m unittest tests.test_v1_flow tests.test_v13_life_tree_rag
python scripts\smoke.py
cd frontend
npm.cmd run lint
npm.cmd test
npm.cmd run build
```
