# Dream Patch JSON Spec

## 目的
把“做梦”阶段拆成四类可解释产物，并说明它们是在你点击“开始记忆处理”后由后台先整理出来的：

- `memory_changes`: 可写入长期记忆的候选
- `persona_adjustments`: 明确的人设修正点
- `knowledge_gaps`: 需要补料的知识缺口
- `skill_candidates`: 可复用、可测试的 Skill 候选

## 核心定义

### memory_candidate
只收稳定、可复盘、可追溯的内容。  
应用前只是候选，应用后才会写入 `memory_item`。

### persona_adjustment
只有在存在明确建议时才生成。  
没有明确建议时可以为空数组。

### knowledge_gap
当前证据不足以稳定回答，但补上后会明显提升后续对话质量的问题。  
它不是“我不知道”，而是“值得补，而且补了有用”。

### skill_candidate
可重复、可测试、可独立调用的行为能力。  
必须能说清楚“为什么要有这个 Skill”。

## 时序

1. 第一步点“开始记忆处理”。
2. 后台先执行 `dream_memory_organization` 整理，把新记忆候选变得更可读。
3. 第二步展示整理后的候选、Skill 候选、人设修正点和知识缺口。
4. 只有点击应用后，候选记忆才写入正式记忆库。

## 整理 Skill

`dream_memory_organization` 的职责是把做梦阶段抽出的同步对话信号，整理成可读、可追溯、可审核的长期记忆候选。

核心规则：

- 只基于本轮输入证据，不新增事实。
- 修正明显错别字、口水话和转写噪声，但保留真实语气线索。
- 把原始聊天片段压成长期记忆表达，不直接堆用户原话和 AI 原话。
- 重复信号要合并，冲突信号要降低置信度或写进 `reason`。
- `memory_changes` 必须说明为什么值得进入长期记忆库。
- `persona_adjustments` 没有明确建议就返回空数组。
- `knowledge_gaps` 只记录补上后会提升后续对话质量的问题。
- `skill_candidates` 必须说明为什么这是可复用、可测试的 Skill。

## 输出 JSON

```json
{
  "memory_changes": [
    {
      "change_type": "add_memory",
      "category": "dream_daily_summary",
      "topic": "2026-05-25 每日做梦整理",
      "content": "...",
      "reason": "...",
      "confidence": 0.72,
      "source_signal_ids": []
    }
  ],
  "persona_adjustments": [
    {
      "change_type": "adjust_persona",
      "title": "吸收人工建议",
      "content": "...",
      "evidence_count": 3,
      "confidence": 0.74,
      "why_it_matters": "..."
    }
  ],
  "knowledge_gaps": [
    {
      "title": "...",
      "content": "...",
      "source_id": "...",
      "why_it_matters": "...",
      "next_action": "..."
    }
  ],
  "skill_candidates": [
    {
      "change_type": "add_skill_candidate",
      "skill_key": "persona_context_reply",
      "name": "关系场景口吻适配",
      "content": "...",
      "reason": "...",
      "confidence": 0.68,
      "why_this_skill": "...",
      "source_relationships": []
    }
  ],
  "organization": {
    "required": true,
    "trigger": "start_memory_processing",
    "mode": "local",
    "enabled": true,
    "skill_key": "dream_memory_organization",
    "skill_name": "新记忆候选整理",
    "reason": "未配置可用模型时，已使用本地整理。"
  },
  "notes": {
    "memory_definition": "只保留可追溯的稳定记忆。",
    "persona_adjustment_rule": "没有明确建议就不生成。",
    "knowledge_gap_definition": "当前证据不足，但补上会提升后续对话质量。",
    "skill_candidate_rule": "只保留重复出现且可测试的行为能力。"
  }
}
```

## 落库路径

- `memory_changes` -> 通过 `Dream Patch` 应用后写入 `memory_item`
- `skill_candidates` -> 写入 `skill_candidate`，再走 Sandbox / 启用流程
- `persona_adjustments` -> 进入 Patch 预览，人工确认后回流人设
- `knowledge_gaps` -> 只做补料提示，不直接写入正式库
- `organization` -> 记录本次是否已经执行过整理；有模型时走 AI，没有模型时走本地整理，不单独落正式业务表
