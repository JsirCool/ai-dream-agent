export interface AppletConfig {
  configured: boolean;
  activeProviderName: string;
  modelName: string;
  chatRuntime: 'active_model_provider' | 'local_stub' | 'env_model_provider' | 'unknown';
  healthLoaded: boolean;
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

export interface SourceLineageItem {
  label: string;
  value: string;
  detail?: string;
}

export interface FlowExplanation {
  summary: string;
  state?: string;
  mode?: string;
  source_lineage?: SourceLineageItem[];
  [key: string]: unknown;
}

export interface PersonaEvidenceRef {
  chunkId: string;
  chunkNo: number;
  sourceType: string;
  score: number;
  qualityScore: number;
  qualityLevel: string;
  matchedEvidence: string[];
  summary: string;
}

export interface PersonaEvidenceBinding {
  section: string;
  title: string;
  summary: string;
  evidenceRefs: PersonaEvidenceRef[];
}

export interface PersonaChunkQuality {
  score: number;
  level: string;
  notes: string[];
  warnings: string[];
  evidenceCount: number;
  targetUtteranceCount: number;
  triggerPairCount: number;
  charCount: number;
}

export interface PersonaSourceQuality {
  averageScore: number;
  highestScore: number;
  lowestScore: number;
  chunkCount: number;
  highQualityCount: number;
  mediumQualityCount: number;
  lowQualityCount: number;
  bindingCount: number;
  warnings: string[];
  bySourceType: Record<string, { count: number; averageScore: number }>;
}

export interface PersonaPublicPersona {
  summary: string;
  style: string[];
  interactionPatterns: {
    relationshipType?: string;
    triggerType: string;
    responseMode: string;
    evidence: string[];
    confidence: string;
  }[];
  seriousMode: string[];
  antiPatterns: string[];
  boundaries: string[];
}

export interface PersonaDailyCandidate {
  candidate_id: string;
  trait: string;
  evidence: string[];
  reason: string;
  risk: string;
  confidence: string;
  status: 'pending' | 'accepted' | 'ignored';
  edited_trait: string;
}

export interface PersonaSourceTreatment {
  naturalInteractionCount: number;
  cameraPresentationCount: number;
  commercialReadCount: number;
  coSpeechCount: number;
  otherRoleCount: number;
  noiseCount: number;
  seriousSceneCount?: number;
  warnings: string[];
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
    evidenceRefs?: PersonaEvidenceRef[];
  }[];
  decisionHeuristics?: {
    rule: string;
    scenario: string;
    evidence: string[];
    confidence: string;
    evidenceRefs?: PersonaEvidenceRef[];
  }[];
  interactionPatterns?: {
    relationshipType?: string;
    triggerType: string;
    responseMode: string;
    evidence: string[];
    confidence: string;
    evidenceRefs?: PersonaEvidenceRef[];
  }[];
  antiPatterns?: string[];
  tensions?: {
    tension: string;
    evidence: string[];
    handling: string;
    evidenceRefs?: PersonaEvidenceRef[];
  }[];
  boundaries?: string[];
  memoryCandidates: string[];
  evidenceBindings?: PersonaEvidenceBinding[];
  publicPersona?: PersonaPublicPersona;
  dailyPersonaCandidates?: PersonaDailyCandidate[];
  acceptedDailyPersonaTraits?: string[];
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
  sourceQuality?: PersonaSourceQuality;
  sourceTreatment?: PersonaSourceTreatment;
  latestRun?: PersonaDistillationRun | null;
  sourceChunks?: PersonaSourceChunk[];
  persona_result?: PersonaInsightsResult;
  personaFacets?: PersonaFacet[];
  facetSummary?: Record<string, number>;
  explanation?: FlowExplanation;
}

export interface PersonaFacet {
  facet_id: string;
  version_id: string;
  facet_key: string;
  facet_group: string;
  title: string;
  content: string;
  status: string;
  source_kind: string;
  source_ref: string;
  source_run_id: string;
  source_chunk_id: string;
  source_message_id: string;
  source_evaluation_id: string;
  confidence: number;
  support_count: number;
  contradiction_count: number;
  priority: number;
  review_note: string;
  evidence: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  approved_at?: string | null;
  archived_at?: string | null;
}

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  createdAt: number;
}

export interface ChatRetrievedMemory {
  memory_id: string;
  category: string;
  topic: string;
  content: string;
  source_type: string;
  trust_level: string;
  score: number;
}

export interface ChatAppliedSkill {
  skill_key: string;
  display_name: string;
  description: string;
  instruction: string;
}

export interface LifeTree {
  tree_id: string;
  version_id: string;
  persona_profile_id: string;
  root_branch_id: string;
  life_seed: Record<string, unknown>;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface LifeBranch {
  branch_id: string;
  tree_id: string;
  parent_branch_id: string;
  fork_node_id: string;
  branch_key: string;
  branch_name: string;
  fork_reason: string;
  branch_depth: number;
  branch_role: 'main' | 'simulation' | 'dream_simulation' | 'directed_growth' | string;
  is_trainable: number;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface LifeNode {
  node_id: string;
  tree_id: string;
  branch_id: string;
  node_type: 'stage' | 'intervention' | string;
  node_order: number;
  age_years: number;
  age_label: string;
  stage_key: string;
  milestone_name: string;
  stage_biography: string;
  future_status: 'complete' | 'needs_simulation' | string;
  layout_json: {
    x?: number;
    y?: number;
    [key: string]: unknown;
  };
  life_state_snapshot_id: string;
  knowledge_state_snapshot_id: string;
  created_at: string;
  updated_at: string;
}

export interface LifeStateView {
  node: LifeNode;
  snapshot: {
    snapshot_id: string;
    identity_threads: string[];
    traits: Record<string, unknown>;
    goals: unknown[];
    relationships: Record<string, unknown>;
    habits: unknown[];
    skills: Record<string, unknown>;
    resources: Record<string, unknown>;
    emotion: Record<string, unknown>;
    [key: string]: unknown;
  };
}

export interface LifeEvent {
  event_id: string;
  tree_id: string;
  branch_id: string;
  node_id: string;
  event_order: number;
  age_years: number;
  title: string;
  summary: string;
  detail: string;
  event_type: string;
  source_type: string;
  source_ref: string;
  impact?: Record<string, unknown>;
  skill_delta?: Record<string, unknown>;
  is_intervention: number;
  created_at: string;
  updated_at: string;
}

export interface LifeNodeMemoryItem {
  memory_id: string;
  category: string;
  topic: string;
  content: string;
  source_type: string;
  trust_level: string;
  score?: number;
  scope_type?: string;
  tree_id?: string;
  branch_id?: string;
  node_id?: string;
}

export interface LifeSelection {
  treeId: string;
  branchId: string;
  nodeId: string;
  branchRole?: string;
  branchName?: string;
  forkReason?: string;
  ageLabel?: string;
  ageYears?: number;
  stageKey?: string;
  milestoneName?: string;
}

export interface KnowledgePack {
  pack_id: string;
  version_id: string;
  pack_key: string;
  pack_type: string;
  display_name: string;
  stage_key: string;
  domain_key: string;
  risk_level: string;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface KnowledgeSource {
  source_id: string;
  pack_id: string;
  version_id: string;
  source_type: string;
  title: string;
  content: string;
  checksum: string;
  metadata?: Record<string, unknown>;
  status: string;
  created_at: string;
  updated_at: string;
  chunks?: KnowledgeChunkHit[];
}

export interface KnowledgeChunkHit {
  chunk_id: string;
  source_id: string;
  pack_id: string;
  version_id: string;
  content: string;
  citation_key: string;
  score: number;
  pack_name?: string;
  pack_key?: string;
  domain_key?: string;
  source_title?: string;
  required_mastery_tier?: number;
}

export interface KnowledgeSearchResult {
  retrieval_mode: string;
  query: string;
  visible_pack_ids: string[];
  pack_ids: string[];
  chunk_ids: string[];
  scores: Record<string, number>;
  chunks: KnowledgeChunkHit[];
}

export interface CapabilityExplorationTask {
  task_id: string;
  version_id: string;
  tree_id: string;
  branch_id: string;
  node_id: string;
  branch_role: string;
  direction_key: string;
  direction_label: string;
  trigger_source: string;
  trigger_ref: string;
  trigger_text: string;
  search_plan?: Record<string, unknown>;
  status: string;
  status_reason: string;
  created_at: string;
  updated_at: string;
}

export interface CapabilitySourceCandidate {
  candidate_id: string;
  task_id: string;
  source_kind: string;
  platform: string;
  title: string;
  source_url: string;
  license_text: string;
  risk_level: string;
  summary: string;
  content?: string;
  metadata?: Record<string, unknown>;
  download_status: string;
  check_status: string;
  apply_status: string;
  score: number;
  created_at: string;
  updated_at: string;
}

export interface CapabilityDreamTarget {
  tree_id: string;
  branch_id: string;
  node_id: string;
  branch_role: string;
  created_branch: boolean;
  source_node_id: string;
}

export interface CapabilityDreamHandoffResponse {
  target: CapabilityDreamTarget;
  task: CapabilityExplorationTask;
  candidates: CapabilitySourceCandidate[];
}

export interface CapabilityApplicationResult {
  application_id?: string;
  candidate_id: string;
  target_type: string;
  target_id: string;
  status: string;
}

export interface ChatReplyExplanation extends FlowExplanation {
  trace_id: string;
  persona_context: string;
  speaker: {
    identity?: string;
    relationship?: string;
    instruction?: string;
  };
  retrieved_memories: ChatRetrievedMemory[];
  retrieved_knowledge?: KnowledgeChunkHit[];
  life_context?: {
    tree_id?: string;
    branch_id?: string;
    node_id?: string;
    age_label?: string;
    age_years?: number;
    stage_key?: string;
    milestone_name?: string;
  };
  applied_skills: ChatAppliedSkill[];
  boundary: Record<string, unknown>;
  persona_evaluation?: {
    score?: number;
    level?: string;
    reasons?: string[];
    warnings?: string[];
    matchedStyleTerms?: string[];
    [key: string]: unknown;
  };
}

export interface AgentChatResponse {
  conversation_id?: string;
  message_id?: string;
  reply?: string;
  response?: string;
  used_skills?: string[];
  retrieved_memory_ids?: string[];
  retrieved_knowledge_ids?: string[];
  knowledge_query_id?: string;
  life_context?: ChatReplyExplanation['life_context'];
  risk_level?: string;
  trace_id?: string;
  context_sync_enabled?: boolean;
  memory_capture_status?: string;
  captured_memory_id?: string;
  speaker_identity?: string;
  speaker_relationship?: string;
  persona_evaluation?: ChatReplyExplanation['persona_evaluation'];
  boundary_decision?: Record<string, unknown>;
  explanation?: ChatReplyExplanation;
  model?: {
    provider: string;
    name: string;
    is_stub: boolean;
  };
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

export interface PersonaReplyEvaluation {
  evaluation_id: string;
  version_id: string;
  conversation_id: string;
  message_id: string;
  trace_id: string;
  message_role: string;
  reply_text: string;
  rating: number;
  comment: string;
  suggestion: string;
  issue_types: string[];
  created_at: string;
  updated_at: string;
}

export interface ConversationReviewDetail extends ConversationTrace {
  evaluations: PersonaReplyEvaluation[];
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
      evidenceRefs?: PersonaEvidenceRef[];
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
    replyText?: string;
    review?: {
      rating: number;
      comment: string;
      suggestion: string;
      issueTypes: string[];
    };
    reviewNotes?: string[];
    conversationId?: string;
    messageId?: string;
    traceId?: string;
    facts?: string[];
    memoryCandidates?: string[];
    evidence?: string[];
    sourceType?: string;
    charCount?: number;
    quality?: PersonaChunkQuality;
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
    mode?: string;
    conversation_id?: string;
    evaluation_count?: number;
    [key: string]: unknown;
  };
  persona_result: PersonaInsightsResult | null;
  persona_insights: PersonaInsightsDetail | null;
  source_chunks?: PersonaSourceChunk[];
  created_at: string;
  updated_at: string;
  started_at?: string;
  completed_at?: string;
}

export type DreamRunStatus = 'running' | 'ready' | 'applied' | 'skipped' | 'failed';

export interface DreamStage {
  key: string;
  label: string;
  summary: string;
  done: boolean;
}

export interface DreamSignal {
  signal_type: string;
  title: string;
  summary: string;
  evidence?: Record<string, unknown>;
  source_id: string;
  source_type: string;
  strength: number;
}

export interface DreamMemoryChange {
  change_type: string;
  category: string;
  topic: string;
  title?: string;
  content: string;
  memory_point?: string;
  reason: string;
  usage?: string;
  confidence: number;
  source_signal_ids?: string[];
  write_target?: string;
  review_status?: string;
}

export interface DreamSummary {
  headline?: string;
  run_date?: string;
  feed?: {
    title: string;
    description: string;
    observation_count: number;
    memory_count: number;
  };
  remembered?: {
    title: string;
    description: string;
    memory_change_count: number;
  };
  likeness?: {
    title: string;
    description: string;
    items: string[];
  };
  stages?: DreamStage[];
  signals?: DreamSignal[];
  memory_changes?: DreamMemoryChange[];
  memory_points?: DreamMemoryChange[];
  brief_memory_points?: string[];
  needs_persona_adjustment?: boolean;
  persona_judge_reason?: string;
  needs_new_skill?: boolean;
  skill_judge_reason?: string;
  skill_purpose?: string;
  skill_test_plan?: string;
  patch_id?: string;
  patch_status?: string;
  explanation?: FlowExplanation;
}

export interface DreamPatch {
  patch_id: string;
  run_id: string;
  version_id: string;
  target_version_no: string;
  status: string;
  title: string;
  summary: string;
  patch: {
    stages?: DreamStage[];
    signals?: DreamSignal[];
    memory_changes?: DreamMemoryChange[];
    memory_points?: DreamMemoryChange[];
    brief_memory_points?: string[];
    needs_persona_adjustment?: boolean;
    persona_judge_reason?: string;
    needs_new_skill?: boolean;
    skill_judge_reason?: string;
    skill_purpose?: string;
    skill_test_plan?: string;
    likeness?: string[];
    source?: Record<string, unknown>;
    [key: string]: unknown;
  };
  source_observation_ids: string[];
  source_memory_ids: string[];
  risk_level: string;
  created_at: string;
  updated_at: string;
  applied_at?: string | null;
  created_memory_items?: { memory_id: string; content: string }[];
}

export interface DreamRun {
  run_id: string;
  run_key: string;
  version_id: string;
  run_date: string;
  trigger_type: string;
  direction: string;
  status: DreamRunStatus;
  stage: string;
  progress: number;
  source_start_at: string;
  source_end_at: string;
  source_observation_count: number;
  source_memory_count: number;
  signal_count: number;
  memory_change_count: number;
  patch_id: string;
  summary: DreamSummary;
  error_message: string;
  created_at: string;
  updated_at: string;
  started_at?: string | null;
  completed_at?: string | null;
  patch?: DreamPatch;
}

export type SkillCandidateStatus =
  | 'candidate'
  | 'testing'
  | 'ready_for_review'
  | 'enabled'
  | 'rejected'
  | 'archived';

export interface SkillSandboxCaseResult {
  case_id: string;
  title: string;
  input: string;
  speaker_identity: string;
  relationship: string;
  baseline_response: string;
  candidate_response: string;
}

export interface SkillSandboxRun {
  sandbox_run_id: string;
  candidate_id: string;
  version_id: string;
  status: string;
  case_results: SkillSandboxCaseResult[];
  model: {
    provider?: string;
    name?: string;
    is_stub?: boolean;
  };
  error_message: string;
  created_at: string;
  completed_at?: string | null;
}

export interface SkillCandidate {
  candidate_id: string;
  version_id: string;
  source_run_id: string;
  source_patch_id: string;
  skill_key: string;
  display_name: string;
  description: string;
  what_is_skill?: string;
  why_this_skill?: string;
  usage?: string;
  skill_purpose?: string;
  skill_test_plan?: string;
  skill_type: string;
  trigger_rule: string;
  forbidden_behaviors: string[];
  skill_md_content: string;
  eval_cases: {
    case_id: string;
    title: string;
    speaker_identity: string;
    relationship: string;
    input: string;
  }[];
  source_refs: {
    run_id: string;
    patch_id: string;
    reason: string;
  }[];
  source_relationships?: string[];
  config?: {
    candidate_id?: string;
    relationships?: string[];
    prompt_instruction?: string;
    [key: string]: unknown;
  };
  status: SkillCandidateStatus;
  review_note: string;
  created_at: string;
  updated_at: string;
  tested_at?: string | null;
  enabled_at?: string | null;
  latest_sandbox?: SkillSandboxRun | null;
}

export interface SkillRecord {
  skill_id: string;
  version_id: string;
  skill_key: string;
  display_name: string;
  description: string;
  skill_type: string;
  trigger_rule: string;
  skill_md_path: string;
  status: string;
  config: {
    candidate_id?: string;
    relationships?: string[];
    prompt_instruction?: string;
    sandbox_run_id?: string;
    [key: string]: unknown;
  };
  created_at: string;
  updated_at: string;
}

export interface SkillCallLog {
  skill_call_id: string;
  skill_id?: string | null;
  version_id: string;
  skill_key: string;
  caller: string;
  input_summary: string;
  output_summary: string;
  status: string;
  trace_id: string;
  latency_ms: number;
  metadata: {
    conversation_id?: string;
    relationship?: string;
    candidate_id?: string;
    [key: string]: unknown;
  };
  created_at: string;
}
