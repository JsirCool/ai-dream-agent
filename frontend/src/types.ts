export interface AppletConfig {
  configured: boolean;
  activeProviderName: string;
  modelName: string;
}

export interface ModelProvider {
  provider_id: string;
  provider_type: string;
  display_name: string;
  base_url: string;
  model: string;
  wire_api?: string;
  reasoning_effort?: string;
  disable_response_storage?: boolean;
  configured: boolean;
  masked_key: string;
  is_active: boolean;
}

export interface ModelSettings {
  providers: ModelProvider[];
  active_provider: ModelProvider | null;
}

export interface PersonaData {
  id?: string;
  name: string;
  personalInfo: string;
  dialogueHistory: string;
}

export interface CurrentPersona {
  version_id: string;
  configured: boolean;
  name: string;
  identity: string;
  source: string;
  updated_at: string;
}

export interface PersonaInsightsResult {
  identity: string;
  character: string[];
  style: string[];
  preferences: string[];
  mentalModels?: {
    name: string;
    summary: string;
    evidence: string[];
    usage: string;
    limitation: string;
    confidence: string;
  }[];
  decisionHeuristics?: {
    rule: string;
    scenario: string;
    evidence: string[];
    confidence: string;
  }[];
  interactionPatterns?: {
    relationshipType?: string;
    triggerType: string;
    responseMode: string;
    evidence: string[];
    confidence: string;
  }[];
  antiPatterns?: string[];
  tensions?: {
    tension: string;
    evidence: string[];
    handling: string;
  }[];
  boundaries?: string[];
  memoryCandidates: string[];
}

export interface PersonaInsightsDetail {
  languageStyle: {
    tone: string[];
    patterns: string[];
    emotions: string[];
    rhythm: string;
    forbidden: string[];
    sentenceFingerprint?: {
      avgSentenceLength: string;
      questionRatio: string;
      analogyDensity: string;
      firstPersonUsage: string;
      certaintyLevel: string;
      transitionHabits: string;
    };
    signaturePhrases?: string[];
    styleTags?: string[];
  };
  memoryIndex: {
    category: string;
    keywords: string[];
    importance: string;
    sourceSummary: string;
  }[];
  baseMemory: {
    background: string;
    domain: string;
    values: string[];
    commonTopics: string[];
    interactionStyle: string;
  };
  distillationMethod?: {
    sourceMode: string;
    evidenceQuality: string;
    phases: string[];
    tripleVerification: string;
    roleSeparation?: string;
  };
  qualityChecklist?: {
    mentalModelsCount: string;
    evidenceCoverage: string;
    uncertaintyNotes: string[];
    sourceWarnings: string[];
  };
  latestRun?: PersonaDistillationRun | null;
  sourceChunks?: PersonaSourceChunk[];
  persona_result?: PersonaInsightsResult;
}

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  createdAt: number;
}

export interface ConversationRecord {
  conversation_id: string;
  version_id: string;
  channel: string;
  status: string;
  risk_level: string;
  context_sync_enabled?: boolean;
  memory_capture_status?: string;
  trace_id: string;
  created_at: string;
  updated_at: string;
}

export interface ConversationMessageRecord {
  message_id: string;
  conversation_id: string;
  role: string;
  content: string;
  created_at: string;
}

export interface ConversationTrace {
  conversation: ConversationRecord;
  messages: ConversationMessageRecord[];
  model_traces?: unknown[];
  retrieval_logs?: unknown[];
  observation_logs?: unknown[];
}

export interface ConversationSummary extends ConversationRecord {
  title: string;
  preview: string;
}

export type PersonaDistillationStatus = 'queued' | 'extracting' | 'synthesizing' | 'review_ready' | 'saved' | 'failed';

export interface PersonaSourceChunk {
  chunk_id: string;
  run_id: string;
  version_id: string;
  source_type: string;
  chunk_no: number;
  content: string;
  checksum: string;
  token_estimate: number;
  status: string;
  extraction?: {
    summary?: string;
    styleSignals?: string[];
    personalitySignals?: string[];
    interactionPatterns?: {
      relationshipType?: string;
      triggerType: string;
      responseMode: string;
      evidence: string[];
      confidence: string;
    }[];
    targetName?: string;
    targetUtterances?: string[];
    triggerResponsePairs?: {
      triggerRole: string;
      relationshipType?: string;
      trigger: string;
      response: string;
    }[];
    roleSeparation?: string;
    facts?: string[];
    memoryCandidates?: string[];
    evidence?: string[];
    sourceType?: string;
    charCount?: number;
  };
  created_at: string;
  updated_at: string;
}

export interface PersonaDistillationRun {
  run_id: string;
  version_id: string;
  blogger_name: string;
  status: PersonaDistillationStatus;
  stage: string;
  progress: number;
  source_chars: number;
  chunk_count: number;
  model: {
    provider: string;
    name: string;
  };
  error_message: string;
  skill_call_id: string;
  stage_detail: {
    message?: string;
  };
  persona_result: PersonaInsightsResult | null;
  persona_insights: PersonaInsightsDetail | null;
  source_chunks?: PersonaSourceChunk[];
  created_at: string;
  updated_at: string;
  started_at?: string;
  completed_at?: string;
}
