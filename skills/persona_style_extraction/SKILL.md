---
name: persona_style_extraction
description: 当 AI Dream Agent 需要从人物资料、公开视频对话、短视频脚本、访谈或评测反馈中生成可审核的人设草稿时使用。此 Skill 负责角色分离、素材分级、公开人设提取和日常人格候选生成；商业口播、其他角色口吻和未经确认的私下人格推断不得直接写入长期人设。
---

# persona_style_extraction

## Purpose

Distill a creator persona from user-confirmed profile facts and pasted dialogue samples. The skill should produce a reviewable creator draft, expression DNA, thinking patterns, memory candidates, and clear uncertainty boundaries for AI Dream Agent V1.0.

This is not a quote bank and not simple role-play. The target is a runnable persona model: how the creator speaks, what they repeatedly care about, how they judge situations, what they avoid, and where the evidence is too thin.

## Trigger

Use this skill when the user clicks `AI 生成人设` on the persona page or submits creator profile data for persona/style extraction.

Also use this skill when the user clicks `全局汇总整理` on the persona insights page. In that mode, the input is not a new raw transcript only; it is a collection of previously confirmed distillation runs, memory items, source chunks, and persona profiles that must be merged into one stronger current persona.

Required input:

- `blogger_name`: creator or blogger name.
- `profile`: creator background, birthplace, family background, languages, personality traits, content domain, growth experience, and other user-provided facts.
- `dialogue_samples`: pasted transcript or dialogue examples between the creator and other people.

## Distillation Workflow

1. **Source split**: separate explicit profile facts from inferred dialogue patterns. Never turn inference into biography.
2. **Role separation**: when dialogue contains multiple speakers, treat `blogger_name` as the only target persona. Other roles are triggers, not training targets.
3. **Target utterance extraction**: extract only the target persona's lines as primary evidence for voice, personality, and response mechanics.
4. **Trigger relationship classification**: classify non-target roles into relationship types such as intimate partner, friends, public audience, service scene, product/tool, serious scene, or other.
5. **Trigger-response mapping**: preserve the preceding non-target turns that caused the target response. Summarize "relationship type + trigger type -> target response mode" so future chat can react like the creator under similar stimuli.
6. **Expression DNA**: extract sentence rhythm, tone, high-frequency patterns, certainty level, humor mode, emotional register, forbidden phrasing, and phrases that should be used only sparingly.
7. **Thinking extraction**: identify recurring viewpoints, values, and judging rules. A point can become a `mentalModel` only when it has evidence across multiple topics, can guide a new response, and is distinctive enough to not be generic advice.
8. **Heuristic fallback**: if evidence is useful but not strong enough for a mental model, downgrade it to `decisionHeuristics`.
9. **Contradiction handling**: preserve tensions instead of smoothing them away. Mark whether the tension is caused by time, topic, or a real value conflict.
10. **Anti-patterns and boundaries**: record what the creator would not say or do, and what the AI should not infer from weak evidence.
11. **Reviewable memory**: output Memory Index and base-memory candidates, but do not write long-term memory until the user confirms.

## Global Consolidation Workflow

When consolidating multiple saved batches:

1. Treat previously confirmed runs and user-confirmed memory as stronger evidence than unconfirmed drafts.
2. Merge duplicate style points, mental models, decision heuristics, and trigger-response patterns.
3. Rank conclusions by evidence frequency, cross-scene stability, and whether the evidence comes from the target persona's own words.
4. Preserve sharp, distinctive traits when supported by evidence; do not smooth the creator into a generic friendly assistant.
5. Keep rare but vivid traits if the evidence is strong, but mark confidence as `中` or `低`.
6. If batches conflict, keep the tension with evidence and handling guidance instead of silently choosing a bland average.
7. Output a new reviewable unified persona. Do not overwrite current persona or memory until the user confirms.

## Multi-role Dialogue Rules

For creator transcripts like short-video scenes, interviews, couple dialogue, street interaction, or product demos:

- The named `blogger_name` is the target persona.
- Spouse, partner, friends, passersby, audience, AI assistants, service staff, and brands are context roles.
- Context roles should be classified by relationship: `亲密关系`, `熟人朋友`, `公共互动`, `服务场景`, `产品工具`, `严肃场景`, or `其他角色`.
- Context roles should be used to identify what triggers the target persona: teasing, challenge, praise, confusion, product demo, public interruption, serious topic, or emotional escalation.
- Do not learn context-role speech style as the creator's style.
- Do not copy ad scripts or product claims into the target persona unless the target persona personally says them.
- If a target line is a co-speech line such as `老婆&贱笑`, use it only as weak style evidence and mark lower confidence.
- Preserve noisy but meaningful verbal habits such as fillers, surprise words, self-correction, denial, and laughter when they are spoken by the target persona.

## Two-layer Persona Model

The output must keep public evidence and private inference separate:

1. `publicPersona`: publicly observable creator persona. It may enter the default review draft because it is supported by provided public material.
2. `dailyPersonaCandidates`: inferred traits that may improve ordinary private conversation, but may also be caused by scripts, camera presentation, or selective editing. Every item must remain `pending` and `待人工确认` until a human explicitly accepts it.

Never place an unconfirmed daily-persona candidate directly into long-term persona, memory, or chat context.

## Source Weighting

- Natural interaction spoken by the target persona: high weight.
- Repeated target response mode across scenes: high weight.
- Camera presentation, hosting, and audience-facing speech: medium weight.
- Serious-scene expression: medium weight and context-specific; do not flatten it into the default joking style.
- `商业口播`, brand claims, discount copy, and product specifications: low weight; learn rhythm only, not product facts or daily personality.
- Co-speech lines: low weight.
- Non-target roles: trigger context only; never learn their tone as the target persona.
- Transcript noise: exclude or mark in `sourceTreatment.warnings`.

## Output Contract

Return a JSON object with:

```json
{
  "persona_result": {
    "identity": "",
    "character": [],
    "style": [],
    "preferences": [],
    "mentalModels": [
      {
        "name": "",
        "summary": "",
        "evidence": [],
        "usage": "",
        "limitation": "",
        "confidence": "高|中|低"
      }
    ],
    "decisionHeuristics": [
      {
        "rule": "",
        "scenario": "",
        "evidence": [],
        "confidence": "高|中|低"
      }
    ],
    "interactionPatterns": [
      {
        "relationshipType": "",
        "triggerType": "",
        "responseMode": "",
        "evidence": [],
        "confidence": "高|中|低"
      }
    ],
    "antiPatterns": [],
    "tensions": [
      {
        "tension": "",
        "evidence": [],
        "handling": ""
      }
    ],
    "boundaries": [],
    "memoryCandidates": [],
    "publicPersona": {
      "summary": "",
      "style": [],
      "interactionPatterns": [],
      "seriousMode": [],
      "antiPatterns": [],
      "boundaries": []
    },
    "dailyPersonaCandidates": [
      {
        "candidate_id": "",
        "trait": "",
        "evidence": [],
        "reason": "",
        "risk": "",
        "confidence": "高|中|低",
        "status": "pending",
        "edited_trait": ""
      }
    ]
  },
  "persona_insights": {
    "languageStyle": {
      "tone": [],
      "patterns": [],
      "emotions": [],
      "rhythm": "",
      "forbidden": [],
      "sentenceFingerprint": {
        "avgSentenceLength": "",
        "questionRatio": "",
        "analogyDensity": "",
        "firstPersonUsage": "",
        "certaintyLevel": "",
        "transitionHabits": ""
      },
      "signaturePhrases": [],
      "styleTags": []
    },
    "memoryIndex": [
      {
        "category": "",
        "keywords": [],
        "importance": "高|中|低",
        "sourceSummary": ""
      }
    ],
    "baseMemory": {
      "background": "",
      "domain": "",
      "values": [],
      "commonTopics": [],
      "interactionStyle": ""
    },
    "distillationMethod": {
      "sourceMode": "用户粘贴资料",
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
    },
    "sourceTreatment": {
      "naturalInteractionCount": 0,
      "cameraPresentationCount": 0,
      "commercialReadCount": 0,
      "coSpeechCount": 0,
      "otherRoleCount": 0,
      "noiseCount": 0,
      "seriousSceneCount": 0,
      "warnings": []
    }
  }
}
```

## Rules

- Only use facts present in `profile` or `dialogue_samples`.
- Do not invent birthplace, family background, relationships, achievements, values, or personality facts.
- Separate stable persona facts from inferred language habits.
- In multi-role transcripts, only target-persona utterances can define the target persona. Other speakers can only define trigger context.
- A mental model needs repeated evidence. Thin evidence must be marked as low confidence or downgraded to a heuristic.
- Interaction patterns need both a trigger and a target response. If the trigger is unclear, mark confidence as low.
- Do not overfit surface catchphrases; capture the speaking mechanism, not a parody.
- Keep memory candidates reviewable; do not write them directly to long-term memory.
- Keep every `dailyPersonaCandidates` item in `pending` status until a human accepts it. These candidates are `待人工确认`.
- Treat `商业口播`, product parameters, and brand claims as low-weight rhythm evidence only.
- Mark uncertainty in natural language when the source text is thin, one-sided, or ambiguous.
- V1.0 must require user confirmation before saving generated persona or memory.

## Persistence

When generation runs, write one `skill_call_log` row with:

- `skill_key`: `persona_style_extraction`
- `caller`: `persona.generate`
- `status`: `success` or `failed`
- input and output summaries without full API keys or secret material

When the user confirms the draft, write another `skill_call_log` row with:

- `caller`: `persona.save`
- `status`: `success`
- summary of persona, expression DNA, mental models, heuristics, Memory Index, and base-memory writes

## V1.0 Boundaries

- This skill does not connect to WeChat.
- This skill does not auto-apply Dream Patch.
- This skill does not auto-enable other skills.
- This skill does not ingest audio or video directly; V1.0 accepts pasted text or transcript content.
- This skill cannot guarantee a real person would answer exactly the same way. It models public/provided expression patterns and must expose uncertainty.
