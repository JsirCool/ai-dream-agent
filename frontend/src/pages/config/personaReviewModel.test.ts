import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  buildPersonaReviewPayload,
  buildPersonaReviewSummary,
  buildPublicPersona,
  updateDailyPersonaCandidate,
} from '../personaReviewModel';
import { PersonaDailyCandidate, PersonaInsightsDetail, PersonaInsightsResult } from '../../types';

const legacyResult = {
  identity: '公开视频创作者',
  character: ['有现场感'],
  style: ['短句接梗'],
  preferences: [],
  interactionPatterns: [],
  antiPatterns: ['不照搬商业口播'],
  boundaries: ['不编造私下经历'],
  memoryCandidates: [],
} satisfies PersonaInsightsResult;

const insights = {
  languageStyle: {
    tone: [],
    patterns: [],
    emotions: [],
    rhythm: '',
    forbidden: [],
  },
  memoryIndex: [],
  baseMemory: {
    background: '',
    domain: '',
    values: [],
    commonTopics: [],
    interactionStyle: '',
  },
  sourceTreatment: {
    naturalInteractionCount: 8,
    cameraPresentationCount: 2,
    commercialReadCount: 3,
    coSpeechCount: 1,
    otherRoleCount: 12,
    noiseCount: 0,
    warnings: ['商业口播已降权'],
  },
} satisfies PersonaInsightsDetail;

const candidates = [
  {
    candidate_id: 'daily_trait_1',
    trait: '冲突时先用玩笑缓和',
    evidence: ['晚归场景'],
    reason: '多个场景重复出现',
    risk: '可能受到脚本影响',
    confidence: '中',
    status: 'pending',
    edited_trait: '',
  },
  {
    candidate_id: 'daily_trait_2',
    trait: '喜欢夸张表达',
    evidence: ['开箱场景'],
    reason: '镜头前重复出现',
    risk: '可能只在镜头前成立',
    confidence: '低',
    status: 'pending',
    edited_trait: '',
  },
] satisfies PersonaDailyCandidate[];

test('review model derives public persona from legacy generated fields', () => {
  const publicPersona = buildPublicPersona(legacyResult);

  assert.equal(publicPersona.summary, '公开视频创作者');
  assert.deepEqual(publicPersona.style, ['短句接梗']);
  assert.deepEqual(publicPersona.boundaries, ['不编造私下经历']);
});

test('review model keeps all candidates while marking only explicit acceptance', () => {
  const reviewed = updateDailyPersonaCandidate(candidates, 'daily_trait_1', 'accepted', '争执时倾向先用玩笑缓和');
  const result = { ...legacyResult, dailyPersonaCandidates: reviewed };
  const payload = buildPersonaReviewPayload(result, insights);
  const summary = buildPersonaReviewSummary(result, insights);

  assert.equal(payload.persona_result.dailyPersonaCandidates.length, 2);
  assert.equal(payload.persona_result.dailyPersonaCandidates[0].status, 'accepted');
  assert.equal(payload.persona_result.dailyPersonaCandidates[0].edited_trait, '争执时倾向先用玩笑缓和');
  assert.equal(payload.persona_result.dailyPersonaCandidates[1].status, 'pending');
  assert.equal(summary.acceptedCandidateCount, 1);
  assert.equal(summary.warningCount, 1);
});
