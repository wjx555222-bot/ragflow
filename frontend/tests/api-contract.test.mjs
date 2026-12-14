import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import ts from 'typescript';
const source = await readFile(new URL('../src/api/client.ts', import.meta.url), 'utf8');
const javascript = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ES2022 } }).outputText;
const api = await import('data:text/javascript;base64,' + Buffer.from(javascript).toString('base64'));
const storage = new Map();
globalThis.localStorage = { getItem: key => storage.get(key) ?? null, setItem: (key, value) => storage.set(key, value), removeItem: key => storage.delete(key) };
globalThis.window = { location: { href: '/login', protocol: 'http:', host: 'localhost' } };
function responses(queue) {
  globalThis.fetch = async (url, options = {}) => {
    const entry = queue.shift();
    assert.ok(entry, `Unexpected request: ${url}`);
    assert.equal(url, entry.url);
    if (entry.check) entry.check(options);
    return new Response(entry.status === 204 ? null : JSON.stringify(entry.body), { status: entry.status ?? 200 });
  };
  return () => assert.equal(queue.length, 0);
}
test('login maps access_token and failed login preserves error without redirect', async () => {
  const done = responses([
    { url: '/api/auth/login', body: { access_token: 'valid-token', user: { id: 'u' } }, check: o => assert.deepEqual(JSON.parse(o.body), { username: 'name', password: 'pw' }) },
    { url: '/api/auth/login', status: 401, body: { detail: 'Incorrect credentials' } },
  ]);
  const result = await api.authApi.login({ username: 'name', password: 'pw' });
  assert.equal(result.data.token, 'valid-token');
  window.location.href = '/login?next=editor';
  await assert.rejects(api.authApi.login({ username: 'name', password: 'wrong' }), /Incorrect credentials/);
  assert.equal(window.location.href, '/login?next=editor');
  done();
});
test('knowledge base, documents and stats map server response shapes', async () => {
  const done = responses([
    { url: '/api/knowledge_bases', body: { items: [{ id: 'kb', document_count: 1 }] } },
    { url: '/api/knowledge_bases/kb/documents', body: { items: [{ id: 'doc', chunks_count: 3, created_at: 'date' }] } },
    { url: '/api/stats', body: { knowledge_bases: 1, documents: 2, chunks: 3, conversations: 4 } },
    { url: '/api/knowledge_bases/kb', status: 204 },
  ]);
  assert.equal((await api.knowledgeBaseApi.list()).data[0].document_count, 1);
  assert.equal((await api.documentApi.listByKB('kb')).data[0].chunk_count, 3);
  assert.equal((await api.statsApi.getStats()).data.conversation_count, 4);
  assert.equal((await api.knowledgeBaseApi.delete('kb')).data, null);
  done();
});
test('conversation requests use top-level routes and decode message sources', async () => {
  const done = responses([
    { url: '/api/conversations?knowledge_base_id=kb', body: { items: [] } },
    { url: '/api/conversations', body: { id: 'c' }, check: o => assert.equal(JSON.parse(o.body).knowledge_base_id, 'kb') },
    { url: '/api/conversations/c', body: { messages: [{ id: 'm', sources: '[{"chunk_id":"x","document_name":"policy.txt","content":"evidence","score":0.8}]' }] } },
    { url: '/api/conversations/c', body: { title: 'Renamed' }, check: o => assert.equal(o.method, 'PATCH') },
  ]);
  assert.deepEqual((await api.conversationApi.list('kb')).data, []);
  assert.equal((await api.conversationApi.create('kb')).data.id, 'c');
  assert.equal((await api.conversationApi.getMessages('kb', 'c')).data[0].sources[0].chunk_id, 'x');
  assert.equal((await api.conversationApi.rename('c', 'Renamed')).data.title, 'Renamed');
  done();
});
test('evidence export uses the saved conversation report without starting a model request', async () => {
  const done = responses([{ url: '/api/conversations/c/export', body: {
    conversation_id: 'c', title: 'Report', export_text: 'Answer [1]\nSaved evidence',
  }, check: options => assert.equal(options.body, undefined) }]);
  assert.equal((await api.conversationApi.exportReport('c')).data.export_text,'Answer [1]\nSaved evidence');
  done();
});
test('batch upload retains partial failures and does not set multipart content type', async () => {
  const done = responses([{ url: '/api/knowledge_bases/kb/batch-upload', body: { uploaded: [{ id: 'd' }], errors: [{ filename: 'bad.exe', error: 'Unsupported' }], total: 2 }, check: o => assert.equal(o.headers['Content-Type'], undefined) }]);
  const { data } = await api.documentApi.batchUpload('kb', [new File(['text'], 'a.txt')]);
  assert.equal(data.uploaded.length, 1);
  assert.equal(data.errors.length, 1);
  done();
});

test('evidence checks only request model use when explicitly selected',async()=>{
  const original=globalThis.fetch;const sent=[];
  try{
    globalThis.fetch=async(url,options={})=>{sent.push({url,body:JSON.parse(options.body)});return Response.json({results:[]});};
    await api.evidenceApi.check('kb',{claims:[{claim:'C',quote:'Q'}]});
    await api.evidenceApi.check('kb',{claims:[{claim:'C',quote:'Q'}],allow_model_review:true});
    assert.equal(sent[0].url,'/api/knowledge_bases/kb/check-evidence');
    assert.equal(sent[0].body.allow_model_review,undefined);
    assert.equal(sent[1].body.allow_model_review,true);
    await api.evidenceApi.replace('kb','old','new');
    assert.deepEqual(sent[2].body,{previous_document_id:'old',current_document_id:'new'});
  }finally{globalThis.fetch=original;}
});
