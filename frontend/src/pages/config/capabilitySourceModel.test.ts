import assert from 'node:assert/strict';
import test from 'node:test';
import {
  canApplyCapabilitySource,
  consumeCapabilitySourceHandoff,
  formatCapabilityStatus,
  formatDownloadStatus,
  formatSourceKind,
  normalizeUiBranchRole,
  normalizeCapabilitySourceHandoff,
  writeCapabilitySourceHandoff,
} from './capabilitySourceModel';

test('capability source model protects the main branch and normalizes legacy simulation branches', () => {
  assert.equal(normalizeUiBranchRole('main'), 'main');
  assert.equal(normalizeUiBranchRole('simulation'), 'dream_simulation');
  assert.equal(normalizeUiBranchRole('dream_simulation'), 'dream_simulation');
  assert.equal(normalizeUiBranchRole('directed_growth'), 'directed_growth');

  assert.equal(canApplyCapabilitySource('main'), false);
  assert.equal(canApplyCapabilitySource('simulation'), true);
  assert.equal(canApplyCapabilitySource('dream_simulation'), true);
  assert.equal(canApplyCapabilitySource('directed_growth'), true);
});

test('capability source model formats status and source labels for the drawer', () => {
  assert.equal(formatDownloadStatus('metadata_only'), '仅元信息');
  assert.equal(formatDownloadStatus('full_text_downloaded'), '已下载全文');
  assert.equal(formatCapabilityStatus('ready'), '待一键应用');
  assert.equal(formatCapabilityStatus('applied'), '已应用');
  assert.equal(formatSourceKind('wiki'), '百科');
  assert.equal(formatSourceKind('model'), '模型');
});

test('capability source handoff stores one growth drawer target and consumes it once', () => {
  const store = new Map<string, string>();
  const storage = {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => {
      store.set(key, value);
    },
    removeItem: (key: string) => {
      store.delete(key);
    },
  };

  writeCapabilitySourceHandoff(storage, {
    versionId: 'v1_4',
    taskId: 'cap_task_1',
    treeId: 'tree_1',
    branchId: 'branch_1',
    nodeId: 'node_1',
    branchRole: 'dream_simulation',
    triggerText: '大学选择金融专业',
  });

  const first = consumeCapabilitySourceHandoff(storage);
  assert.equal(first?.versionId, 'v1_4');
  assert.equal(first?.taskId, 'cap_task_1');
  assert.equal(first?.branchRole, 'dream_simulation');
  assert.equal(first?.openPanel, true);
  assert.equal(consumeCapabilitySourceHandoff(storage), null);
});

test('capability source handoff rejects incomplete or main branch payloads', () => {
  assert.equal(normalizeCapabilitySourceHandoff({ versionId: 'v', taskId: 'x', branchRole: 'main' }), null);
  assert.equal(
    normalizeCapabilitySourceHandoff({
      taskId: 'x',
      treeId: 't',
      branchId: 'b',
      nodeId: 'n',
      branchRole: 'dream_simulation',
    }),
    null,
  );
  assert.equal(
    normalizeCapabilitySourceHandoff({
      versionId: 'v',
      taskId: 'x',
      treeId: 't',
      branchId: 'b',
      branchRole: 'dream_simulation',
    }),
    null,
  );
});
