import type {
  User,
  KnowledgeBase,
  KnowledgeAccessToken,
  Document,
  Conversation,
  Message,
  SourceChunk,
  KnowledgeIndexHealth,
  StatsResponse,
  ApiResponse,
  PaginatedResponse,
} from '@/types';

const API_BASE = '/api';

function apiError(data: unknown, fallback: string): string {
  if (!data || typeof data !== 'object') return fallback;
  const body = data as Record<string, unknown>;
  const detail = body.detail ?? body.message;
  if (typeof detail === 'string' && detail) return detail;
  if (Array.isArray(detail)) {
    const messages = detail.slice(0, 3).map((item: unknown) => {
      if (!item || typeof item !== 'object') return '';
      const issue = item as Record<string, unknown>;
      const field = Array.isArray(issue.loc) ? issue.loc.filter(part => !['body', 'query'].includes(String(part))).join('.') : '';
      return `${field ? `${field}：` : ''}${typeof issue.msg === 'string' ? issue.msg : '输入无效'}`;
    }).filter(Boolean);
    if (messages.length) return messages.join('；');
  }
  return fallback;
}

function parseMessageSources(value: unknown): SourceChunk[] {
  try {
    const parsed: unknown = typeof value === 'string' ? JSON.parse(value || '[]') : value;
    return Array.isArray(parsed) ? parsed.filter((item): item is SourceChunk =>
      item !== null && typeof item === 'object' &&
      typeof item.chunk_id === 'string' && typeof item.content === 'string'
    ) : [];
  } catch {
    return [];
  }
}

function getToken(): string | null {
  return localStorage.getItem('token');
}

async function rawRequest<T>(
  endpoint: string,
  options: RequestInit = {}
): Promise<T> {
  const token = getToken();
  const headers: Record<string, string> = {
    ...(options.headers as Record<string, string>),
  };

  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }

  if (!(options.body instanceof FormData)) {
    headers['Content-Type'] = 'application/json';
  }

  const response = await fetch(`${API_BASE}${endpoint}`, {
    ...options,
    headers,
  });

  if (response.status === 401 && !endpoint.startsWith('/auth/')) {
    localStorage.removeItem('token');
    localStorage.removeItem('user');
    window.location.href = '/login';
    throw new Error('未授权，请重新登录');
  }

  if (!response.ok) {
    const errorData = await response.json().catch(() => null);
    throw new Error(apiError(errorData, `请求失败 (${response.status})`));
  }

  return response.status === 204 ? null as T : response.json();
}

async function request<T>(endpoint: string, options: RequestInit = {}): Promise<ApiResponse<T>> {
  return { data: await rawRequest<T>(endpoint, options) };
}

async function authenticate(endpoint: string, data: object): Promise<ApiResponse<{ token: string; user: User }>> {
  const result = await rawRequest<{ access_token: string; user: User }>(endpoint, {
    method: 'POST', body: JSON.stringify(data),
  });
  return { data: { token: result.access_token, user: result.user } };
}

export const authApi = {
  register: (data: {
    username: string;
    email: string;
    password: string;
  }): Promise<ApiResponse<{ token: string; user: User }>> =>
    authenticate('/auth/register', data),

  login: (data: {
    username: string;
    password: string;
  }): Promise<ApiResponse<{ token: string; user: User }>> =>
    authenticate('/auth/login', data),
};

export const knowledgeBaseApi = {
  indexHealth: (id: string): Promise<ApiResponse<KnowledgeIndexHealth>> =>
    rawRequest<KnowledgeIndexHealth>(`/knowledge_bases/${id}/index-health`).then(data => ({ data })),
  list: (): Promise<ApiResponse<KnowledgeBase[]>> =>
    rawRequest<{ items: KnowledgeBase[] }>('/knowledge_bases').then(r => ({ data: r.items })),

  create: (data: {
    name: string;
    description?: string;
  }): Promise<ApiResponse<KnowledgeBase>> =>
    request('/knowledge_bases', {
      method: 'POST',
      body: JSON.stringify(data),
    }),

  get: (id: string): Promise<ApiResponse<KnowledgeBase>> =>
    request(`/knowledge_bases/${id}`),

  update: (
    id: string,
    data: { name?: string; description?: string }
  ): Promise<ApiResponse<KnowledgeBase>> =>
    request(`/knowledge_bases/${id}`, {
      method: 'PUT',
      body: JSON.stringify(data),
    }),

  delete: (id: string): Promise<ApiResponse<null>> =>
    request(`/knowledge_bases/${id}`, {
      method: 'DELETE',
    }),

  getStats: (id: string): Promise<ApiResponse<Pick<StatsResponse, 'document_count' | 'chunk_count' | 'conversation_count'>>> =>
    request(`/knowledge_bases/${id}/stats`),

  searchPreview: (id: string, query: string, topK: number = 5): Promise<ApiResponse<{ sources: SourceChunk[]; total: number; status: 'matched' | 'no_relevant_match' | 'no_indexed_chunks' | 'index_needs_rebuild' }>> =>
    request(`/knowledge_bases/${id}/search-preview`, {
      method: 'POST', body: JSON.stringify({ query, top_k: topK }),
    }),

  listAccessTokens: (id: string): Promise<ApiResponse<KnowledgeAccessToken[]>> =>
    rawRequest<{ items: KnowledgeAccessToken[] }>(`/knowledge_bases/${id}/access-tokens`)
      .then(result => ({ data: result.items })),

  createAccessToken: (id: string, name: string, expiresInDays: number): Promise<ApiResponse<KnowledgeAccessToken & { token: string }>> =>
    request(`/knowledge_bases/${id}/access-tokens`, {
      method: 'POST', body: JSON.stringify({ name, expires_in_days: expiresInDays }),
    }),

  revokeAccessToken: (id: string, tokenId: string): Promise<ApiResponse<null>> =>
    request(`/knowledge_bases/${id}/access-tokens/${tokenId}`, { method: 'DELETE' }),

  submitFeedback: (
    convId: string,
    msgId: string,
    data: { message_id: string; rating: string; comment: string }
  ): Promise<ApiResponse<null>> =>
    request(`/conversations/${convId}/messages/${msgId}/feedback`, {
      method: 'POST',
      body: JSON.stringify(data),
    }),

  cloneKB: (
    kbId: string,
    data?: { new_name?: string }
  ): Promise<ApiResponse<KnowledgeBase>> =>
    request(`/knowledge_bases/${kbId}/clone`, {
      method: 'POST',
      body: JSON.stringify(data || {}),
    }),

  mergeKB: (
    kbId: string,
    data: { source_ids: string[]; target_id: string }
  ): Promise<ApiResponse<KnowledgeBase>> =>
    request(`/knowledge_bases/${kbId}/merge`, {
      method: 'POST',
      body: JSON.stringify(data),
    }),

  rebuildIndex: (kbId: string): Promise<ApiResponse<null>> =>
    request(`/knowledge_bases/${kbId}/rebuild-index`, {
      method: 'POST',
    }),

  getChunks: (
    kbId: string,
    offset: number = 0,
    limit: number = 20,
    docId?: string
  ): Promise<PaginatedResponse<Record<string, unknown>>> => {
    let url = `/knowledge_bases/${kbId}/chunks?offset=${offset}&limit=${limit}`;
    if (docId) url += `&document_id=${docId}`;
    return rawRequest<{ chunks: Record<string, unknown>[]; total: number }>(url).then(r => ({
      data: r.chunks, total: r.total, page: Math.floor(offset / limit) + 1, page_size: limit,
    }));
  },
};

type DocumentDTO = Omit<Document, 'chunk_count' | 'updated_at'> & { chunks_count: number };
const toDocument = (value: DocumentDTO): Document => ({ ...value, chunk_count: value.chunks_count, updated_at: value.created_at });
async function documentRequest(endpoint: string, options: RequestInit = {}): Promise<ApiResponse<Document>> {
  return { data: toDocument(await rawRequest<DocumentDTO>(endpoint, options)) };
}

export const documentApi = {
  upload: (
    knowledgeBaseId: string,
    file: File
  ): Promise<ApiResponse<Document>> => {
    const formData = new FormData();
    formData.append('file', file);
    return documentRequest(`/knowledge_bases/${knowledgeBaseId}/documents`, {
      method: 'POST',
      body: formData,
    });
  },

  listByKB: (
    knowledgeBaseId: string
  ): Promise<ApiResponse<Document[]>> =>
    rawRequest<{ items: DocumentDTO[] }>(`/knowledge_bases/${knowledgeBaseId}/documents`).then(r => ({ data: r.items.map(toDocument) })),

  get: (
    knowledgeBaseId: string,
    documentId: string
  ): Promise<ApiResponse<Document>> =>
    documentRequest(`/knowledge_bases/${knowledgeBaseId}/documents/${documentId}`),

  delete: (
    knowledgeBaseId: string,
    documentId: string
  ): Promise<ApiResponse<null>> =>
    request(`/knowledge_bases/${knowledgeBaseId}/documents/${documentId}`, {
      method: 'DELETE',
    }),

  reprocess: (
    knowledgeBaseId: string,
    documentId: string
  ): Promise<ApiResponse<Document>> =>
    documentRequest(
      `/knowledge_bases/${knowledgeBaseId}/documents/${documentId}/reprocess`,
      { method: 'POST' }
    ),

  batchUpload: (
    knowledgeBaseId: string,
    files: File[]
  ): Promise<ApiResponse<{ uploaded: { id: string; filename: string }[]; errors: { filename: string; error: string }[]; total: number }>> => {
    const formData = new FormData();
    files.forEach((file) => formData.append('files', file));
    return request(`/knowledge_bases/${knowledgeBaseId}/batch-upload`, {
      method: 'POST',
      body: formData,
    });
  },
};

export const conversationApi = {
  exportReport: (id: string): Promise<ApiResponse<{ conversation_id: string; title: string; export_text: string }>> =>
    request(`/conversations/${id}/export`),
  rename: (id: string, title: string): Promise<ApiResponse<Conversation>> =>
    request(`/conversations/${id}`, { method: 'PATCH', body: JSON.stringify({ title }) }),
  list: (
    knowledgeBaseId: string
  ): Promise<ApiResponse<Conversation[]>> =>
    rawRequest<{ items: Conversation[] }>(`/conversations?knowledge_base_id=${encodeURIComponent(knowledgeBaseId)}`).then(r => ({ data: r.items })),

  create: (
    knowledgeBaseId: string,
    title?: string
  ): Promise<ApiResponse<Conversation>> =>
    request('/conversations', {
      method: 'POST',
      body: JSON.stringify({ knowledge_base_id: knowledgeBaseId, title: title || '新对话' }),
    }),

  get: (
    knowledgeBaseId: string,
    conversationId: string
  ): Promise<ApiResponse<Conversation>> =>
    request(
      `/conversations/${conversationId}`
    ),

  getMessages: (_knowledgeBaseId: string, conversationId: string): Promise<ApiResponse<Message[]>> =>
    rawRequest<{ messages: (Omit<Message, 'sources'> & { sources: string })[] }>(`/conversations/${conversationId}`)
      .then(r => ({ data: r.messages.map(m => ({ ...m, sources: parseMessageSources(m.sources) })) })),

  delete: (
    knowledgeBaseId: string,
    conversationId: string
  ): Promise<ApiResponse<null>> =>
    request(
      `/conversations/${conversationId}`,
      { method: 'DELETE' }
    ),

  chat: (
    knowledgeBaseId: string,
    conversationId: string,
    message: string,
    signal?: AbortSignal
  ): Promise<Response> => {
    const token = getToken();
    return fetch(
      `${API_BASE}/conversations/${conversationId}/chat`,
      {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: token ? `Bearer ${token}` : '',
        },
        body: JSON.stringify({ query: message }),
        signal,
      }
    );
  },
};

export const statsApi = {
  getStats: (): Promise<ApiResponse<StatsResponse>> =>
    rawRequest<{ knowledge_bases: number; documents: number; chunks: number; conversations: number }>('/stats').then(r => ({ data: { knowledge_base_count: r.knowledge_bases, document_count: r.documents, chunk_count: r.chunks, conversation_count: r.conversations } })),
};

export const evidenceApi = {
  check:(id:string,data:unknown)=>rawRequest(`/knowledge_bases/${id}/check-evidence`,{method:'POST',body:JSON.stringify(data)}),
  ocr:(id:string)=>rawRequest(`/knowledge_bases/${id}/ocr-runtime`),
  replace:(id:string,previous_document_id:string,current_document_id:string)=>rawRequest(`/knowledge_bases/${id}/document-replacement`,{method:'POST',body:JSON.stringify({previous_document_id,current_document_id})}),
  history:(id:string)=>rawRequest(`/knowledge_bases/${id}/document-revisions`),
  evaluate:(id:string,data:unknown)=>rawRequest(`/knowledge_bases/${id}/evaluate-retrieval`,{method:'POST',body:JSON.stringify(data)}),
};
