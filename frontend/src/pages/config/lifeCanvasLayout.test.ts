import assert from 'node:assert/strict';
import test from 'node:test';
import { buildLifeCanvasLayout, buildOrthogonalWirePath, getConnectionPoint } from './lifeCanvasLayout';

test('places root branch in the main column and intervention branch to the side', () => {
  const layout = buildLifeCanvasLayout(
    [
      {
        branch_id: 'root',
        tree_id: 'tree',
        parent_branch_id: '',
        fork_node_id: '',
        branch_key: 'root',
        branch_name: 'Main Life',
        fork_reason: '',
        branch_depth: 0,
        branch_role: 'main',
        is_trainable: 1,
        status: 'active',
        created_at: '',
        updated_at: '',
      },
      {
        branch_id: 'music',
        tree_id: 'tree',
        parent_branch_id: 'root',
        fork_node_id: 'middle',
        branch_key: 'root_fork_1',
        branch_name: 'Music Branch',
        fork_reason: 'starts music practice',
        branch_depth: 1,
        branch_role: 'simulation',
        is_trainable: 0,
        status: 'needs_simulation',
        created_at: '1',
        updated_at: '',
      },
    ],
    [
      {
        node_id: 'child',
        tree_id: 'tree',
        branch_id: 'root',
        node_type: 'stage',
        node_order: 0,
        age_years: 6,
        age_label: 'childhood',
        stage_key: 'childhood',
        milestone_name: 'childhood',
        stage_biography: '',
        future_status: 'complete',
        layout_json: {},
        life_state_snapshot_id: '',
        knowledge_state_snapshot_id: '',
        created_at: '',
        updated_at: '',
      },
      {
        node_id: 'middle',
        tree_id: 'tree',
        branch_id: 'root',
        node_type: 'stage',
        node_order: 1,
        age_years: 13,
        age_label: 'middle school',
        stage_key: 'middle_school',
        milestone_name: 'middle school',
        stage_biography: '',
        future_status: 'complete',
        layout_json: {},
        life_state_snapshot_id: '',
        knowledge_state_snapshot_id: '',
        created_at: '',
        updated_at: '',
      },
      {
        node_id: 'music-middle',
        tree_id: 'tree',
        branch_id: 'music',
        node_type: 'intervention',
        node_order: 1,
        age_years: 13,
        age_label: 'middle school',
        stage_key: 'middle_school',
        milestone_name: 'music intervention',
        stage_biography: '',
        future_status: 'needs_simulation',
        layout_json: {},
        life_state_snapshot_id: '',
        knowledge_state_snapshot_id: '',
        created_at: '',
        updated_at: '',
      },
    ],
  );

  const middle = layout.nodes.find((node) => node.id === 'middle');
  const musicMiddle = layout.nodes.find((node) => node.id === 'music-middle');

  assert.equal(middle?.isMainBranch, true);
  assert.equal(musicMiddle?.isIntervention, true);
  assert.ok((musicMiddle?.x || 0) > (middle?.x || 0));
});

test('uses persisted node layout and marks only complete main work node as training node', () => {
  const layout = buildLifeCanvasLayout(
    [
      {
        branch_id: 'root',
        tree_id: 'tree',
        parent_branch_id: '',
        fork_node_id: '',
        branch_key: 'root',
        branch_name: 'Main Life',
        fork_reason: '',
        branch_depth: 0,
        branch_role: 'main',
        is_trainable: 1,
        status: 'active',
        created_at: '',
        updated_at: '',
      },
    ],
    [
      {
        node_id: 'middle',
        tree_id: 'tree',
        branch_id: 'root',
        node_type: 'stage',
        node_order: 1,
        age_years: 13,
        age_label: 'middle school',
        stage_key: 'middle_school',
        milestone_name: 'middle school',
        stage_biography: '',
        future_status: 'needs_simulation',
        layout_json: { x: 888, y: 321 },
        life_state_snapshot_id: '',
        knowledge_state_snapshot_id: '',
        created_at: '',
        updated_at: '',
      },
      {
        node_id: 'work',
        tree_id: 'tree',
        branch_id: 'root',
        node_type: 'stage',
        node_order: 4,
        age_years: 23,
        age_label: 'work',
        stage_key: 'early_career',
        milestone_name: 'work',
        stage_biography: '',
        future_status: 'complete',
        layout_json: {},
        life_state_snapshot_id: '',
        knowledge_state_snapshot_id: '',
        created_at: '',
        updated_at: '',
      },
    ],
  );

  assert.equal(layout.nodes.find((node) => node.id === 'middle')?.x, 888);
  assert.equal(layout.nodes.find((node) => node.id === 'middle')?.y, 321);
  assert.equal(layout.nodes.find((node) => node.id === 'middle')?.isCurrentTrainingNode, false);
  assert.equal(layout.nodes.find((node) => node.id === 'work')?.isCurrentTrainingNode, true);
});

test('routes vertical stage wires through bottom and top connection points', () => {
  const from = {
    id: 'from',
    branchId: 'root',
    x: 100,
    y: 80,
    width: 300,
    height: 76,
    isMainBranch: true,
    isIntervention: false,
    isCurrentTrainingNode: false,
    node: {} as never,
  };
  const to = { ...from, id: 'to', y: 260 };

  assert.deepEqual(getConnectionPoint(from, 'bottom'), { x: 250, y: 156 });
  assert.deepEqual(getConnectionPoint(to, 'top'), { x: 250, y: 260 });
  assert.equal(buildOrthogonalWirePath(from, to), 'M 250 156 L 250 260');
});

test('snaps subtly aligned vertical wires to a clean straight line', () => {
  const from = {
    id: 'from',
    branchId: 'root',
    x: 100,
    y: 80,
    width: 300,
    height: 76,
    isMainBranch: true,
    isIntervention: false,
    isCurrentTrainingNode: false,
    node: {} as never,
  };
  const to = { ...from, id: 'to', x: 106, y: 260 };

  assert.equal(buildOrthogonalWirePath(from, to), 'M 253 156 L 253 260');
});

test('keeps visibly offset vertical wires connected to node centers', () => {
  const from = {
    id: 'from',
    branchId: 'root',
    x: 100,
    y: 80,
    width: 300,
    height: 76,
    isMainBranch: true,
    isIntervention: false,
    isCurrentTrainingNode: false,
    node: {} as never,
  };
  const to = { ...from, id: 'to', x: 120, y: 260 };

  assert.equal(buildOrthogonalWirePath(from, to), 'M 250 156 L 250 208 L 270 208 L 270 260');
});

test('routes side fork wires through nearest horizontal connection points', () => {
  const from = {
    id: 'from',
    branchId: 'root',
    x: 100,
    y: 260,
    width: 300,
    height: 76,
    isMainBranch: true,
    isIntervention: false,
    isCurrentTrainingNode: false,
    node: {} as never,
  };
  const to = { ...from, id: 'to', x: 560, isMainBranch: false, isIntervention: true };

  assert.deepEqual(getConnectionPoint(from, 'right'), { x: 400, y: 298 });
  assert.deepEqual(getConnectionPoint(to, 'left'), { x: 560, y: 298 });
  assert.equal(buildOrthogonalWirePath(from, to), 'M 400 298 L 560 298');
});

test('snaps subtly aligned horizontal wires to a clean straight line', () => {
  const from = {
    id: 'from',
    branchId: 'root',
    x: 100,
    y: 260,
    width: 300,
    height: 76,
    isMainBranch: true,
    isIntervention: false,
    isCurrentTrainingNode: false,
    node: {} as never,
  };
  const to = { ...from, id: 'to', x: 560, y: 266, isMainBranch: false, isIntervention: true };

  assert.equal(buildOrthogonalWirePath(from, to), 'M 400 301 L 560 301');
});

test('keeps visibly offset horizontal wires connected to node centers', () => {
  const from = {
    id: 'from',
    branchId: 'root',
    x: 100,
    y: 260,
    width: 300,
    height: 76,
    isMainBranch: true,
    isIntervention: false,
    isCurrentTrainingNode: false,
    node: {} as never,
  };
  const to = { ...from, id: 'to', x: 560, y: 280, isMainBranch: false, isIntervention: true };

  assert.equal(buildOrthogonalWirePath(from, to), 'M 400 298 L 480 298 L 480 318 L 560 318');
});
