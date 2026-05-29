---
name: intervention-branch-simulation
description: 当用户在某个人生树节点施加干预，并需要生成新分支或继续模拟未来时使用。此 Skill 负责先生成干预节点，再基于干预影响模拟后续阶段，确保分支继承 fork 点之前的历史、隔离 fork 点之后的未来，并且不污染主分支训练人设。
---

# Intervention Branch Simulation

这个 Skill 处理用户在某个时期的人设身上施加干预，例如“小学开始系统学习音乐”“中学停止学乐器”“高中转向医学预科”。它先生成干预节点，再由用户选择生成下一阶段或一键生成到工作。

## 输入

必须提供：

- `version_id`
- `tree_id`
- `source_branch_id`
- `fork_node_id`
- 干预说明
- fork 节点阶段、年龄、小传和事件
- fork 节点之前的祖先事件

可选提供：

- 干预类型
- 用户期望方向
- 当前节点状态快照
- 当前节点知识状态
- 是否一键生成到工作

## 分支规则

- 新分支必须从 `fork_node_id` fork。
- 新分支继承 fork 点及之前的全部历史。
- fork 点之后的未来只属于新分支，不影响源分支。
- 干预节点仍属于当前时期，不要直接跳到后续阶段。
- 生成干预节点后，后续阶段需要用户点击生成下一阶段或一键生成到工作。
- 非主分支只能用于模拟、对话和比较，不能作为正式训练来源。
- 如果用户觉得模拟分支很好，应该通过 fork 或标记保留路线，而不是让它污染主分支。

## 干预节点输出合同

返回 JSON：

```json
{
  "branch": {
    "branch_name": "",
    "fork_reason": "",
    "branch_role": "simulation",
    "is_trainable": false
  },
  "intervention_node": {
    "node_type": "intervention",
    "age_years": 0,
    "stage_key": "",
    "milestone_name": "",
    "stage_biography": "",
    "events": [
      {
        "title": "",
        "summary": "",
        "detail": "",
        "event_type": "intervention",
        "impact": {
          "traits": [],
          "relationships": [],
          "skills": [],
          "knowledge": [],
          "future_choices": []
        },
        "knowledge_unlock_signals": []
      }
    ],
    "state_delta": {
      "traits": {},
      "goals": [],
      "relationships": {},
      "skills": {},
      "identity_threads": []
    }
  },
  "next_actions": ["generate_next_stage", "generate_to_work"],
  "warnings": []
}
```

## 后续模拟

干预节点生成后，后续阶段交给 `life-stage-simulation`。本 Skill 只负责建立分支、生成干预节点和描述干预影响。

如果用户选择一键生成到工作：

- 按阶段逐步调用人生阶段模拟。
- 每一步都继承前一节点状态。
- 不允许跳过中间阶段直接生成工作节点。
- 生成结果只属于新分支。

## 质量标准

- 干预节点要清楚说明“干预发生了什么”。
- 干预影响要合理，不能保证一定成功。
- 如果干预是学习技能，要描述投入程度、兴趣程度和阻力。
- 干预可能带来正面、负面或混合影响。
- 不要把知识包直接写成经历；经历触发知识包解锁，知识包不反向伪造经历。

