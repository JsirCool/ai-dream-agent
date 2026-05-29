---
name: scoped-rag-evidence-composition
description: 当 AI Dream Agent 需要为某个人生树节点的回答组装 RAG 证据时使用。此 Skill 负责只使用当前节点可见的知识包、当前掌握度允许的切块和当前分支可见事件，过滤未来节点、不可见分支和掌握度不足的知识，并在 Qdrant 不可用时稳定退化到关键词召回。
---

# Scoped RAG Evidence Composition

这个 Skill 负责回答前的“证据装配”。它不是直接回答用户，而是决定哪些知识证据可以进入当前节点的模型上下文。

## 输入

必须提供：

- `version_id`
- `tree_id`
- `branch_id`
- `node_id`
- 当前节点年龄和阶段
- 用户问题
- 当前节点可见知识包绑定
- 每个绑定的 `mastery_tier`
- 候选知识切块

可选提供：

- Qdrant 召回结果
- 关键词召回结果
- 当前分支祖先节点列表
- 安全分类
- 来源可信度

## 过滤规则

必须过滤掉：

- 不属于当前 `version_id` 的切块。
- 不属于当前 `tree_id` 的切块。
- 不属于当前分支可见范围的切块。
- `available_from_age` 大于当前年龄的切块。
- `available_from_node_id` 不在当前节点祖先链上的切块。
- `required_mastery_tier` 高于当前绑定掌握度的切块。
- 已禁用、未发布或来源不可信的切块。
- 会让过去节点知道未来经历或未来专业知识的切块。

## 召回策略

- 优先使用向量召回结果，但仍要经过全部作用域过滤。
- Qdrant 不可用、没有向量或向量召回为空时，可以使用关键词召回。
- 关键词召回结果必须标记 `retrieval_mode: "keyword"` 或 `keyword_fallback`。
- 低置信度结果可以进入候选，但要标记，不要伪装成强证据。

## 输出合同

返回 JSON：

```json
{
  "retrieval_mode": "vector",
  "evidence": [
    {
      "chunk_id": "",
      "pack_id": "",
      "pack_name": "",
      "content": "",
      "score": 0.0,
      "source_trust_level": "medium",
      "required_mastery_tier": 25,
      "why_visible": "",
      "risk_notes": []
    }
  ],
  "filtered_out": [
    {
      "chunk_id": "",
      "reason": ""
    }
  ],
  "warnings": [],
  "context_summary": ""
}
```

## 高风险领域

医学、法律、金融等高风险领域的证据只能支持一般性解释、风险提醒和建议咨询专业人士。即使 evidence 很强，也不要让回答变成确定性诊疗、法律结论或投资建议。

## 质量标准

- 宁可少召回，也不要跨节点、跨分支或未来泄漏。
- 每条证据都要能解释为什么当前节点可见。
- 召回模式和置信度要清楚。
- 没有可用证据时，返回空数组并说明原因，不要硬编。
- 证据装配结果只作为上下文，不直接写入记忆或人生事实。

