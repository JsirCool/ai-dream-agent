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
  created_at TEXT NOT NULL,
  FOREIGN KEY (version_id) REFERENCES agent_version(version_id) ON DELETE CASCADE,
  FOREIGN KEY (memory_index_id) REFERENCES memory_index(memory_index_id)
);

CREATE INDEX IF NOT EXISTS idx_memory_item_version_category ON memory_item(version_id, category);
CREATE INDEX IF NOT EXISTS idx_memory_item_version_status ON memory_item(version_id, status);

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

CREATE TABLE IF NOT EXISTS conversation_record (
  conversation_id TEXT PRIMARY KEY,
  version_id TEXT NOT NULL,
  channel TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'created',
  risk_level TEXT NOT NULL DEFAULT 'low',
  context_sync_enabled INTEGER NOT NULL DEFAULT 1,
  memory_capture_status TEXT NOT NULL DEFAULT 'legacy',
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
