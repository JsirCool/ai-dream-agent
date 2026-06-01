import assert from 'node:assert/strict';
import test from 'node:test';
import {
  canApplyCapabilitySource,
  formatCapabilityStatus,
  formatDownloadStatus,
  formatSourceKind,
  normalizeUiBranchRole,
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
