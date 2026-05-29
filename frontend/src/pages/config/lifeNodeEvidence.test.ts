import assert from 'node:assert/strict';
import test from 'node:test';

import { buildLifeNodeEvidenceQuery, buildLifeNodeEvidenceSummary } from './lifeNodeEvidence';
import { LifeBranch, LifeNode } from '../../types';

const node: LifeNode = {
  node_id: 'node_middle',
  tree_id: 'tree_1',
  branch_id: 'branch_music',
  node_type: 'intervention',
  node_order: 1,
  age_years: 13,
  age_label: '中学',
  stage_key: 'middle_school',
  milestone_name: '中学干预：系统学习音乐',
  stage_biography: '中学阶段开始每周练琴，也开始理解节奏和和弦。',
  future_status: 'needs_simulation',
  layout_json: {},
  life_state_snapshot_id: '',
  knowledge_state_snapshot_id: '',
  created_at: '',
  updated_at: '',
};

const branch: LifeBranch = {
  branch_id: 'branch_music',
  tree_id: 'tree_1',
  parent_branch_id: 'branch_main',
  fork_node_id: 'node_middle',
  branch_key: 'root_fork_1',
  branch_name: '音乐分支',
  fork_reason: '中学开始系统学习音乐',
  branch_depth: 1,
  branch_role: 'simulation',
  is_trainable: 0,
  status: 'needs_simulation',
  created_at: '',
  updated_at: '',
};

test('builds a compact evidence query from node and branch context', () => {
  const query = buildLifeNodeEvidenceQuery(node, branch);

  assert.match(query, /中学/);
  assert.match(query, /系统学习音乐/);
  assert.match(query, /节奏和和弦/);
  assert.ok(query.length <= 260);
});

test('summarizes life node evidence state for inspector display', () => {
  assert.equal(
    buildLifeNodeEvidenceSummary({ memoryCount: 2, knowledgeCount: 1, loading: false }),
    '可调用 2 条节点记忆，命中 1 条知识证据',
  );
  assert.equal(
    buildLifeNodeEvidenceSummary({ memoryCount: 0, knowledgeCount: 0, loading: false }),
    '当前节点还没有可调用记忆或知识证据',
  );
  assert.equal(
    buildLifeNodeEvidenceSummary({ memoryCount: 0, knowledgeCount: 0, loading: true }),
    '正在读取当前节点的记忆和知识范围',
  );
});
