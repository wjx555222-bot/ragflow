import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import ts from 'typescript';
const source = await readFile(new URL('../src/api/stream.ts', import.meta.url), 'utf8');
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ES2022, target: ts.ScriptTarget.ES2022 } }).outputText;
const { consumeEvents } = await import('data:text/javascript;base64,' + Buffer.from(js).toString('base64'));
function response(text) {
  const bytes = new TextEncoder().encode(text);
  return new Response(new ReadableStream({ start(c) { for (const byte of bytes) c.enqueue(new Uint8Array([byte])); c.close(); } }));
}
test('split UTF-8 and CRLF frames retain text and one completion', async () => {
  const events = [];
  await consumeEvents(response('data: {"type":"text","content":"中文"}\r\n\r\ndata: {"type":"done","message_id":"saved"}\r\n\r\ndata: [DONE]\r\n\r\n'), e => events.push(e));
  assert.equal(events[0].content, '中文');
  assert.equal(events[1].message_id, 'saved');
  assert.equal(events.length, 2);
});
test('premature EOF is an error rather than successful empty answer', async () => {
  await assert.rejects(consumeEvents(response('data: {"type":"text","content":"partial"}\n\n'), () => {}), /未完成/);
});
test('error events cannot be swallowed as JSON errors', async () => {
  await assert.rejects(consumeEvents(response('data: {"type":"error","content":"provider failed"}\n\n'), () => {}), /provider failed/);
});

test('retrieval service errors reach the UI without starting an answer', async () => {
  const events = [];
  const unavailable = Response.json({ detail: '知识库检索组件未就绪' }, { status: 503 });
  await assert.rejects(consumeEvents(unavailable, event => events.push(event)), /组件未就绪/);
  assert.deepEqual(events, []);
});
