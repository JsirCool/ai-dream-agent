import {
  PersonaDailyCandidate,
  PersonaInsightsDetail,
  PersonaInsightsResult,
  PersonaPublicPersona,
} from '../types';

export interface PersonaReviewSummary {
  publicSectionCount: number;
  candidateCount: number;
  acceptedCandidateCount: number;
  warningCount: number;
}

const normalizedCandidate = (candidate: PersonaDailyCandidate): PersonaDailyCandidate => ({
  ...candidate,
  evidence: candidate.evidence || [],
  reason: candidate.reason || '',
  risk: candidate.risk || '',
  confidence: candidate.confidence || '中',
  status: candidate.status || 'pending',
  edited_trait: candidate.edited_trait || '',
});

export const buildPublicPersona = (result: PersonaInsightsResult): PersonaPublicPersona => (
  result.publicPersona || {
    summary: result.identity || '',
    style: result.style || [],
    interactionPatterns: result.interactionPatterns || [],
    seriousMode: [],
    antiPatterns: result.antiPatterns || [],
    boundaries: result.boundaries || [],
  }
);

export const updateDailyPersonaCandidate = (
  candidates: PersonaDailyCandidate[],
  candidateId: string,
  status: PersonaDailyCandidate['status'],
  editedTrait = '',
): PersonaDailyCandidate[] => (
  candidates.map((candidate) => (
    candidate.candidate_id === candidateId
      ? {
          ...normalizedCandidate(candidate),
          status,
          edited_trait: editedTrait.trim(),
        }
      : normalizedCandidate(candidate)
  ))
);

export const buildPersonaReviewSummary = (
  result: PersonaInsightsResult,
  insights: PersonaInsightsDetail | null,
): PersonaReviewSummary => {
  const publicPersona = buildPublicPersona(result);
  const candidates = (result.dailyPersonaCandidates || []).map(normalizedCandidate);
  const publicSections = [
    publicPersona.summary,
    publicPersona.style.length,
    publicPersona.interactionPatterns.length,
    publicPersona.seriousMode.length,
    publicPersona.antiPatterns.length,
    publicPersona.boundaries.length,
  ];
  return {
    publicSectionCount: publicSections.filter(Boolean).length,
    candidateCount: candidates.length,
    acceptedCandidateCount: candidates.filter((candidate) => candidate.status === 'accepted').length,
    warningCount: insights?.sourceTreatment?.warnings?.length || 0,
  };
};

export const buildPersonaReviewPayload = (
  result: PersonaInsightsResult,
  insights: PersonaInsightsDetail,
) => ({
  persona_result: {
    ...result,
    publicPersona: buildPublicPersona(result),
    dailyPersonaCandidates: (result.dailyPersonaCandidates || []).map(normalizedCandidate),
  },
  persona_insights: insights,
});
