import {useState} from 'react';
import {evidenceApi} from '@/api/client';
import type {Document} from '@/types';

export default function EvidenceWorkbench({kbId,documents,onChange}:{kbId:string;documents:Document[];onChange:()=>void}) {
  const [previous,setPrevious]=useState('');const [current,setCurrent]=useState('');
  const [query,setQuery]=useState('');const [expected,setExpected]=useState('');const [text,setText]=useState('');
  const [empty,setEmpty]=useState(false);const [result,setResult]=useState<unknown>(null);const [busy,setBusy]=useState(false);
  async function act(job:()=>Promise<unknown>){setBusy(true);try{setResult(await job());}catch(e){setResult({error:e instanceof Error?e.message:String(e)});}finally{setBusy(false);}}
  return <details className="card p-4 mt-4 text-sm"><summary className="cursor-pointer font-medium">资料版本切换与检索验收</summary><button className="btn-secondary mt-2" disabled={busy} onClick={()=>void act(()=>evidenceApi.ocr(kbId))}>检查本地扫描件 OCR</button>
    <p className="my-2 text-xs text-gray-500">先上传并解析新资料，再明确切换。旧正文保留供追溯，默认检索排除历史版本；恢复历史资料也须指定它替换哪个当前版本。</p>
    <div className="flex gap-2 flex-wrap"><select aria-label="被替换资料" className="input-field flex-1" value={previous} onChange={e=>setPrevious(e.target.value)}><option value="">被替换的当前资料</option>{documents.filter(d=>d.status==='ready').map(d=><option key={d.id} value={d.id}>{d.filename}</option>)}</select>
      <select aria-label="生效资料" className="input-field flex-1" value={current} onChange={e=>setCurrent(e.target.value)}><option value="">新的生效资料或历史版本</option>{documents.filter(d=>['ready','superseded'].includes(d.status)).map(d=><option key={d.id} value={d.id}>{d.filename}{d.status==='superseded'?'（历史）':''}</option>)}</select>
      <button className="btn-secondary" disabled={busy||!previous||!current||previous===current} onClick={()=>void act(async()=>{const row=await evidenceApi.replace(kbId,previous,current);onChange();return row;})}>明确切换</button><button className="btn-secondary" disabled={busy} onClick={()=>void act(()=>evidenceApi.history(kbId))}>查看切换记录</button></div>
    <p className="mt-4 mb-2 text-xs text-gray-500">检索验收只检查来源和原文片段，不生成模型答案。无答案案例可检查系统是否返回了无关资料。</p>
    <div className="flex flex-wrap gap-2"><input aria-label="验收问题" className="input-field flex-1" placeholder="验收问题" value={query} onChange={e=>setQuery(e.target.value)}/><label className="flex gap-1 items-center text-xs"><input type="checkbox" checked={empty} onChange={e=>setEmpty(e.target.checked)}/>预期无答案</label></div>
    {!empty&&<div className="mt-2 flex gap-2"><select aria-label="预期来源" className="input-field flex-1" value={expected} onChange={e=>setExpected(e.target.value)}><option value="">预期来源（或填写原文片段）</option>{documents.filter(d=>d.status==='ready').map(d=><option value={d.id} key={d.id}>{d.filename}</option>)}</select><input aria-label="预期原文片段" className="input-field flex-1" placeholder="预期命中的原文片段" value={text} onChange={e=>setText(e.target.value)}/></div>}
    <button className="btn-secondary mt-2" disabled={busy||!query.trim()||(!empty&&!expected&&!text)} onClick={()=>void act(()=>evidenceApi.evaluate(kbId,{cases:[{query,expected_empty:empty,...(!empty&&expected?{expected_document_id:expected}:{}),...(!empty&&text?{expected_text:text}:{})}]}))}>运行检索验收</button>
    {result!==null&&<pre className="mt-3 max-h-64 overflow-y-auto text-xs whitespace-pre-wrap break-all">{JSON.stringify(result,null,2)}</pre>}
  </details>;
}
