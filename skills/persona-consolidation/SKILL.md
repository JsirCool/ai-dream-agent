---
name: persona-consolidation
description: 当 AI Dream Agent 需要把多批已确认人设、人设片段、评测反馈或记忆证据合并成一个更稳定的当前人设时使用。此 Skill 负责保留高证据、高辨识度的表达 DNA，处理冲突和不确定性，避免平均化、洗平锋利特征或把非目标角色口吻混入目标人设。
---

# Persona Consolidation

这个 Skill 用于全局整理人设。它不是重新发明一个新人物，而是把已确认材料合并成更稳定、更能用于聊天模拟的版本。

## 输入

必须提供：

- 目标人物名称
- 多批已确认人设结果
- 每批来源摘要和证据强度
- 已有语言风格、心智模型、触发反应模式
- 当前统计信息

可选提供：

- 人类评测反馈
- 已确认记忆
- 不确定性备注

## 整理规则

- 不要平均化所有批次。
- 先保留目标人物本人台词和已确认结果。
- 其他角色只作为触发器和场景上下文。
- 合并同义结论，删除重复和空泛标签。
- 保留锋利、独特、有证据的表达特征。
- 冲突内容不要硬选温和版本，要写出张力和处理方式。
- 不确定的内容写进 `uncertaintyNotes` 或 `sourceWarnings`。
- 产物要能直接服务后续聊天模拟，而不是普通人物简介。

## 输出合同

返回 JSON：

```json
{
  "persona_result": {
    "identity": "",
    "character": [],
    "style": [],
    "preferences": [],
    "mentalModels": [],
    "decisionHeuristics": [],
    "interactionPatterns": [],
    "antiPatterns": [],
    "tensions": [],
    "boundaries": [],
    "memoryCandidates": []
  },
  "persona_insights": {
    "languageStyle": {},
    "memoryIndex": [],
    "baseMemory": {},
    "distillationMethod": {
      "sourceMode": "多批已确认结果全局再蒸馏",
      "evidenceQuality": "",
      "phases": [],
      "tripleVerification": "",
      "roleSeparation": ""
    },
    "qualityChecklist": {
      "mentalModelsCount": "",
      "evidenceCoverage": "",
      "uncertaintyNotes": [],
      "sourceWarnings": []
    }
  }
}
```

## 质量标准

- 每个结论都应能追溯到输入材料。
- 数组短而具体，避免泛泛人格标签。
- 不能把用户、家人、粉丝、路人或品牌方口吻当成目标人物口吻。
