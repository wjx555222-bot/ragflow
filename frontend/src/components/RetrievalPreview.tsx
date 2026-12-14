import SourceAudit from './SourceAudit';
import { useEffect, useRef, useState } from 'react';
import { Download, Loader2, Search } from 'lucide-react';
import { knowledgeBaseApi } from '@/api/client';
import { useToastStore } from '@/components/Toast';
import { sourceLocation } from '@/utils/sourceLocation';
import { retrievalMatch } from '@/utils/retrievalMatch';
import type { Document, SourceChunk, KnowledgeIndexHealth } from '@/types';

type Result = {
  query: string; topK: number; elapsedMs: number; checkedAt: string;
  sources: SourceChunk[];
  status: 'matched' | 'no_relevant_match' | 'no_indexed_chunks' | 'index_needs_rebuild';
};

export default function RetrievalPreview({ kbId, documents }: { kbId: string; documents: Document[] }) {
  const [query, setQuery] = useState('');
  const [topK, setTopK] = useState(5);
  const [expectedId, setExpectedId] = useState('');
  const [result, setResult] = useState<Result | null>(null);
  const [busy, setBusy] = useState(false);
  const [health, setHealth] = useState<KnowledgeIndexHealth | null>(null);
  const [checking, setChecking] = useState(false);
  const healthGeneration = useRef(0);
  const generation = useRef(0);
  const addToast = useToastStore(s => s.addToast);
  useEffect(() => {
    generation.current++;
    healthGeneration.current++;
    setHealth(null); setChecking(false);
    setQuery(''); setExpectedId(''); setResult(null); setBusy(false);
    return () => { generation.current++; healthGeneration.current++; };
  }, [kbId]);
  const readyDocuments = documents.filter(doc => doc.status === 'ready');
  const expected = readyDocuments.find(doc => doc.id === expectedId);
  const match = result && expected ? retrievalMatch(result.sources, expected.id) : null;

  async function checkIndex() {
    if (checking) return;
    const ticket = ++healthGeneration.current;
    setChecking(true);
    try {
      const response = await knowledgeBaseApi.indexHealth(kbId);
      if (ticket === healthGeneration.current) setHealth(response.data);
    } catch (error) {
      if (ticket === healthGeneration.current) addToast('error', error instanceof Error ? error.message : '索引检查失败');
    } finally { if (ticket === healthGeneration.current) setChecking(false); }
  }

  async function search() {
    if (!query.trim() || busy) return;
    const ticket = ++generation.current;
    const started = performance.now();
    const question = query.trim();
    setBusy(true); setResult(null);
    try {
      const response = await knowledgeBaseApi.searchPreview(kbId, question, topK);
      if (ticket !== generation.current) return;
      setResult({ query: question, topK, elapsedMs: Math.round(performance.now() - started),
        checkedAt: new Date().toISOString(), sources: response.data.sources, status: response.data.status });
    } catch (error) {
      if (ticket === generation.current) addToast('error', error instanceof Error ? error.message : '检索验收失败');
    } finally {
      if (ticket === generation.current) setBusy(false);
    }
  }

  function download() {
    if (!result) return;
    const report = { knowledge_base_id: kbId, ...result, index_health: health,
      expected_document: expected ? { id: expected.id, name: expected.filename } : null,
      document_match: match, scope: '仅检查返回片段是否来自指定文档；不验证片段能否回答问题或回答是否正确。' };
    const url = URL.createObjectURL(new Blob([JSON.stringify(report, null, 2)], { type: 'application/json' }));
    const link = document.createElement('a');
    link.href = url; link.download = `ragflow-retrieval-${Date.now()}.json`; link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return <section className="card p-5 mb-6">
    <div className="flex items-center gap-2 mb-2"><Search className="w-4 h-4 text-primary-500" /><h2 className="font-semibold text-gray-900 dark:text-white">检索验收</h2></div>
    <p className="text-xs text-gray-500 mb-3">输入真实问题，检查是否找到预期文档。此操作不会调用对话模型；索引存在时会生成查询向量并检索索引。</p>
    <div className="mb-3 space-y-2">
      <button type="button" className="text-xs text-primary-600 disabled:opacity-50" disabled={checking} onClick={() => void checkIndex()}>{checking ? '检查中…' : '检查索引数量（不调用模型）'}</button>
      {health && <div className={`rounded-lg p-3 text-xs ${health.status === 'counts_match' ? 'bg-gray-50 dark:bg-gray-800 text-gray-600 dark:text-gray-300' : 'bg-amber-50 dark:bg-amber-900/20 text-amber-800 dark:text-amber-300'}`}>
        <p>已就绪片段 {health.ready_chunks} 个 · 活动索引向量 {health.vectors} 个 · {new Date(health.checked_at).toLocaleString()}</p>
        <p className="mt-1">{health.status === 'processing' ? `还有 ${health.processing_documents} 个文档正在处理，请完成后再检查。` : health.status === 'counts_mismatch' ? '数量暂不一致；请等待文档处理结束后复查，仍不一致可使用重建索引。' : '数量一致。此检查不核对每个片段的身份、内容和版本，也不验证答案。'}</p>
      </div>}
    </div>
    <form className="space-y-3" onSubmit={event => { event.preventDefault(); void search(); }}>
      <div className="flex flex-col sm:flex-row gap-2">
        <input aria-label="检索问题" className="input-field flex-1" value={query} disabled={busy} maxLength={1000}
          onChange={event => { setQuery(event.target.value); setResult(null); }} placeholder="例如：退款到账需要多久？" />
        <button className="btn-primary" disabled={busy || !query.trim()} type="submit">{busy ? <Loader2 className="w-4 h-4 animate-spin" /> : <Search className="w-4 h-4" />} 查看命中片段</button>
      </div>
      <div className="flex flex-wrap items-end gap-3">
        <label className="text-xs text-gray-500">最多返回片段
          <select className="input-field mt-1" value={topK} disabled={busy} onChange={event => { setTopK(Number(event.target.value)); setResult(null); }}>
            {[3, 5, 10].map(count => <option key={count} value={count}>{count} 个</option>)}
          </select>
        </label>
        <label className="text-xs text-gray-500 flex-1 min-w-40">预期命中文档（可选）
          <select className="input-field mt-1 w-full" value={expected?.id || ''} disabled={busy} onChange={event => setExpectedId(event.target.value)}>
            <option value="">只看原文片段</option>
            {readyDocuments.map(doc => <option key={doc.id} value={doc.id}>{doc.filename} · {doc.id.slice(0, 8)}</option>)}
          </select>
        </label>
      </div>
    </form>
    {result && <div className="mt-4 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs text-gray-500">找到 {result.sources.length} 个达到相关性门槛的片段 · 本次请求耗时 {(result.elapsedMs / 1000).toFixed(2)} 秒</p>
        <button className="btn-ghost text-xs" onClick={download}><Download className="w-4 h-4" /> 导出本次验收</button>
      </div>
      {match && <p className={`text-sm ${match.firstRank ? 'text-emerald-700 dark:text-emerald-300' : 'text-amber-700 dark:text-amber-300'}`}>
        {match.firstRank ? `已命中预期文档，首个片段排第 ${match.firstRank} 位，共 ${match.matchingChunks} 个片段。` : '本次未命中预期文档，请核对问题、文档内容与索引。'}
      </p>}
      <p className="text-xs text-gray-500">命中文档和相似度都不代表答案正确，请核对原文是否真正回答了问题。</p>
      {result.sources.length === 0 && <p className="text-sm text-amber-700 dark:text-amber-300">{result.status === 'no_indexed_chunks' ? '还没有处理完成的可检索片段，请先上传文档或检查处理状态。' : result.status === 'index_needs_rebuild' ? '文档片段已保存，但向量索引为空；请重建索引后重试。' : '本次没有达到相关性门槛的片段，请换一种问法或核对文档内容。'}</p>}
      {result.sources.map((source, index) => <div key={source.chunk_id} className="rounded-xl border border-gray-200 dark:border-gray-700 p-3">
        <SourceAudit source={source} kbId={kbId} /><p className="text-xs font-semibold text-gray-800 dark:text-gray-200">[{index + 1}] {source.document_name}{sourceLocation(source)} <span className="font-normal text-gray-500">· 向量相似度 {source.score.toFixed(2)}</span></p>
        {!!source.matched_identifiers?.length && <p className="text-xs text-primary-600">原文编号命中：{source.matched_identifiers.join('、')}（优先排序，未修改相似度）</p>}
        {source.retrieval_method === 'identifier' && <p className="text-xs text-gray-500">通过全文片段编号索引找到，并核对向量相似度门槛。</p>}
        {source.retrieval_method === 'keyword' && <p className="text-xs text-gray-500">通过关键词补检找到，并核对向量相似度门槛。</p>}
        {source.retrieval_method === 'hybrid' && <p className="text-xs text-gray-500">向量与关键词共同命中，使用排名融合；相似度仍为原始向量分数。</p>}
        <p className="text-xs text-gray-500 mt-1 whitespace-pre-wrap break-words">{source.content.slice(0, 240)}{source.content.length > 240 ? '…' : ''}</p>
        {source.content.length > 240 && <details className="text-xs text-primary-600 mt-2"><summary className="cursor-pointer">展开完整片段</summary><p className="mt-2 text-gray-600 dark:text-gray-300 whitespace-pre-wrap break-words">{source.content}</p></details>}
      </div>)}
    </div>}
  </section>;
}
