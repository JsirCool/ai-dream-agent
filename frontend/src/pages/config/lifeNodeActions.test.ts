import assert from 'node:assert/strict';
import test from 'node:test';
import { buildGenerationPreview, buildLifeSelection, formatLifeSelectionLabel, nodeConversationKey } from './lifeNodeActions';
import { LifeBranch, LifeNode } from '../../types';

const branch: LifeBranch = {
  branch_id: 'branch_main',
  tree_id: 'tree_1',
  parent_branch_id: '',
  fork_node_id: '',
  branch_key: 'root',
  branch_name: '默认人生线',
  fork_reason: '初始根分支',
  branch_depth: 0,
  branch_role: 'main',
  is_trainable: 1,
  status: 'active',
  created_at: '',
  updated_at: '',
};

const node = (stage_key: string, node_order: number, age_label: string, milestone_name: string): LifeNode => ({
  node_id: `node_${stage_key}`,
  tree_id: 'tree_1',
  branch_id: 'branch_main',
  node_type: 'stage',
  node_order,
  age_years: stage_key === 'childhood' ? 6 : stage_key === 'middle_school' ? 13 : 16,
  age_label,
  stage_key,
  milestone_name,
  stage_biography: '',
  future_status: 'complete',
  layout_json: {},
  life_state_snapshot_id: '',
  knowledge_state_snapshot_id: '',
  created_at: '',
  updated_at: '',
});

test('formats life node chat selection as readable branch and stage context', () => {
  const selection = buildLifeSelection(node('childhood', 0, '幼年', '基础性格形成'), branch);

  assert.equal(selection.nodeId, 'node_childhood');
  assert.equal(formatLifeSelectionLabel(selection), '主分支 · 幼年 / 基础性格形成 · age 6');
  assert.equal(nodeConversationKey(selection), 'life_node_conversation:tree_1:branch_main:node_childhood');
});

test('generation preview explains next target, context sources and overwrite risk', () => {
  const nodes = [
    node('childhood', 0, '幼年', '基础性格形成'),
    node('middle_school', 1, '中学', '兴趣与同伴关系变化'),
    node('high_school', 2, '高中', '方向选择压力'),
  ];

  const preview = buildGenerationPreview(nodes[1], branch, nodes, 'next');

  assert.deepEqual(preview.targetStages.map((stage) => stage.stageKey), ['high_school']);
  assert.equal(preview.futureNodeCount, 1);
  assert.equal(preview.requiresOverwriteConfirmation, true);
  assert.ok(preview.contextSources.includes('当前节点阶段小传'));
  assert.ok(preview.outputs.includes('下一阶段小传'));
});

test('generation preview can describe one-click generation to work', () => {
  const preview = buildGenerationPreview(
    node('middle_school', 1, '中学', '兴趣与同伴关系变化'),
    branch,
    [node('middle_school', 1, '中学', '兴趣与同伴关系变化')],
    'to_work',
  );

  assert.deepEqual(preview.targetStages.map((stage) => stage.stageKey), ['high_school', 'college', 'early_career']);
  assert.equal(preview.requiresOverwriteConfirmation, false);
});
