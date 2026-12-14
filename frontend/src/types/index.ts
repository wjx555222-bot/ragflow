export interface User {
  id: string;
  username: string;
  email: string;
  created_at: string;
}

export interface KnowledgeBase {
  id: string;
  name: string;
  description: string;
  document_count: number;
  chunk_count: number;
  created_at: string;
  updated_at: string;
}

export interface KnowledgeAccessToken {
  id: string;
  name: string;
  knowledge_base_id: string;
  expires_at_epoch: number;
  revoked_at_epoch: number | null;
  created_at: string;
}

export interface Document {
  id: string;
  knowledge_base_id: string;
  filename: string;
  file_size: number;
  file_type: string;
  status: 'processing' | 'ready' | 'error' | 'superseded';
  extraction_state?: string;
  extraction_warnings?: string[];
  chunk_count: number;
  error_message?: string;
  created_at: string;
  updated_at: string;
}

export interface DocumentChunk {
  id: string;
  document_id: string;
  content: string;
  metadata: Record<string, unknown>;
  embedding?: number[];
  chunk_index: number;
  created_at: string;
}

export interface Conversation {
  id: string;
  knowledge_base_id: string;
  title: string;
  message_count: number;
  created_at: string;
  updated_at: string;
}

export interface Message {
  id: string;
  conversation_id: string;
  role: 'user' | 'assistant';
  content: string;
  sources?: SourceChunk[];
  citation_check?: CitationCheck | null;
  created_at: string;
}

export interface KnowledgeIndexHealth {
  ready_chunks: number; vectors: number; processing_documents: number;
  status: 'processing' | 'counts_match' | 'counts_mismatch'; checked_at: string; scope: string;
}

export interface SourceChunk {
  extraction_state?: string;
  extraction_warnings?: string[];
  table_first_row_context?: {text:string;row:number};
  chunk_id: string;
  document_id: string;
  document_name: string;
  content: string;
  score: number;
  matched_identifiers?: string[];
  retrieval_method?: 'semantic' | 'identifier' | 'keyword' | 'hybrid';
  page_number?: number | null;
  sheet_name?: string | null;
  row_start?: number | null;
  row_end?: number | null;
}

export interface ChatChunk {
  type: 'token' | 'source' | 'done' | 'error' | 'tool_call';
  content?: string;
  sources?: SourceChunk[];
  citation_check?: CitationCheck | null;
  tool_name?: string;
  tool_input?: Record<string, unknown>;
  tool_output?: string;
  error?: string;
}

export interface CitationCheck {
  status: 'invalid_numbers' | 'numbers_in_range' | 'no_citations';
  cited_numbers: number[];
  invalid_numbers: number[];
  source_count: number;
  claim_support_verified: false;
}

export interface StatsResponse {
  knowledge_base_count: number;
  document_count: number;
  chunk_count: number;
  conversation_count: number;
}

export interface ApiResponse<T> {
  data: T;
  message?: string;
}

export interface PaginatedResponse<T> {
  data: T[];
  total: number;
  page: number;
  page_size: number;
}
