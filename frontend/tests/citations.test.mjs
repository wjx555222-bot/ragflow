import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import ts from 'typescript';

const source = await readFile(new URL('../src/utils/citations.ts', import.meta.url), 'utf8');
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ES2022, target: ts.ScriptTarget.ES2022 } }).outputText;
const { citationNumbers, invalidCitationNumbers } = await import('data:text/javascript;base64,' + Buffer.from(js).toString('base64'));

test('single and grouped source references reveal unavailable numbers', () => {
  assert.deepEqual(citationNumbers('依据[1][2]及[2, 3]和[1，4]'), [1, 2, 3, 4]);
  assert.deepEqual(invalidCitationNumbers('依据[1, 3]及[0]和[9999]', 2), [0, 3, 9999]);
  assert.deepEqual(invalidCitationNumbers('答案[1]，另有说明[2]', 2), []);
  assert.deepEqual(citationNumbers('没有来源标记的答案'), []);
});

test('code examples and nonnumeric brackets are not source references', () => {
  const answer = '示例 `array[99]`\n```python\nitems[42]\n```\n正文[1]，[说明]';
  assert.deepEqual(citationNumbers(answer), [1]);
  assert.deepEqual(invalidCitationNumbers(answer, 1), []);
});
