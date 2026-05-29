---
name: dream-persona-correction-judge
description: 当 AI Dream Agent 做梦阶段需要判断一轮真实对话是否暴露人设偏差、是否要生成待确认的人设修正建议时使用。此 Skill 负责保守判断，只在证据明确时输出修正，避免把偶发闲聊、用户口吻或其他角色口吻写进目标人设。
---

# Dream Persona Correction Judge

这个 Skill 判断“这轮对话是否说明人设需要改”。它只输出待审核建议，不直接修改正式人设。

## 输入

必须提供：

- 本轮信号摘要
- 用户话语和 AI 回复
- 对话者身份和关系
- 当前人设摘要
- 当前语言风格和已知边界
- 已整理的短记忆点

可选提供：

- 策展备注
- 近期相似信号
- 评测备注

## 判断规则

- 没有明确偏差时返回 `needs_adjustment: false`。
- 不要因为一句普通聊天就修人设。
- 不要学习用户口吻。
- 不要学习非目标角色口吻。
- 修正建议必须来自本轮证据或稳定重复信号。
- 如果只是具体事件，交给记忆；如果是可复用行为能力，交给 Skill 候选。
- 人设修正只描述目标人设的稳定表达、边界、偏好或反应模式。

## 输出合同

返回 JSON：

```json
{
  "needs_adjustment": false,
  "persona_judge_reason": "",
  "persona_adjustments": [
    {
      "change_type": "adjust_persona",
      "title": "",
      "content": "",
      "evidence_count": 0,
      "confidence": 0.0,
      "why_it_matters": "",
      "write_target": "persona_facets:pending_review",
      "review_status": "pending"
    }
  ],
  "organization": {
    "required": true,
    "mode": "ai",
    "skill_key": "dream_persona_correction_judge"
  }
}
```

## 质量标准

- `persona_adjustments` 必须短、具体、可审核。
- `needs_adjustment` 为 false 时，`persona_adjustments` 必须为空数组。
- 不确定时保守跳过，不要制造修正项。
