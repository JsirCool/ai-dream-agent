import assert from 'node:assert/strict';
import test from 'node:test';

import { resolveSelectedPackId } from './knowledgePackSelection.ts';

test('prefers the newly created pack when refreshing the knowledge pack list', () => {
  const packs = [
    { pack_id: 'pack_old' },
    { pack_id: 'pack_new' },
  ];

  const selected = resolveSelectedPackId(packs, 'pack_old', 'pack_new');

  assert.equal(selected, 'pack_new');
});
