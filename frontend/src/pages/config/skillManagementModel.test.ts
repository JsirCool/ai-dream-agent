import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  SYSTEM_SKILL_DEFINITIONS,
  buildCandidatePreviewModel,
  buildSystemSkillSaveConfirmation,
  mergeSystemSkillDrafts,
} from './skillManagementModel';
import { SkillCandidate } from '../../types';

test('system skills expose editable markdown previews and merge saved overrides', () => {
  const orchestrator = SYSTEM_SKILL_DEFINITIONS[0];
  assert.equal(orchestrator.key, 'ai_dream_generation_orchestrator');
  assert.match(orchestrator.content, /# AI Dream Generation Orchestrator/);

  const skill = SYSTEM_SKILL_DEFINITIONS.find((item) => item.key === 'life_stage_simulation');
  assert.ok(skill);
  assert.match(skill.content, /# 人生阶段模拟/);

  assert.ok(SYSTEM_SKILL_DEFINITIONS.find((item) => item.key === 'node_chat_memory_condensation'));
  assert.ok(SYSTEM_SKILL_DEFINITIONS.find((item) => item.key === 'knowledge_mastery_evaluation'));
  assert.ok(SYSTEM_SKILL_DEFINITIONS.find((item) => item.key === 'knowledge_pack_definition'));
  assert.ok(SYSTEM_SKILL_DEFINITIONS.find((item) => item.key === 'scoped_rag_evidence_composition'));
  assert.ok(SYSTEM_SKILL_DEFINITIONS.find((item) => item.key === 'life_event_expansion'));
  assert.ok(SYSTEM_SKILL_DEFINITIONS.find((item) => item.key === 'intervention_branch_simulation'));
  assert.equal(
    SYSTEM_SKILL_DEFINITIONS.find((item) => item.key === 'knowledge_pack_unlock')?.status,
    '内置',
  );

  const merged = mergeSystemSkillDrafts(SYSTEM_SKILL_DEFINITIONS, {
    life_stage_simulation: {
      content: '# 已编辑的人生阶段模拟\n\n新的系统提示词。',
      updatedAt: '2026-05-29T10:00:00.000Z',
    },
  });

  const edited = merged.find((item) => item.key === 'life_stage_simulation');
  assert.equal(edited?.content, '# 已编辑的人生阶段模拟\n\n新的系统提示词。');
  assert.equal(edited?.isCustomized, true);
  assert.match(buildSystemSkillSaveConfirmation(edited!), /确认保存/);
});

test('distilled skill preview model makes SKILL.md the primary preview', () => {
  const candidate = {
    candidate_id: 'candidate_1',
    version_id: 'version_1',
    source_run_id: 'run_1',
    source_patch_id: 'patch_1',
    skill_key: 'medication_safety',
    display_name: '用药能否服用的安全边界回应',
    description: '建立用药咨询场景的安全回答框架。',
    skill_purpose: '先收集关键信息，再建议专业咨询。',
    skill_test_plan: '多组用药咨询 eval cases。',
    skill_type: 'conversation_style',
    trigger_rule: '用户询问药物是否可以服用。',
    forbidden_behaviors: ['不得直接确诊', '不得直接下服药结论'],
    skill_md_content: '# Skill 是什么\n\n当用户询问药物能否服用时，先收集信息。',
    eval_cases: [],
    source_refs: [],
    status: 'candidate',
    review_note: '',
    created_at: '2026-05-29T10:00:00.000Z',
    updated_at: '2026-05-29T10:00:00.000Z',
    latest_sandbox: null,
  } satisfies SkillCandidate;

  const preview = buildCandidatePreviewModel(candidate, []);
  assert.equal(preview.primaryTitle, 'SKILL.md');
  assert.match(preview.primaryContent, /# Skill 是什么/);
  assert.equal(preview.defaultExpanded, false);
  assert.match(preview.collapsedHint, /展开查看完整内容/);
  assert.equal(preview.summaryItems[0].label, '触发条件');
});
