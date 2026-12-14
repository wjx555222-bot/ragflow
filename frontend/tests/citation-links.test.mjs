import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import ts from 'typescript';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import ReactMarkdown from 'react-markdown';

const source = await readFile(new URL('../src/utils/citationLinks.ts', import.meta.url), 'utf8');
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ES2022, target: ts.ScriptTarget.ES2022 } }).outputText;
const { remarkCitationLinks } = await import('data:text/javascript;base64,' + Buffer.from(js).toString('base64'));
const render = (answer, sourceCount = 2, prefix = 'source-message') => renderToStaticMarkup(React.createElement(
  ReactMarkdown, { remarkPlugins: [[remarkCitationLinks, { sourceCount, prefix }]] }, answer));

test('actual markdown rendering links single and grouped citations to their own message', () => {
  const html = render('甲[1]，乙[1， 2]，无效[0, 3]。**依据[2]**');
  assert.equal((html.match(/href="#source-message-1"/g) ?? []).length, 2);
  assert.equal((html.match(/href="#source-message-2"/g) ?? []).length, 2);
  assert.ok(!html.includes('href="#source-message-0"'));
  assert.ok(!html.includes('href="#source-message-3"'));
  assert.ok(html.includes('[0, 3]'));
  assert.equal(html.replace(/<[^>]*>/g, ''), '甲[1]，乙[1， 2]，无效[0, 3]。依据[2]');
  assert.ok(render('另一个回答[1]', 1, 'source-another').includes('href="#source-another-1"'));
});

test('code and existing markdown links retain their original meaning', () => {
  const html = render('`array[1]`\n\n```python\nitems[2]\n```\n\n[已有链接[1]](https://example.com)\n\n原文[2]');
  assert.ok(html.includes('<code>array[1]</code>'));
  assert.ok(html.includes('items[2]'));
  assert.ok(html.includes('href="https://example.com"'));
  assert.equal((html.match(/href="#source-message-/g) ?? []).length, 1);
  assert.ok(html.includes('href="#source-message-2"'));
});

test('unavailable sources and unsafe anchor prefixes never create navigation links', () => {
  assert.ok(!render('没有原文[1]', 0).includes('<a'));
  assert.ok(!render('原文[1]', 2, 'javascript:bad').includes('<a'));
  assert.ok(!render('原文[1]', Number.NaN).includes('<a'));
});
