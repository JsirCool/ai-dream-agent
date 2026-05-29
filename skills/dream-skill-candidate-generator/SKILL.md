---
name: dream-skill-candidate-generator
description: 当 AI Dream Agent 做梦阶段发现稳定、可复用、可测试的对话行为模式，并需要生成 Skill 候选时使用。此 Skill 负责先判断是否真的需要新增 Skill，再输出用途、触发条件、应用场景和 eval 测试用例，避免把一次性建议包装成 Skill。
---

# Dream Skill Candidate Generator

这个 Skill 判断“本轮是否值得沉淀成一个新 Skill”。它只生成候选，不直接启用。

## 输入

必须提供：

- 本轮信号摘要
- 已整理短记忆点
- 人设修正判断结果
- 当前人设摘要
- 策展备注或触发说明

可选提供：

- 近期失败评测
- 已有 Skill 列表
- sandbox 测试要求

## 判断规则

- 先判断是否需要新增 Skill。
- 如果只是一次性事件，返回 `needs_new_skill: false`。
- 如果已有 Skill 可以覆盖，不要重复生成。
- Skill 候选必须是可复用的行为能力，而不是普通建议。
- 每个候选都要说明是什么、为什么新增、应用场景是什么、怎么测。
- eval 用例要能落到 Sandbox 测试。
- 不要写成长段复盘。

## 输出合同

返回 JSON：

```json
{
  "needs_new_skill": false,
  "skill_judge_reason": "",
  "skill_purpose": "",
  "skill_test_plan": "",
  "skill_candidates": [
    {
      "change_type": "add_skill_candidate",
      "skill_key": "",
      "name": "",
      "content": "",
      "reason": "",
      "confidence": 0.0,
      "why_this_skill": "",
      "usage": "",
      "application_scenarios": [],
      "skill_purpose": "",
      "skill_test_plan": "",
      "trigger_rule": "",
      "test_plan": "",
      "source_relationships": [],
      "eval_cases": [
        {
          "case_id": "",
          "title": "",
          "speaker_identity": "",
          "relationship": "",
          "input": ""
        }
      ],
      "write_target": "skill_candidate:sandbox",
      "review_status": "pending"
    }
  ],
  "organization": {
    "required": true,
    "mode": "ai",
    "skill_key": "dream_skill_candidate_generator"
  }
}
```

## 质量标准

- `needs_new_skill` 为 false 时，候选数组必须为空。
- `eval_cases` 至少覆盖一个真实触发场景。
- 候选内容要能被后续转换为 `prompt_instruction`。
