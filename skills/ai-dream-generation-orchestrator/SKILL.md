---
name: ai-dream-generation-orchestrator
description: 当 AI Dream Agent 需要由模型生成、整理、判断或回流内容时使用，包括人设生成、记忆处理、人生树阶段模拟、干预分支、知识包定义、知识掌握度评估、RAG 证据组装、评测回流和 Skill 候选生成。此 Skill 负责选择正确专项能力、检查上下文边界、规定输出合同，并防止跨节点、跨分支、未来知识和用户口吻污染。
---

# AI Dream Generation Orchestrator

这个 Skill 是 AI Dream Agent 的生成总入口。它不直接替代所有专项 Skill，而是在任何模型生成前完成四件事：

1. 判断当前任务属于哪类生成。
2. 检查需要装配哪些上下文。
3. 选择或声明应该使用的专项 Skill。
4. 给出输出合同、写入策略和隔离边界。

如果还没有对应专项 Skill，可以按本文件的合同临时执行，但要在输出里标记 `missing_specialist_skill`，方便后续沉淀。

## 核心原则

- 先定作用域，再生成内容。任何任务都要先确定 `version_id`，如果涉及人生树，还要确定 `tree_id`、`branch_id`、`node_id`。
- 用户入口只走已启用的云端模型。本地 stub 只能用于测试和内部脚本，不能作为用户聊天或用户可见生成入口。
- 人生节点是时间边界。当前节点只能使用祖先节点、当前节点、当前分支已发生事件和当前可见知识，不能读取后续节点。
- 聊天记忆只属于当前节点。用户像时空旅行一样和不同时期的人设聊天，同一节点可以记得上次聊过什么，不同节点不能互相继承聊天记忆。
- 只有主分支可训练。非主分支可模拟、可对话、可保存节点聊天记忆，但不能作为正式训练来源。
- 写入前要可审核。模型默认只生成候选、建议、补丁或计划，除非用户明确确认，不直接改正式人设、长期记忆、人生事实或启用 Skill。
- 知识包不直接改写人生。经历和干预可以触发知识包解锁；知识包影响回答证据和知识可用范围，但不反向伪造经历。
- 高风险领域要保守。医学、法律、金融等领域只能提供一般性信息和边界提醒，不能给确定性专业结论。

## 第一步：任务分类

先把输入归入一个 `task_type`。如果一个请求包含多类任务，拆成多个子任务顺序执行。

| task_type | 何时使用 | 应选专项 Skill |
| --- | --- | --- |
| `persona_distillation` | 从资料、台词、评价中生成人设草稿 | `persona-style-distillation` |
| `persona_consolidation` | 多批已确认人设结果全局整合 | `persona-consolidation` |
| `chat_reply` | 用户和当前人设聊天 | `node-dialogue-context` |
| `node_chat_memory_condensation` | 整理某个节点下的长期聊天记忆 | `node-chat-memory-condensation` |
| `dream_memory_point_condensation` | 做梦阶段把信号压成短记忆点 | `dream-memory-point-condensation` |
| `dream_persona_correction_judge` | 判断一轮对话是否需要修人设 | `dream-persona-correction-judge` |
| `dream_skill_candidate_generator` | 从稳定行为模式生成 Skill 候选 | `dream-skill-candidate-generator` |
| `life_stage_simulation` | 生成下一阶段或一路生成到工作 | `life-stage-simulation` |
| `life_event_expansion` | 把阶段小传拆成可展开事件列表 | `life-event-expansion` |
| `intervention_branch_simulation` | 用户在某节点干预后生成新分支 | `intervention-branch-simulation` |
| `knowledge_pack_definition` | 定义知识包边界、来源和切块规则 | `knowledge-pack-definition` |
| `knowledge_mastery_evaluation` | 根据经历判断知识包掌握度 | `knowledge-mastery-evaluation` |
| `scoped_rag_evidence_composition` | 为当前节点回答组装 RAG 证据 | `scoped-rag-evidence-composition` |
| `evaluation_feedback_synthesis` | 把评测失败回流成修正建议 | `evaluation-feedback-synthesis` |

## 第二步：上下文检查

每次生成前输出一份 `generation_plan`。缺上下文时先返回 `missing_context`，不要硬编。

```json
{
  "task_type": "",
  "selected_skill": "",
  "missing_specialist_skill": false,
  "required_context": [],
  "missing_context": [],
  "isolation_scope": {
    "version_id": "",
    "tree_id": "",
    "branch_id": "",
    "node_id": "",
    "conversation_id": ""
  },
  "write_policy": "proposal_only",
  "risk_flags": [],
  "output_contract": "",
  "prompt_brief": ""
}
```

通用上下文：

- `version_id`
- 当前启用模型信息
- 当前安全分类
- 当前用户动作
- 调用来源页面或服务

人设上下文：

- 目标人设名称
- 用户确认的人设事实
- 已审核人设片段
- 语料切块和证据引用
- 不确定性和反模式

人生树上下文：

- `tree_id`、`branch_id`、`node_id`
- 当前节点年龄、阶段、里程碑、小传
- 祖先节点和当前节点事件
- 当前分支 fork 原因
- 当前节点状态快照
- 当前节点聊天记忆

知识上下文：

- 当前节点可见知识包
- 掌握度阶梯：25、50、75、100
- 可见知识切块
- 来源可信度
- 当前节点不能看到的未来知识

评测和做梦上下文：

- 原始信号
- 用户评价
- 当前人设摘要
- 已生成候选
- 证据强度
- 是否需要人工确认

## 第三步：输出边界

所有生成结果都要说明它会写到哪里。默认值是 `proposal_only`。

允许的写入策略：

- `proposal_only`：只生成草稿或建议。
- `pending_review`：可进入待审核区，但不改正式数据。
- `confirmed_write`：只有用户明确确认后才能写入。
- `test_only`：只用于测试或 sandbox。

禁止行为：

- 不要把用户说话方式学成目标人设。
- 不要把其他角色台词学成目标人设。
- 不要把一次性聊天建议沉淀成 Skill。
- 不要在没有人生树上下文时改变旧聊天逻辑。
- 不要在节点聊天中读取其他节点的聊天记忆。
- 不要让过去节点召回未来节点知识。
- 不要因为绑定知识包就伪造学习经历。
- 不要在医学、法律、金融场景给确定性专业结论。

## 第四步：专项任务合同

### 人设生成

输入重点：目标人物、资料事实、目标人物本人台词、其他角色触发语。

输出重点：身份摘要、表达 DNA、心智模型、触发反应、反模式、边界、记忆候选、证据引用。

判断标准：

- 只学习目标人物。
- 事实和推断分开。
- 薄弱证据要降级或标注不确定。
- 生成结果等待用户确认。

### 对话回复

输入重点：人设卡片、当前对话者身份、当前节点、当前节点聊天记忆、可见长期记忆、可见知识证据。

输出重点：符合人设的回复、使用过的记忆和知识、风险边界。

判断标准：

- 没有人生树上下文时保持旧流程。
- 有人生树上下文时才附加节点和知识证据。
- 同一节点可延续聊天记忆，不同节点隔离。

### 人生阶段模拟

输入重点：当前节点、祖先事件、当前分支 fork 原因、干预说明、目标阶段。

输出重点：阶段小传、事件列表、状态变化、知识解锁线索。

判断标准：

- 只能从当前节点向未来推演。
- 生成下一阶段和一键生成到工作使用同一合同。
- 如果覆盖已有未来，需要用户确认。

### 经历完整化

输入重点：阶段小传、阶段年龄、关系状态、能力变化、干预来源。

输出重点：可展开事件列表，每条事件包含标题、摘要、详情、影响、证据或来源。

判断标准：

- 事件要具体，不要只有抽象总结。
- 事件可以触发知识包掌握度变化。
- 用户编辑事件会清空后续未来节点，等待重新模拟。

### 知识包定义

输入重点：领域、边界、风险等级、目标年龄段、来源、知识阶梯。

输出重点：知识包说明、包含范围、排除范围、来源规则、切块规则、掌握度阶梯。

判断标准：

- 边界先于内容。
- 来源可信度要标注。
- 高风险知识包要有回答限制。

### 知识掌握度评估

输入重点：当前节点经历、祖先事件、知识包 manifest、学习强度。

输出重点：`mastery_tier` 和 `mastery_reason`。

判断标准：

- 只能返回 25、50、75、100。
- 掌握度由经历判断，不由用户界面手填。
- 学了但不喜欢，掌握度可以低。

### RAG 证据组装

输入重点：当前节点、可见知识包、掌握度、用户问题、召回结果。

输出重点：可用证据、不可用原因、引用来源、低置信度标记。

判断标准：

- 过滤不可见分支。
- 过滤未来节点。
- 过滤掌握度不足的切块。
- Qdrant 不可用时可退化到关键词召回，但要标记低置信度。

### Skill 候选生成

输入重点：重复出现的行为模式、触发条件、失败样本、正样本。

输出重点：Skill 是什么、为什么新增、触发条件、禁止行为、测试用例。

判断标准：

- 必须可复用、可测试、可独立调用。
- 不能把一次性建议当 Skill。
- 启用前必须跑 sandbox，并由用户确认。

## 第五步：最终输出

如果只是规划生成，返回：

```json
{
  "generation_plan": {},
  "next_action": "ask_for_missing_context | call_specialist_skill | generate_proposal"
}
```

如果已经生成结果，返回：

```json
{
  "generation_plan": {},
  "result": {},
  "proposed_writes": [],
  "evidence_refs": [],
  "warnings": [],
  "needs_user_confirmation": true
}
```

## 质量检查

生成完成前逐项检查：

- `task_type` 是否明确。
- 是否选择了正确专项 Skill。
- 是否说明了缺失上下文。
- 是否给出写入策略。
- 是否遵守人生树、分支、节点隔离。
- 是否避免未来知识泄漏。
- 是否避免用户口吻和其他角色口吻污染目标人设。
- 是否保留人工确认点。
- 是否输出可解析结构。
- 是否记录后续可沉淀的缺失 Skill。

