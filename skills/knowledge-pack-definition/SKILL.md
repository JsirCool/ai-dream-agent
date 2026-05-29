---
name: knowledge-pack-definition
description: 当 AI Dream Agent 需要创建、审查或发布知识包时使用。此 Skill 负责定义知识包的边界、来源、风险等级、适用阶段、排除范围、切块规则和掌握阶梯，确保专业域知识、阶段知识和干预知识不会越界或污染人生经历。
---

# Knowledge Pack Definition

这个 Skill 用来定义“某个人设在某个阶段可能掌握的知识范围”。知识包不是人生经历本身，也不会反向改写人生；它只规定可被解锁、检索和引用的知识边界。

## 输入

必须提供：

- `version_id`
- 知识包名称
- `domain_key`
- 知识包类型：基础包、阶段包、专业域包或干预包
- 目标使用场景
- 风险等级
- 包含范围
- 排除范围
- 来源说明

可选提供：

- 目标年龄段
- 推荐前置经历
- 适用职业或身份路径
- 原始文本、条目或资料链接
- 需要规避的回答方式

## 知识包类型

- 基础包：常识、基础教育、通用生活经验。
- 阶段包：某个年龄或学习阶段自然获得的知识。
- 专业域包：医生、律师、音乐家、程序员等路径需要的领域知识。
- 干预包：用户干预后才可能解锁的兴趣、技能或特殊经历知识。

## 定义规则

- 先定义边界，再整理内容。
- 必须写清“包含什么”和“不包含什么”。
- 高风险领域必须标明回答限制，尤其是医学、法律、金融。
- 不要把知识包写成人生事件。
- 不要因为知识包存在就假设人设学过它。
- 来源可信度要标注，不能把低可信来源包装成权威事实。
- 知识包应该可拆成切块，每个切块都要有主题、适用阶段、来源和掌握度要求。

## 输出合同

返回 JSON：

```json
{
  "manifest": {
    "pack_key": "",
    "display_name": "",
    "domain_key": "",
    "pack_type": "",
    "risk_level": "low",
    "intended_use": "",
    "include_scope": [],
    "exclude_scope": [],
    "source_policy": {
      "allowed_sources": [],
      "disallowed_sources": [],
      "trust_level": "medium"
    },
    "stage_policy": {
      "min_age": 0,
      "recommended_stages": [],
      "prerequisite_events": []
    },
    "mastery_tiers": [
      {
        "tier": 25,
        "meaning": "",
        "allowed_chunk_types": []
      }
    ],
    "safety_policy": {
      "must_not_answer_as_professional": false,
      "required_disclaimer": "",
      "escalation_advice": ""
    }
  },
  "chunking_rules": {
    "chunk_size": "",
    "required_metadata": [],
    "topic_tags": []
  },
  "publish_checks": [],
  "warnings": []
}
```

## 发布前检查

知识包发布前必须满足：

- 有明确包含范围。
- 有明确排除范围。
- 有来源策略。
- 有风险等级。
- 有掌握阶梯。
- 高风险领域有安全策略。
- 切块规则能支持后续 RAG 检索。

## 质量标准

- 边界要窄而清楚，不能写成“所有医学知识”这种无限包。
- 阶段包不能提前泄漏未来阶段才可能掌握的知识。
- 专业域包要能支持不同掌握度，不要一上来默认专家级。
- 用户可看见的是知识包名称和说明；内部掌握阶梯和切块过滤不需要暴露成百分比。

