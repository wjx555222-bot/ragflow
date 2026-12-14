import {useState} from 'react';
import {evidenceApi} from '@/api/client';
import type {SourceChunk} from '@/types';

export default function SourceAudit({source,kbId}:{source:SourceChunk;kbId:string}){
  const [claim,setClaim]=useState('');const [quote,setQuote]=useState(source.content.slice(0,1500));
  const [model,setModel]=useState(false);const [result,setResult]=useState<unknown>(null);const [busy,setBusy]=useState(false);
  return <details className="mt-2 text-xs border-t border-gray-200 dark:border-gray-700 pt-2"><summary className="cursor-pointer text-primary-600">来源状态、OCR 与结论核查</summary>
    <p className="mt-2">提取状态：{source.extraction_state??'旧记录未核实'}；来源是否仍为当前版本，须重新核对。</p>
    {source.extraction_warnings?.map((warning,index)=><p key={index} className="text-amber-700 dark:text-amber-300">{warning}</p>)}
    {source.table_first_row_context&&<p className="mt-1">表格首行上下文（未自动确认表头）：{source.table_first_row_context.text}</p>}
    <input aria-label="待核查结论" className="input-field w-full mt-2" value={claim} placeholder="粘贴需要核查的一句结论" maxLength={1500} onChange={e=>setClaim(e.target.value)}/>
    <textarea aria-label="核查原文引文" className="input-field w-full mt-2" rows={2} value={quote} maxLength={1500} onChange={e=>setQuote(e.target.value)}/>
    <label className="flex gap-2 items-center mt-2"><input type="checkbox" checked={model} onChange={e=>setModel(e.target.checked)}/>同时调用一次已选模型检查语义（会消耗服务商额度；意见仍需人工核对）</label>
    <button className="btn-secondary text-xs mt-2" disabled={busy||!claim.trim()||!quote.trim()} onClick={()=>{
      setBusy(true);evidenceApi.check(kbId,{claims:[{claim,quote,document_id:source.document_id,chunk_id:source.chunk_id}],allow_model_review:model})
        .then(setResult).catch(e=>setResult({error:e instanceof Error?e.message:String(e)})).finally(()=>setBusy(false));
    }}>{busy?'核查中…':'检查当前来源和结论'}</button>
    {result!==null&&<pre className="mt-2 whitespace-pre-wrap break-all">{JSON.stringify(result,null,2)}</pre>}
  </details>;
}
