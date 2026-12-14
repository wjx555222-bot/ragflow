import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import ts from 'typescript';

const source = await readFile(new URL('../src/utils/retrievalMatch.ts', import.meta.url), 'utf8');
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ES2022, target: ts.ScriptTarget.ES2022 } }).outputText;
const { retrievalMatch } = await import('data:text/javascript;base64,' + Buffer.from(js).toString('base64'));

test('expected document uses its ID, keeps first rank and counts multiple chunks', () => {
  const sources = [
    { document_id: 'other', document_name: 'policy.pdf' },
    { document_id: 'expected', document_name: 'policy.pdf' },
    { document_id: 'expected', document_name: 'policy.pdf' },
  ];
  assert.deepEqual(retrievalMatch(sources, 'expected'), { firstRank: 2, matchingChunks: 2 });
  assert.deepEqual(retrievalMatch(sources, 'missing'), { firstRank: null, matchingChunks: 0 });
  assert.deepEqual(retrievalMatch([], 'expected'), { firstRank: null, matchingChunks: 0 });
});
