import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
async function authFetch(url: string, options: RequestInit) {
  const headers = new Headers(options.headers);
  const token = localStorage.getItem('token');
  if (token) headers.set('Authorization', `Bearer ${token}`);
  const response = await fetch(url, { ...options, headers });
  if (response.status === 401) { localStorage.removeItem('token'); window.location.href = '/login'; }
  return response;
}

type Protocol = 'openai' | 'anthropic' | 'gemini';
const protocols: Record<Protocol, { label: string; url: string }> = {
  openai: { label: '通用兼容接口（含国产服务商）', url: '' },
  anthropic: { label: 'Claude 原生接口', url: 'https://api.anthropic.com/v1' },
  gemini: { label: 'Gemini 原生接口', url: 'https://generativelanguage.googleapis.com/v1beta' },
};
type Connection = { protocol: Protocol; id: string; name: string; provider: string; base_url: string; model: string; key_mask: string; is_active: boolean };
type Draft = Omit<Connection, 'id' | 'key_mask'> & { api_key: string };
const empty: Draft = { protocol: 'openai', name: '', provider: '', base_url: '', model: '', api_key: '', is_active: true };
const presets = {
  openai: { label: 'OpenAI', protocol: 'openai', provider: 'OpenAI', base_url: 'https://api.openai.com/v1', model: 'gpt-4.1-mini' },
  claude: { label: 'Claude / Anthropic', protocol: 'anthropic', provider: 'Anthropic', base_url: 'https://api.anthropic.com/v1', model: 'claude-sonnet-4-6' },
  gemini: { label: 'Gemini / Google', protocol: 'gemini', provider: 'Google Gemini', base_url: 'https://generativelanguage.googleapis.com/v1beta', model: 'gemini-3.5-flash' },
  deepseek: { label: 'DeepSeek', protocol: 'openai', provider: 'DeepSeek', base_url: 'https://api.deepseek.com/v1', model: 'deepseek-flash' },
  qwen: { label: '阿里云百炼 / 通义千问', protocol: 'openai', provider: '阿里云百炼', base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1', model: 'qwen-plus' },
  glm: { label: '智谱 GLM', protocol: 'openai', provider: '智谱 GLM', base_url: 'https://open.bigmodel.cn/api/paas/v4', model: 'glm-5.3-flash' },
  kimi: { label: 'Kimi / Moonshot', protocol: 'openai', provider: 'Kimi', base_url: 'https://api.moonshot.ai/v1', model: 'kimi-k2.6' },
} as const;
function needsNewKey(draft: Draft, original?: Connection) {
  if (!original) return true;
  if (draft.protocol !== original.protocol) return true;
  return draft.base_url.replace(/\/$/, '') !== original.base_url.replace(/\/$/, '');
}
const inputClass = 'w-full rounded-lg border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-900 px-3 py-2 text-sm';
const buttonClass = 'rounded-lg border border-gray-300 dark:border-gray-600 px-3 py-2 text-sm disabled:opacity-40';

async function api<T>(path = '', method = 'GET', body?: unknown): Promise<T> {
  const response = await authFetch('/api/model-connections' + path, {
    method, headers: { 'Content-Type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (response.status === 204) return undefined as T;
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : '请求失败，请检查填写内容');
  return data;
}

export function ConnectionSelect({ value, onChange, disabled = false }: { value: string; onChange: (id: string) => void; disabled?: boolean }) {
  const [items, setItems] = useState<Connection[]>([]);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    let active = true;
    api<Connection[]>().then(rows => { if (active) setItems(rows); }).catch(e => { if (active) setError(e.message); }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);
  return <div className="space-y-2 text-sm">
    <label className="block">模型连接
      <select aria-label="模型连接" className={inputClass} value={value} disabled={disabled || loading || !!error} onChange={e => onChange(e.target.value)}>
        <option value="">使用个人默认连接（未设置时使用系统配置）</option>
        {value && !items.some(item => item.id === value) && <option value={value}>连接已删除或不可用，请重新选择</option>}
        {items.map(item => <option key={item.id} value={item.id} disabled={!item.is_active}>{item.name} · {item.model}{item.is_active ? '' : '（已停用）'}</option>)}
      </select>
    </label>
    {error && <p role="alert" className="text-red-600">{error}</p>}
    <Link to="/model-connections" className="text-blue-600">管理我的连接与密钥</Link>
  </div>;
}

export function BoundConnectionSelect({ scope, resourceId, disabled = false, onBusyChange }: { scope: string; resourceId: string; disabled?: boolean; onBusyChange?: (busy: boolean) => void }) {
  const [value, setValue] = useState('');
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState('');
  const path = `/selection/${scope}/${resourceId}`;
  useEffect(() => { onBusyChange?.(busy || !!error); }, [busy, error, onBusyChange]);
  useEffect(() => {
    let active = true;
    setBusy(true); setError(''); setValue('');
    api<{ connection_id: string | null }>(path).then(data => { if (active) setValue(data.connection_id || ''); })
      .catch(e => { if (active) setError(e.message); }).finally(() => { if (active) setBusy(false); });
    return () => { active = false; };
  }, [path]);
  async function save(id: string) {
    setBusy(true); setError('');
    try { await api(path, 'PUT', { connection_id: id || null }); setValue(id); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  return <div className="p-3 space-y-2"><ConnectionSelect value={value} onChange={save} disabled={busy || disabled} />
    {busy && <p role="status" className="text-xs">正在读取或保存连接选择…</p>}
    {error && <p role="alert" className="text-red-600 text-sm">{error}</p>}
  </div>;
}

export default function ModelConnectionsPage() {
  const [items, setItems] = useState<Connection[]>([]);
  const [defaultId, setDefaultId] = useState('');
  const [draft, setDraft] = useState<Draft>({ ...empty });
  const [editing, setEditing] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [models, setModels] = useState<string[]>([]);
  async function reload() {
    const [rows, selection] = await Promise.all([api<Connection[]>(), api<{ connection_id: string | null }>('/selection/default/me')]);
    setItems(rows); setDefaultId(selection.connection_id || '');
  }
  useEffect(() => { reload().catch(e => setError(e.message)); }, []);
  async function perform(action: () => Promise<void>) {
    setBusy(true); setError(''); setNotice('');
    try { await action(); } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  function edit(item: Connection) {
    setEditing(item.id); setDraft({ protocol: item.protocol, name: item.name, provider: item.provider, base_url: item.base_url, model: item.model, is_active: item.is_active, api_key: '' }); setModels([]); setNotice(''); setError('');
  }
  const original = items.find(item => item.id === editing);
  const selectedPreset = Object.entries(presets).find(([, item]) => item.protocol === draft.protocol && item.provider === draft.provider && item.base_url === draft.base_url)?.[0] || 'custom';
  return <div className="p-6 max-w-5xl mx-auto space-y-6 text-gray-900 dark:text-gray-100">
    <div><h1 className="text-2xl font-bold">我的模型连接</h1><p className="mt-2 text-sm text-gray-500">保存不同服务商或同一服务商的多组密钥，在任务中按需选择。可快速填写 OpenAI、Claude、Gemini、DeepSeek、阿里云百炼、智谱 GLM 和 Kimi，也可自行配置其他服务商。</p></div>
    {error && <div role="alert" className="p-3 rounded-lg bg-red-50 text-red-700">{error}</div>}
    {notice && <div role="status" className="p-3 rounded-lg bg-green-50 text-green-800">{notice}</div>}
    <section className="rounded-xl border border-gray-200 dark:border-gray-700 p-5 space-y-4">
      <h2 className="font-semibold">{editing ? '编辑连接' : '新增连接'}</h2>
      <form className="space-y-4" onSubmit={e => { e.preventDefault(); void perform(async () => {
        const saved = await api<Connection>(editing ? '/' + editing : '', editing ? 'PUT' : 'POST', draft);
        setDraft({ ...draft, api_key: '' }); setEditing(saved.id); await reload(); setNotice('已保存。可测试连接并在下方设为个人默认。');
      }); }}>
        <fieldset disabled={busy} className="grid md:grid-cols-2 gap-4">
          <label className="text-sm md:col-span-2">服务商快捷填写<select className={inputClass} value={selectedPreset} onChange={e => {
            const preset = presets[e.target.value as keyof typeof presets];
            if (preset) setDraft({ ...draft, protocol: preset.protocol as Protocol, provider: preset.provider, base_url: preset.base_url, model: preset.model, api_key: '' });
            else setDraft({ ...draft, protocol: 'openai', provider: '', base_url: '', model: '', api_key: '' });
            setModels([]);
          }}><option value="custom">自行填写 / 其他服务商</option>{Object.entries(presets).map(([id, item]) => <option key={id} value={id}>{item.label}</option>)}</select></label>
          <label className="text-sm md:col-span-2">接口类型<select className={inputClass} value={draft.protocol} onChange={e => {
            const protocol = e.target.value as Protocol;
            setDraft({ ...draft, protocol, base_url: protocols[protocol].url, api_key: '', model: '' }); setModels([]);
          }}>{Object.entries(protocols).map(([id, item]) => <option key={id} value={id}>{item.label}</option>)}</select></label>
          <label className="text-sm">连接名称<input className={inputClass} required maxLength={100} value={draft.name} onChange={e => setDraft({ ...draft, name: e.target.value })} placeholder="例如：工作账号 / 个人备用" /></label>
          <label className="text-sm">服务商名称<input className={inputClass} required maxLength={100} value={draft.provider} onChange={e => setDraft({ ...draft, provider: e.target.value })} placeholder="填写你的服务商或本地服务名称" /></label>
          <label className="text-sm md:col-span-2">API 地址<input className={inputClass} type="url" required maxLength={1000} value={draft.base_url} onChange={e => setDraft({ ...draft, base_url: e.target.value })} placeholder={protocols[draft.protocol].url || "填写服务商的兼容 API 根地址"} /></label>
          <label className="text-sm">模型名称<input className={inputClass} required maxLength={200} list="connection-models" value={draft.model} onChange={e => setDraft({ ...draft, model: e.target.value })} placeholder="填写该服务商的模型 ID" /><datalist id="connection-models">{models.map(model => <option key={model} value={model} />)}</datalist></label>
          <label className="text-sm">API 密钥<input className={inputClass} type="password" autoComplete="new-password" required={needsNewKey(draft, original)} maxLength={4096} value={draft.api_key} onChange={e => setDraft({ ...draft, api_key: e.target.value })} placeholder={editing && !needsNewKey(draft, original) ? '已保存；留空保留原密钥' : '填写此连接专用密钥'} /></label>
          <label className="text-sm flex gap-2 items-center"><input type="checkbox" checked={draft.is_active} onChange={e => setDraft({ ...draft, is_active: e.target.checked })} />启用此连接</label>
        </fieldset>
        <p className="text-xs text-gray-500">快捷填写只预填地址和示例模型，请以服务商账号实际开通的模型为准，并填写该平台的 API 密钥。密钥加密保存，不会显示原文。测试会向已保存的 API 地址发送简短请求，可能产生少量费用。本地地址需要管理员允许。切换接口类型或服务地址时须填写新密钥；保持原地址时留空会保留原值。</p>
        <div className="flex flex-wrap gap-2">
          <button className="btn-primary" disabled={busy}>保存连接</button>
          <button className={buttonClass} type="button" disabled={busy} onClick={() => { setEditing(null); setDraft({ ...empty }); setModels([]); }}>新建另一组</button>
          {editing && <button className={buttonClass} type="button" disabled={busy} onClick={() => void perform(async () => { const result = await api<{ models: string[] }>('/' + editing + '/models'); setModels(result.models); setNotice(result.models.length ? '模型列表已加载，可在模型名称输入框选择。' : '服务商未返回模型列表，请手动填写。'); })}>读取已保存连接的模型列表</button>}
        </div>
      </form>
    </section>
    <section className="space-y-3">
      <div className="flex flex-wrap items-center gap-3"><h2 className="font-semibold">已保存的连接</h2><button className={buttonClass} disabled={busy || !defaultId} onClick={() => void perform(async () => { await api('/selection/default/me', 'PUT', { connection_id: null }); await reload(); })}>清除个人默认，使用系统配置</button></div>
      {defaultId && !items.some(item => item.id === defaultId) && <p className="text-red-600">个人默认连接已删除，请重新选择或清除默认设置。</p>}
      {!items.length && <p className="text-sm text-gray-500">还没有连接，填写上方表单即可添加。</p>}
      {items.map(item => <article key={item.id} className="border border-gray-200 dark:border-gray-700 rounded-xl p-4 space-y-3">
        <div><h3 className="font-semibold">{item.name} {defaultId === item.id && '· 个人默认'} {!item.is_active && '· 已停用'}</h3><p className="text-sm text-gray-500 break-all">{item.provider} · {protocols[item.protocol]?.label || item.protocol} · {item.model} · {item.key_mask}<br />{item.base_url}</p></div>
        <div className="flex flex-wrap gap-2">
          <button className={buttonClass} disabled={busy} onClick={() => edit(item)}>编辑</button>
          <button className={buttonClass} disabled={busy || !item.is_active} onClick={() => void perform(async () => { await api('/' + item.id + '/test', 'POST'); setNotice(item.name + '：连接测试成功'); })}>测试连接</button>
          <button className={buttonClass} disabled={busy || !item.is_active || defaultId === item.id} onClick={() => void perform(async () => { await api('/selection/default/me', 'PUT', { connection_id: item.id }); await reload(); })}>设为个人默认</button>
          <button className={buttonClass} disabled={busy} onClick={() => void perform(async () => { await api('/' + item.id, 'PUT', { ...item, is_active: !item.is_active }); await reload(); })}>{item.is_active ? '停用' : '启用'}</button>
          <button className={buttonClass + ' text-red-600'} disabled={busy} onClick={() => { if (window.confirm('删除“' + item.name + '”？使用此连接的任务需要重新选择连接。')) void perform(async () => { await api('/' + item.id, 'DELETE'); if (editing === item.id) { setEditing(null); setDraft({ ...empty }); } await reload(); }); }}>删除</button>
        </div>
      </article>)}
    </section>
  </div>;
}

