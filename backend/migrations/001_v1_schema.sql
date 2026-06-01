CREATE TABLE IF NOT EXISTS agent_version (
  version_id TEXT PRIMARY KEY,
  version_no TEXT NOT NULL UNIQUE,
  version_name TEXT NOT NULL,
  base_version_id TEXT,
  status TEXT NOT NULL DEFAULT 'draft',
  snapshot_uri TEXT,
  memory_index_uri TEXT,
  skill_registry_uri TEXT,
  evaluation_summary TEXT NOT NULL DEFAULT '{}',
  change_summary TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  created_by TEXT NOT NULL DEFAULT 'system',
  FOREIGN KEY (base_version_id) REFERENCES agent_version(version_id)
);

CREATE INDEX IF NOT EXISTS idx_agent_version_status ON agent_version(status);

CREATE TABLE IF NOT EXISTS version_snapshot (
  snapshot_id TEXT PRIMARY KEY,
  version_id TEXT NOT NULL,
  snapshot_type TEXT NOT NULL,
  snapshot_json TEXT NOT NULL,
  checksum TEXT NOT NULL,
  created_at TEXT NOT NULL,
  created_by TEXT NOT NULL DEFAULT 'system',
  UNIQUE (version_id, snapshot_type),
  FOREIGN KEY (version_id) REFERENCES agent_version(version_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_version_snapshot_version_type ON version_snapshot(version_id, snapshot_type);

CREATE TABLE IF NOT EXISTS persona_profile (
  persona_id TEXT PRIMARY KEY,
  version_id TEXT NOT NULL,
  profile_type TEXT NOT NULL,
  content TEXT NOT NULL,
  source TEXT NOT NULL,
  confidence REAL NOT NULL DEFAULT 1.0,
  visibility TEXT NOT NULL DEFAULT 'internal',
  review_status TEXT NOT NULL DEFAULT 'approved',
  checksum TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY (version_id) REFERENCES agent_version(version_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_persona_profile_version ON persona_profile(version_id, profile_type);

CREATE TABLE IF NOT EXISTS corpus_item (
  corpus_id TEXT PRIMARY KEY,
  version_id TEXT NOT NULL,
  source TEXT NOT NULL,
  content TEXT NOT NULL,
  checksum TEXT NOT NULL,
  created_at TEXT NOT NULL,
  FOREIGN KEY (version_id) REFERENCES agent_version(version_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_corpus_item_version ON corpus_item(version_id, created_at);

CREATE TABLE IF NOT EXISTS persona_distillation_run (
  run_id TEXT PRIMARY KEY,
  version_id TEXT NOT NULL,
  blogger_name TEXT NOT NULL,
  profile TEXT NOT NULL DEFAULT '',
  dialogue_samples TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'queued',
  stage TEXT NOT NULL DEFAULT 'queued',
  progress INTEGER NOT NULL DEFAULT 0,
  source_chars INTEGER NOT NULL DEFAULT 0,
  chunk_count INTEGER NOT NULL DEFAULT 0,
  model_provider TEXT NOT NULL DEFAULT '',
  model TEXT NOT NULL DEFAULT '',
  result_json TEXT NOT NULL DEFAULT '{}',
  insights_json TEXT NOT NULL DEFAULT '{}',
  stage_json TEXT NOT NULL DEFAULT '{}',
  error_message TEXT NOT NULL DEFAULT '',
  skill_call_id TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  started_at TEXT,
  completed_at TEXT,
  FOREIGN KEY (version_id) REFERENCES agent_version(version_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_persona_distillation_run_version_status
  ON persona_distillation_run(version_id, status, created_at);

CREATE TABLE IF NOT EXISTS persona_source_chunk (
  chunk_id TEXT PRIMARY KEY,
  run_id TEXT NOT NULL,
  version_id TEXT NOT NULL,
  source_type TEXT NOT NULL,
  chunk_no INTEGER NOT NULL,
  content TEXT NOT NULL,
  checksum TEXT NOT NULL,
  token_estimate INTEGER NOT NULL DEFAULT 0,
  extraction_json TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'pending',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE (run_id, chunk_no),
  FOREIGN KEY (run_id) REFERENCES persona_distillation_run(run_id) ON DELETE CASCADE,
  FOREIGN KEY (version_id) REFERENCES agent_version(version_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_persona_source_chunk_run
  ON persona_source_chunk(run_id, chunk_no);

CREATE TABLE IF NOT EXISTS prompt_config (
  prompt_id TEXT PRIMARY KEY,
  version_id TEXT NOT NULL,
  prompt_type TEXT NOT NULL,
  content TEXT NOT NULL,
  checksum TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE (version_id, prompt_type),
  FOREIGN KEY (version_id) REFERENCES agent_version(version_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_prompt_config_version ON prompt_config(version_id, status);

CREATE TABLE IF NOT EXISTS memory_index (
  memory_index_id TEXT PRIMARY KEY,
  version_id TEXT NOT NULL,
  index_key TEXT NOT NULL,
  title TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'active',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE (version_id, index_key),
  FOREIGN KEY (version_id) REFERENCES agent_version(version_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_memory_index_version_key ON memory_index(version_id, index_key);

CREATE TABLE IF NOT EXISTS memory_item (
  memory_id TEXT PRIMARY KEY,
  version_id TEXT NOT NULL,
  memory_index_id TEXT,
  category TEXT NOT NULL DEFAULT 'core_persona',
  topic TEXT NOT NULL DEFAULT '',
  content TEXT NOT NULL,
  source_type TEXT NOT NULL DEFAULT 'user_provided',
  trust_level TEXT NOT NULL DEFAULT 'user_provided',
  status TEXT NOT NULL DEFAULT 'active',
  source_conversation_id TEXT NOT NULL DEFAULT '',
  source_message_id TEXT NOT NULL DEFAULT '',
  source_trace_id TEXT NOT NULL DEFAULT '',
  scope_type TEXT NOT NULL DEFAULT 'global',
  tree_id TEXT NOT NULL DEFAULT '',
  branch_id TEXT NOT NULL DEFAULT '',
  node_id TEXT NOT NULL DEFAULT '',
  inheritance_mode TEXT NOT NULL DEFAULT 'inherit',
  visibility_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  FOREIGN KEY (version_id) REFERENCES agent_version(version_id) ON DELETE CASCADE,
  FOREIGN KEY (memory_index_id) REFERENCES memory_index(memory_index_id)
);

CREATE INDEX IF NOT EXISTS idx_memory_item_version_category ON memory_item(version_id, category);
CREATE INDEX IF NOT EXISTS idx_memory_item_version_status ON memory_item(version_id, status);

CREATE TABLE IF NOT EXISTS persona_facet (
  facet_id TEXT PRIMARY KEY,
  version_id TEXT NOT NULL,
  facet_key TEXT NOT NULL,
  facet_group TEXT NOT NULL,
  title TEXT NOT NULL,
  content TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'review_ready',
  source_kind TEXT NOT NULL DEFAULT '',
  source_ref TEXT NOT NULL DEFAULT '',
  source_run_id TEXT NOT NULL DEFAULT '',
  source_chunk_id TEXT NOT NULL DEFAULT '',
  source_message_id TEXT NOT NULL DEFAULT '',
  source_evaluation_id TEXT NOT NULL DEFAULT '',
  confidence REAL NOT NULL DEFAULT 0.5,
  support_count INTEGER NOT NULL DEFAULT 1,
  contradiction_count INTEGER NOT NULL DEFAULT 0,
  priority INTEGER NOT NULL DEFAULT 0,
  review_note TEXT NOT NULL DEFAULT '',
  evidence_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  approved_at TEXT,
  archived_at TEXT,
  UNIQUE (version_id, facet_key, source_ref),
  FOREIGN KEY (version_id) REFERENCES agent_version(version_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_persona_facet_version_status_group
  ON persona_facet(version_id, status, facet_group, updated_at);
CREATE INDEX IF NOT EXISTS idx_persona_facet_version_key
  ON persona_facet(version_id, facet_key, updated_at);

CREATE TABLE IF NOT EXISTS skill_registry (
  skill_id TEXT PRIMARY KEY,
  version_id TEXT NOT NULL,
  skill_key TEXT NOT NULL,
  display_name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  skill_type TEXT NOT NULL DEFAULT 'backend',
  trigger_rule TEXT NOT NULL DEFAULT '',
  skill_md_path TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'enabled',
  config_json TEXT NOT NULL DEFAULT '{}',
  checksum TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE (version_id, skill_key),
  FOREIGN KEY (version_id) REFERENCES agent_version(version_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_skill_registry_version_status ON skill_registry(version_id, status);
CREATE INDEX IF NOT EXISTS idx_skill_registry_key ON skill_registry(skill_key);

CREATE TABLE IF NOT EXISTS skill_call_log (
  skill_call_id TEXT PRIMARY KEY,
  skill_id TEXT,
  version_id TEXT NOT NULL,
  skill_key TEXT NOT NULL,
  caller TEXT NOT NULL,
  input_summary TEXT NOT NULL DEFAULT '',
  output_summary TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'success',
  trace_id TEXT NOT NULL DEFAULT '',
  latency_ms INTEGER NOT NULL DEFAULT 0,
  metadata_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  FOREIGN KEY (skill_id) REFERENCES skill_registry(skill_id) ON DELETE SET NULL,
  FOREIGN KEY (version_id) REFERENCES agent_version(version_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_skill_call_log_version_skill ON skill_call_log(version_id, skill_key, created_at);
CREATE INDEX IF NOT EXISTS idx_skill_call_log_trace ON skill_call_log(trace_id);

CREATE TABLE IF NOT EXISTS skill_candidate (
  candidate_id TEXT PRIMARY KEY,
  version_id TEXT NOT NULL,
  source_run_id TEXT NOT NULL DEFAULT '',
  source_patch_id TEXT NOT NULL DEFAULT '',
  skill_key TEXT NOT NULL,
  display_name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  skill_type TEXT NOT NULL DEFAULT 'conversation_style',
  trigger_rule TEXT NOT NULL DEFAULT '',
  forbidden_behaviors_json TEXT NOT NULL DEFAULT '[]',
  skill_md_content TEXT NOT NULL DEFAULT '',
  eval_cases_json TEXT NOT NULL DEFAULT '[]',
  source_refs_json TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL DEFAULT 'candidate',
  review_note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  tested_at TEXT,
  enabled_at TEXT,
  UNIQUE (version_id, skill_key),
  FOREIGN KEY (version_id) REFERENCES agent_version(version_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_skill_candidate_version_status
  ON skill_candidate(version_id, status, updated_at);

CREATE TABLE IF NOT EXISTS skill_sandbox_run (
  sandbox_run_id TEXT PRIMARY KEY,
  candidate_id TEXT NOT NULL,
  version_id TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'running',
  case_results_json TEXT NOT NULL DEFAULT '[]',
  model_json TEXT NOT NULL DEFAULT '{}',
  error_message TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  completed_at TEXT,
  FOREIGN KEY (candidate_id) REFERENCES skill_candidate(candidate_id) ON DELETE CASCADE,
  FOREIGN KEY (version_id) REFERENCES agent_version(version_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_skill_sandbox_candidate_created
  ON skill_sandbox_run(candidate_id, created_at);

CREATE TABLE IF NOT EXISTS conversation_record (
  conversation_id TEXT PRIMARY KEY,
  version_id TEXT NOT NULL,
  channel TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'created',
  risk_level TEXT NOT NULL DEFAULT 'low',
  context_sync_enabled INTEGER NOT NULL DEFAULT 1,
  memory_capture_status TEXT NOT NULL DEFAULT 'legacy',
  scope_type TEXT NOT NULL DEFAULT 'global',
  tree_id TEXT NOT NULL DEFAULT '',
  branch_id TEXT NOT NULL DEFAULT '',
  node_id TEXT NOT NULL DEFAULT '',
  trace_id TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY (version_id) REFERENCES agent_version(version_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_conversation_version_created ON conversation_record(version_id, created_at);

CREATE TABLE IF NOT EXISTS conversation_message (
  message_id TEXT PRIMARY KEY,
  conversation_id TEXT NOT NULL,
  role TEXT NOT NULL,
  content TEXT NOT NULL,
  created_at TEXT NOT NULL,
  FOREIGN KEY (conversation_id) REFERENCES conversation_record(conversation_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_conversation_message_conversation ON conversation_message(conversation_id, created_at);

CREATE TABLE IF NOT EXISTS persona_reply_evaluation (
  evaluation_id TEXT PRIMARY KEY,
  version_id TEXT NOT NULL,
  conversation_id TEXT NOT NULL,
  message_id TEXT NOT NULL,
  trace_id TEXT NOT NULL DEFAULT '',
  message_role TEXT NOT NULL DEFAULT 'assistant',
  reply_text TEXT NOT NULL DEFAULT '',
  rating INTEGER NOT NULL DEFAULT 0,
  comment TEXT NOT NULL DEFAULT '',
  suggestion TEXT NOT NULL DEFAULT '',
  issue_types TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE (conversation_id, message_id),
  FOREIGN KEY (version_id) REFERENCES agent_version(version_id) ON DELETE CASCADE,
  FOREIGN KEY (conversation_id) REFERENCES conversation_record(conversation_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_persona_reply_evaluation_version_conversation
  ON persona_reply_evaluation(version_id, conversation_id, created_at);

CREATE TABLE IF NOT EXISTS model_trace (
  model_trace_id TEXT PRIMARY KEY,
  trace_id TEXT NOT NULL,
  conversation_id TEXT NOT NULL,
  provider TEXT NOT NULL,
  model TEXT NOT NULL,
  prompt_checksum TEXT NOT NULL,
  request_json TEXT NOT NULL,
  response_json TEXT NOT NULL,
  status TEXT NOT NULL,
  latency_ms INTEGER NOT NULL DEFAULT 0,
  token_usage TEXT NOT NULL DEFAULT '{}',
  error_message TEXT NOT NULL DEFAULT '',
  is_stub INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  FOREIGN KEY (conversation_id) REFERENCES conversation_record(conversation_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_model_trace_trace_id ON model_trace(trace_id);
CREATE INDEX IF NOT EXISTS idx_model_trace_conversation ON model_trace(conversation_id);

CREATE TABLE IF NOT EXISTS retrieval_log (
  retrieval_log_id TEXT PRIMARY KEY,
  trace_id TEXT NOT NULL,
  conversation_id TEXT NOT NULL,
  version_id TEXT NOT NULL,
  query TEXT NOT NULL,
  retrieved_memory_ids TEXT NOT NULL DEFAULT '[]',
  scores TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  FOREIGN KEY (conversation_id) REFERENCES conversation_record(conversation_id) ON DELETE CASCADE,
  FOREIGN KEY (version_id) REFERENCES agent_version(version_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_retrieval_log_trace_id ON retrieval_log(trace_id);

CREATE TABLE IF NOT EXISTS observation_log (
  observation_id TEXT PRIMARY KEY,
  version_id TEXT NOT NULL,
  conversation_id TEXT,
  message_id TEXT,
  user_input TEXT NOT NULL DEFAULT '',
  ai_response TEXT NOT NULL DEFAULT '',
  event_type TEXT NOT NULL,
  risk_level TEXT NOT NULL DEFAULT 'low',
  used_skills TEXT NOT NULL DEFAULT '[]',
  retrieved_memory_ids TEXT NOT NULL DEFAULT '[]',
  trace_id TEXT NOT NULL DEFAULT '',
  processed_by_dream INTEGER NOT NULL DEFAULT 0,
  notes TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  FOREIGN KEY (version_id) REFERENCES agent_version(version_id) ON DELETE CASCADE,
  FOREIGN KEY (conversation_id) REFERENCES conversation_record(conversation_id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_observation_version_event ON observation_log(version_id, event_type, processed_by_dream);
CREATE INDEX IF NOT EXISTS idx_observation_created_at ON observation_log(created_at);

CREATE TABLE IF NOT EXISTS dream_run (
  run_id TEXT PRIMARY KEY,
  run_key TEXT NOT NULL UNIQUE,
  version_id TEXT NOT NULL,
  run_date TEXT NOT NULL,
  trigger_type TEXT NOT NULL DEFAULT 'manual',
  direction TEXT NOT NULL DEFAULT 'daily_memory',
  status TEXT NOT NULL DEFAULT 'running',
  stage TEXT NOT NULL DEFAULT 'orient',
  progress INTEGER NOT NULL DEFAULT 0,
  source_start_at TEXT NOT NULL DEFAULT '',
  source_end_at TEXT NOT NULL DEFAULT '',
  source_observation_count INTEGER NOT NULL DEFAULT 0,
  source_memory_count INTEGER NOT NULL DEFAULT 0,
  signal_count INTEGER NOT NULL DEFAULT 0,
  memory_change_count INTEGER NOT NULL DEFAULT 0,
  patch_id TEXT NOT NULL DEFAULT '',
  summary_json TEXT NOT NULL DEFAULT '{}',
  error_message TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  started_at TEXT,
  completed_at TEXT,
  FOREIGN KEY (version_id) REFERENCES agent_version(version_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_dream_run_version_date ON dream_run(version_id, run_date, created_at);
CREATE INDEX IF NOT EXISTS idx_dream_run_status ON dream_run(status, run_date);

CREATE TABLE IF NOT EXISTS dream_patch (
  patch_id TEXT PRIMARY KEY,
  run_id TEXT NOT NULL,
  version_id TEXT NOT NULL,
  target_version_no TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'generated',
  title TEXT NOT NULL DEFAULT '',
  summary TEXT NOT NULL DEFAULT '',
  patch_json TEXT NOT NULL DEFAULT '{}',
  source_observation_ids TEXT NOT NULL DEFAULT '[]',
  source_memory_ids TEXT NOT NULL DEFAULT '[]',
  risk_level TEXT NOT NULL DEFAULT 'low',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  applied_at TEXT,
  FOREIGN KEY (run_id) REFERENCES dream_run(run_id) ON DELETE CASCADE,
  FOREIGN KEY (version_id) REFERENCES agent_version(version_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_dream_patch_version_status ON dream_patch(version_id, status, created_at);

CREATE TABLE IF NOT EXISTS hallucination_case (
  hallucination_case_id TEXT PRIMARY KEY,
  version_id TEXT NOT NULL,
  conversation_id TEXT NOT NULL,
  message_id TEXT,
  event_type TEXT NOT NULL,
  risk_level TEXT NOT NULL DEFAULT 'medium',
  notes TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  FOREIGN KEY (version_id) REFERENCES agent_version(version_id) ON DELETE CASCADE,
  FOREIGN KEY (conversation_id) REFERENCES conversation_record(conversation_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_hallucination_version ON hallucination_case(version_id, created_at);

CREATE TABLE IF NOT EXISTS model_provider (
  provider_id TEXT PRIMARY KEY,
  provider_type TEXT NOT NULL,
  display_name TEXT NOT NULL,
  base_url TEXT NOT NULL,
  api_key TEXT NOT NULL DEFAULT '',
  model TEXT NOT NULL DEFAULT '',
  wire_api TEXT NOT NULL DEFAULT 'chat_completions',
  reasoning_effort TEXT NOT NULL DEFAULT 'medium',
  disable_response_storage INTEGER NOT NULL DEFAULT 0,
  is_active INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_model_provider_active ON model_provider(is_active, provider_type);

CREATE TABLE IF NOT EXISTS life_tree (
  tree_id TEXT PRIMARY KEY,
  version_id TEXT NOT NULL,
  persona_profile_id TEXT NOT NULL DEFAULT '',
  root_branch_id TEXT NOT NULL DEFAULT '',
  life_seed_json TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'active',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY (version_id) REFERENCES agent_version(version_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_life_tree_version ON life_tree(version_id, status, created_at);

CREATE TABLE IF NOT EXISTS life_branch (
  branch_id TEXT PRIMARY KEY,
  tree_id TEXT NOT NULL,
  parent_branch_id TEXT NOT NULL DEFAULT '',
  fork_node_id TEXT NOT NULL DEFAULT '',
  branch_key TEXT NOT NULL,
  branch_name TEXT NOT NULL,
  fork_reason TEXT NOT NULL DEFAULT '',
  branch_depth INTEGER NOT NULL DEFAULT 0,
  branch_role TEXT NOT NULL DEFAULT 'simulation',
  is_trainable INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'active',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE (tree_id, branch_key),
  FOREIGN KEY (tree_id) REFERENCES life_tree(tree_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_life_branch_tree ON life_branch(tree_id, status, branch_depth);

CREATE TABLE IF NOT EXISTS life_node (
  node_id TEXT PRIMARY KEY,
  tree_id TEXT NOT NULL,
  branch_id TEXT NOT NULL,
  node_order INTEGER NOT NULL,
  age_years INTEGER NOT NULL DEFAULT 0,
  age_label TEXT NOT NULL DEFAULT '',
  stage_key TEXT NOT NULL DEFAULT '',
  milestone_name TEXT NOT NULL DEFAULT '',
  node_type TEXT NOT NULL DEFAULT 'stage',
  stage_biography TEXT NOT NULL DEFAULT '',
  life_state_snapshot_id TEXT NOT NULL DEFAULT '',
  knowledge_state_snapshot_id TEXT NOT NULL DEFAULT '',
  future_status TEXT NOT NULL DEFAULT 'complete',
  layout_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE (branch_id, node_order),
  FOREIGN KEY (tree_id) REFERENCES life_tree(tree_id) ON DELETE CASCADE,
  FOREIGN KEY (branch_id) REFERENCES life_branch(branch_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_life_node_branch_order ON life_node(branch_id, node_order);
CREATE INDEX IF NOT EXISTS idx_life_node_tree_stage ON life_node(tree_id, stage_key, age_years);

CREATE TABLE IF NOT EXISTS life_event (
  event_id TEXT PRIMARY KEY,
  tree_id TEXT NOT NULL,
  branch_id TEXT NOT NULL,
  node_id TEXT NOT NULL,
  event_order INTEGER NOT NULL DEFAULT 0,
  age_years INTEGER NOT NULL DEFAULT 0,
  title TEXT NOT NULL,
  summary TEXT NOT NULL DEFAULT '',
  detail TEXT NOT NULL DEFAULT '',
  event_type TEXT NOT NULL DEFAULT 'life',
  source_type TEXT NOT NULL DEFAULT 'ai',
  source_ref TEXT NOT NULL DEFAULT '',
  impact_json TEXT NOT NULL DEFAULT '{}',
  skill_delta_json TEXT NOT NULL DEFAULT '{}',
  is_intervention INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE (node_id, event_order),
  FOREIGN KEY (tree_id) REFERENCES life_tree(tree_id) ON DELETE CASCADE,
  FOREIGN KEY (branch_id) REFERENCES life_branch(branch_id) ON DELETE CASCADE,
  FOREIGN KEY (node_id) REFERENCES life_node(node_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_life_event_node_order ON life_event(node_id, event_order);
CREATE INDEX IF NOT EXISTS idx_life_event_branch_age ON life_event(branch_id, age_years, event_type);

CREATE TABLE IF NOT EXISTS life_state_snapshot (
  snapshot_id TEXT PRIMARY KEY,
  tree_id TEXT NOT NULL,
  branch_id TEXT NOT NULL,
  node_id TEXT NOT NULL,
  traits_json TEXT NOT NULL DEFAULT '{}',
  goals_json TEXT NOT NULL DEFAULT '[]',
  relationships_json TEXT NOT NULL DEFAULT '{}',
  habits_json TEXT NOT NULL DEFAULT '[]',
  skills_json TEXT NOT NULL DEFAULT '{}',
  resources_json TEXT NOT NULL DEFAULT '{}',
  emotion_json TEXT NOT NULL DEFAULT '{}',
  identity_threads_json TEXT NOT NULL DEFAULT '[]',
  inherited_from_node_id TEXT NOT NULL DEFAULT '',
  state_revision INTEGER NOT NULL DEFAULT 1,
  compile_hash TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  FOREIGN KEY (tree_id) REFERENCES life_tree(tree_id) ON DELETE CASCADE,
  FOREIGN KEY (branch_id) REFERENCES life_branch(branch_id) ON DELETE CASCADE,
  FOREIGN KEY (node_id) REFERENCES life_node(node_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_life_state_snapshot_node ON life_state_snapshot(node_id, created_at);

CREATE TABLE IF NOT EXISTS life_intervention (
  intervention_id TEXT PRIMARY KEY,
  tree_id TEXT NOT NULL,
  branch_id TEXT NOT NULL,
  node_id TEXT NOT NULL,
  target_branch_id TEXT NOT NULL DEFAULT '',
  intervention_type TEXT NOT NULL,
  prompt TEXT NOT NULL,
  payload_json TEXT NOT NULL DEFAULT '{}',
  effect_json TEXT NOT NULL DEFAULT '{}',
  created_by TEXT NOT NULL DEFAULT 'user',
  created_at TEXT NOT NULL,
  FOREIGN KEY (tree_id) REFERENCES life_tree(tree_id) ON DELETE CASCADE,
  FOREIGN KEY (branch_id) REFERENCES life_branch(branch_id) ON DELETE CASCADE,
  FOREIGN KEY (node_id) REFERENCES life_node(node_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_life_intervention_node ON life_intervention(node_id, created_at);

CREATE TABLE IF NOT EXISTS knowledge_pack (
  pack_id TEXT PRIMARY KEY,
  version_id TEXT NOT NULL,
  pack_key TEXT NOT NULL,
  pack_type TEXT NOT NULL,
  display_name TEXT NOT NULL,
  stage_key TEXT NOT NULL DEFAULT '',
  domain_key TEXT NOT NULL DEFAULT '',
  risk_level TEXT NOT NULL DEFAULT 'low',
  template_id TEXT NOT NULL DEFAULT '',
  unlock_policy_json TEXT NOT NULL DEFAULT '{}',
  boundary_policy_json TEXT NOT NULL DEFAULT '{}',
  manifest_json TEXT NOT NULL DEFAULT '{}',
  prerequisite_pack_ids TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL DEFAULT 'draft',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE (version_id, pack_key),
  FOREIGN KEY (version_id) REFERENCES agent_version(version_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_knowledge_pack_version ON knowledge_pack(version_id, status, pack_type);

CREATE TABLE IF NOT EXISTS knowledge_source (
  source_id TEXT PRIMARY KEY,
  pack_id TEXT NOT NULL,
  version_id TEXT NOT NULL,
  source_type TEXT NOT NULL DEFAULT 'manual',
  title TEXT NOT NULL,
  content TEXT NOT NULL,
  checksum TEXT NOT NULL,
  metadata_json TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'active',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY (pack_id) REFERENCES knowledge_pack(pack_id) ON DELETE CASCADE,
  FOREIGN KEY (version_id) REFERENCES agent_version(version_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_knowledge_source_pack ON knowledge_source(pack_id, status, created_at);

CREATE TABLE IF NOT EXISTS knowledge_chunk (
  chunk_id TEXT PRIMARY KEY,
  source_id TEXT NOT NULL,
  pack_id TEXT NOT NULL,
  version_id TEXT NOT NULL,
  chunk_no INTEGER NOT NULL,
  content TEXT NOT NULL,
  token_estimate INTEGER NOT NULL DEFAULT 0,
  embedding_ref TEXT NOT NULL DEFAULT '',
  citation_key TEXT NOT NULL DEFAULT '',
  available_from_age INTEGER NOT NULL DEFAULT 0,
  available_from_node_id TEXT NOT NULL DEFAULT '',
  required_mastery_tier INTEGER NOT NULL DEFAULT 25,
  topic_tags_json TEXT NOT NULL DEFAULT '[]',
  source_trust_level TEXT NOT NULL DEFAULT 'medium',
  status TEXT NOT NULL DEFAULT 'active',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE (source_id, chunk_no),
  FOREIGN KEY (source_id) REFERENCES knowledge_source(source_id) ON DELETE CASCADE,
  FOREIGN KEY (pack_id) REFERENCES knowledge_pack(pack_id) ON DELETE CASCADE,
  FOREIGN KEY (version_id) REFERENCES agent_version(version_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_knowledge_chunk_pack_age ON knowledge_chunk(pack_id, available_from_age, status);

CREATE TABLE IF NOT EXISTS knowledge_pack_binding (
  binding_id TEXT PRIMARY KEY,
  tree_id TEXT NOT NULL,
  branch_id TEXT NOT NULL DEFAULT '',
  node_id TEXT NOT NULL DEFAULT '',
  pack_id TEXT NOT NULL,
  effect_type TEXT NOT NULL DEFAULT 'inherit',
  weight REAL NOT NULL DEFAULT 1.0,
  state_rule_json TEXT NOT NULL DEFAULT '{}',
  unlocked_by_event_id TEXT NOT NULL DEFAULT '',
  unlock_reason TEXT NOT NULL DEFAULT '',
  mastery_tier INTEGER NOT NULL DEFAULT 25,
  mastery_reason TEXT NOT NULL DEFAULT '',
  binding_source TEXT NOT NULL DEFAULT 'auto_unlock',
  created_at TEXT NOT NULL,
  UNIQUE (tree_id, branch_id, node_id, pack_id),
  FOREIGN KEY (tree_id) REFERENCES life_tree(tree_id) ON DELETE CASCADE,
  FOREIGN KEY (pack_id) REFERENCES knowledge_pack(pack_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_knowledge_binding_scope ON knowledge_pack_binding(tree_id, branch_id, node_id);

CREATE TABLE IF NOT EXISTS knowledge_state_snapshot (
  snapshot_id TEXT PRIMARY KEY,
  tree_id TEXT NOT NULL,
  branch_id TEXT NOT NULL,
  node_id TEXT NOT NULL,
  compiled_pack_ids TEXT NOT NULL DEFAULT '[]',
  compiled_chunk_ids TEXT NOT NULL DEFAULT '[]',
  state_json TEXT NOT NULL DEFAULT '{}',
  source_fingerprint_json TEXT NOT NULL DEFAULT '{}',
  compile_hash TEXT NOT NULL DEFAULT '',
  invalidated_at TEXT,
  created_at TEXT NOT NULL,
  FOREIGN KEY (tree_id) REFERENCES life_tree(tree_id) ON DELETE CASCADE,
  FOREIGN KEY (branch_id) REFERENCES life_branch(branch_id) ON DELETE CASCADE,
  FOREIGN KEY (node_id) REFERENCES life_node(node_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_knowledge_snapshot_node ON knowledge_state_snapshot(node_id, invalidated_at, created_at);

CREATE TABLE IF NOT EXISTS knowledge_query_log (
  query_log_id TEXT PRIMARY KEY,
  version_id TEXT NOT NULL,
  tree_id TEXT NOT NULL DEFAULT '',
  branch_id TEXT NOT NULL DEFAULT '',
  node_id TEXT NOT NULL DEFAULT '',
  trace_id TEXT NOT NULL DEFAULT '',
  query_text TEXT NOT NULL,
  retrieved_chunk_ids TEXT NOT NULL DEFAULT '[]',
  scores_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  FOREIGN KEY (version_id) REFERENCES agent_version(version_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_knowledge_query_trace ON knowledge_query_log(trace_id, created_at);

CREATE TABLE IF NOT EXISTS knowledge_gap (
  gap_id TEXT PRIMARY KEY,
  version_id TEXT NOT NULL,
  tree_id TEXT NOT NULL DEFAULT '',
  branch_id TEXT NOT NULL DEFAULT '',
  node_id TEXT NOT NULL DEFAULT '',
  gap_scope TEXT NOT NULL DEFAULT 'knowledge',
  title TEXT NOT NULL,
  content TEXT NOT NULL,
  why_it_matters TEXT NOT NULL DEFAULT '',
  recommended_action TEXT NOT NULL DEFAULT '',
  source_ref TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'open',
  created_at TEXT NOT NULL,
  resolved_at TEXT,
  FOREIGN KEY (version_id) REFERENCES agent_version(version_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_knowledge_gap_scope ON knowledge_gap(version_id, tree_id, branch_id, node_id, status);

CREATE TABLE IF NOT EXISTS capability_exploration_task (
  task_id TEXT PRIMARY KEY,
  version_id TEXT NOT NULL,
  tree_id TEXT NOT NULL,
  branch_id TEXT NOT NULL,
  node_id TEXT NOT NULL DEFAULT '',
  branch_role TEXT NOT NULL DEFAULT '',
  direction_key TEXT NOT NULL,
  direction_label TEXT NOT NULL,
  trigger_source TEXT NOT NULL DEFAULT 'manual',
  trigger_ref TEXT NOT NULL DEFAULT '',
  trigger_text TEXT NOT NULL DEFAULT '',
  search_plan_json TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'pending',
  status_reason TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY (tree_id) REFERENCES life_tree(tree_id) ON DELETE CASCADE,
  FOREIGN KEY (branch_id) REFERENCES life_branch(branch_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_capability_task_scope
ON capability_exploration_task(version_id, tree_id, branch_id, node_id);

CREATE INDEX IF NOT EXISTS idx_capability_task_direction
ON capability_exploration_task(direction_key, status);

CREATE TABLE IF NOT EXISTS capability_source_candidate (
  candidate_id TEXT PRIMARY KEY,
  task_id TEXT NOT NULL,
  source_kind TEXT NOT NULL,
  platform TEXT NOT NULL,
  title TEXT NOT NULL,
  source_url TEXT NOT NULL DEFAULT '',
  license_text TEXT NOT NULL DEFAULT '',
  risk_level TEXT NOT NULL DEFAULT 'medium',
  summary TEXT NOT NULL DEFAULT '',
  content TEXT NOT NULL DEFAULT '',
  metadata_json TEXT NOT NULL DEFAULT '{}',
  download_status TEXT NOT NULL DEFAULT 'metadata_only',
  check_status TEXT NOT NULL DEFAULT 'pending',
  apply_status TEXT NOT NULL DEFAULT 'pending',
  score REAL NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY (task_id) REFERENCES capability_exploration_task(task_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_capability_candidate_task
ON capability_source_candidate(task_id, apply_status, check_status);

CREATE TABLE IF NOT EXISTS capability_application (
  application_id TEXT PRIMARY KEY,
  candidate_id TEXT NOT NULL,
  task_id TEXT NOT NULL,
  version_id TEXT NOT NULL,
  tree_id TEXT NOT NULL,
  branch_id TEXT NOT NULL,
  node_id TEXT NOT NULL DEFAULT '',
  direction_key TEXT NOT NULL,
  target_type TEXT NOT NULL,
  target_id TEXT NOT NULL,
  effect_type TEXT NOT NULL DEFAULT 'branch_knowledge',
  is_callable INTEGER NOT NULL DEFAULT 0,
  apply_status TEXT NOT NULL DEFAULT 'applied',
  apply_report_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY (candidate_id) REFERENCES capability_source_candidate(candidate_id) ON DELETE CASCADE,
  FOREIGN KEY (task_id) REFERENCES capability_exploration_task(task_id) ON DELETE CASCADE,
  FOREIGN KEY (tree_id) REFERENCES life_tree(tree_id) ON DELETE CASCADE,
  FOREIGN KEY (branch_id) REFERENCES life_branch(branch_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_capability_application_scope
ON capability_application(version_id, tree_id, branch_id, node_id, direction_key);
