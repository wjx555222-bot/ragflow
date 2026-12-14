import { useEffect, useState } from 'react';
import { Copy, KeyRound, Loader2, Trash2 } from 'lucide-react';
import { knowledgeBaseApi } from '@/api/client';
import type { KnowledgeAccessToken } from '@/types';
import { useToastStore } from '@/components/Toast';

export default function KnowledgeAccessTokens({ kbId }: { kbId: string }) {
  const [tokens, setTokens] = useState<KnowledgeAccessToken[]>([]);
  const [name, setName] = useState('AgentFlow 只读连接');
  const [days, setDays] = useState(7);
  const [issued, setIssued] = useState<{ id: string; value: string } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const addToast = useToastStore(state => state.addToast);

  useEffect(() => {
    let active = true;
    setIssued(null);
    knowledgeBaseApi.listAccessTokens(kbId)
      .then(result => { if (active) setTokens(result.data); })
      .catch(() => { if (active) addToast('error', '加载只读访问令牌失败'); });
    return () => { active = false; };
  }, [kbId, addToast]);

  const create = async () => {
    if (!name.trim()) return;
    setBusy('create');
    try {
      const result = await knowledgeBaseApi.createAccessToken(kbId, name.trim(), days);
      setIssued({ id: result.data.id, value: result.data.token });
      setTokens(current => [result.data, ...current]);
      addToast('success', '只读令牌已创建，请立即复制保存');
    } catch (error) {
      addToast('error', error instanceof Error ? error.message : '创建失败');
    } finally {
      setBusy(null);
    }
  };

  const revoke = async (tokenId: string) => {
    setBusy(tokenId);
    try {
      await knowledgeBaseApi.revokeAccessToken(kbId, tokenId);
      setTokens(current => current.map(item => item.id === tokenId
        ? { ...item, revoked_at_epoch: Math.floor(Date.now() / 1000) } : item));
      if (issued?.id === tokenId) setIssued(null);
      addToast('success', '令牌已撤销');
    } catch (error) {
      addToast('error', error instanceof Error ? error.message : '撤销失败');
    } finally {
      setBusy(null);
    }
  };

  const copy = async () => {
    if (!issued) return;
    try {
      await navigator.clipboard.writeText(issued.value);
      addToast('success', '令牌已复制');
    } catch {
      addToast('error', '复制失败，请手动选择并复制令牌');
    }
  };

  return <section className="card p-5 mb-6">
    <div className="flex items-center gap-2 mb-2"><KeyRound className="w-4 h-4 text-primary-500" /><h2 className="font-semibold text-gray-900 dark:text-white">给 Agent 开放只读检索</h2></div>
    <p className="text-xs text-gray-500 mb-4">令牌仅能检索当前知识库，有效期最长 30 天，可随时撤销。令牌原文只显示一次，请勿放进聊天或公开的工具配置。</p>
    <div className="flex flex-col sm:flex-row gap-2">
      <input className="input-field flex-1" aria-label="连接名称" value={name} maxLength={100} onChange={event => setName(event.target.value)} placeholder="连接名称" />
      <select className="input-field sm:w-32" aria-label="有效期" value={days} onChange={event => setDays(Number(event.target.value))}>
        <option value={1}>1 天</option><option value={7}>7 天</option><option value={30}>30 天</option>
      </select>
      <button className="btn-primary" disabled={busy !== null || !name.trim()} onClick={() => void create()}>{busy === 'create' ? <Loader2 className="w-4 h-4 animate-spin" /> : <KeyRound className="w-4 h-4" />} 创建令牌</button>
    </div>
    {issued && <div className="mt-4 rounded-xl border border-amber-300 dark:border-amber-700 bg-amber-50 dark:bg-amber-900/20 p-3">
      <p className="text-xs font-medium text-amber-800 dark:text-amber-200 mb-2">请现在复制：关闭或离开此页面后无法再次查看原文。</p>
      <div className="flex gap-2"><input className="input-field flex-1 font-mono text-xs" readOnly value={issued.value} aria-label="新创建的只读令牌" onFocus={event => event.target.select()} /><button className="btn-secondary" onClick={() => void copy()}><Copy className="w-4 h-4" />复制</button></div>
    </div>}
    <div className="mt-4 space-y-2">{tokens.length === 0 ? <p className="text-xs text-gray-500">还没有只读令牌。</p> : tokens.map(item => {
      const inactive = item.revoked_at_epoch !== null || item.expires_at_epoch <= Date.now() / 1000;
      return <div key={item.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-gray-200 dark:border-gray-700 p-3 text-sm">
        <div><p className="font-medium text-gray-800 dark:text-gray-200">{item.name}</p><p className="text-xs text-gray-500">{inactive ? item.revoked_at_epoch ? '已撤销' : '已过期' : '有效'} · 到期 {new Date(item.expires_at_epoch * 1000).toLocaleString('zh-CN')}</p></div>
        {!inactive && <button className="text-xs text-red-600 disabled:opacity-50 flex items-center gap-1" disabled={busy !== null} onClick={() => void revoke(item.id)}>{busy === item.id ? <Loader2 className="w-3 h-3 animate-spin" /> : <Trash2 className="w-3 h-3" />}撤销</button>}
      </div>;
    })}</div>
  </section>;
}
