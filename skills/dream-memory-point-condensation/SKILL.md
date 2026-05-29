---
name: dream-memory-point-condensation
description: 当 AI Dream Agent 做梦阶段需要把同步对话、观察日志或评测信号压缩成短记忆点时使用。此 Skill 负责只保留可追溯、可复用、可审核的具体事件记忆，避免复述原文、泛化成规则或污染正式人设。
---

# Dream Memory Point Condensation

这个 Skill 把做梦阶段的信号整理成“短记忆点”。它不负责改人设，也不负责生成新 Skill，只处理以后值得调用的具体事件记忆。

## 输入

必须提供：

- `run_id`
- `run_date`
- `direction`
- 本轮候选信号
- 原始用户话语和 AI 回复摘要
- 来源关系或场景
- 已有本地候选记忆

可选提供：

- 策展备注
- 当前人设摘要
- 已有记忆索引

## 处理规则

- 只根据输入证据生成记忆点，不新增事实。
- 每条记忆点都要像事件记录，而不是泛化规则。
- 保留“什么时候、谁或什么关系、发生了什么、说过什么、以后有什么用”。
- 多条重复信号要合并。
- 转写噪声、乱码、口水话可以清理，但不能改写含义。
- 不要把用户口吻写成人设口吻。
- 不要把短记忆点直接变成正式长期记忆，输出仍然是待审核候选。

## 输出合同

返回 JSON：

```json
{
  "memory_points": [
    {
      "title": "",
      "content": "",
      "memory_point": "",
      "event_date": "",
      "who": "",
      "what_happened": "",
      "said_or_agreed": "",
      "usage": "",
      "source_signal_ids": [],
      "confidence": 0.0,
      "category": "",
      "topic": "",
      "reason": "",
      "write_target": "memory_item:dream_consolidated",
      "review_status": "pending"
    }
  ],
  "brief_memory_points": [],
  "organization": {
    "required": true,
    "mode": "ai",
    "skill_key": "dream_memory_organization"
  }
}
```

## 质量标准

- `content` 最好一到两句。
- `source_signal_ids` 必须能追溯到输入。
- 证据薄弱时降低 `confidence`，不要强行写成确定事实。
- 如果没有值得沉淀的信息，返回空数组并说明原因。
