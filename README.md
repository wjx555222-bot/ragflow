# RagFlow

Enterprise RAG (Retrieval-Augmented Generation) knowledge base platform. Upload documents, build knowledge bases, and chat with your data using AI powered by DeepSeek.

## Features

- **Document Processing** — Upload PDF, DOCX, Markdown, TXT, CSV files. Automatic parsing and intelligent chunking
- **Vector Search** — ChromaDB vector store with semantic similarity search
- **RAG Chat** — Ask questions about ready documents and inspect the retrieved excerpts alongside AI-generated answers
- Short follow-up questions such as “那它的费用呢？” carry the previous user question into retrieval; generation still answers the current question, with no extra model rewrite call.
- Document indexing, vector cleanup, and index rebuild use worker threads so long disk writes do not hold up unrelated web requests.
- Conversation exports keep citation numbers and PDF page or spreadsheet row locations for later review; cloning and merging retain those source locations.
- **Multi Knowledge Base** — Create and manage multiple isolated knowledge bases
- **Source Citations** — Answers request numbered references to original chunks; the page flags references to unavailable numbers, while users still need to compare each claim with the source text
- **JWT Authentication** — User registration/login with role-based access
- **Dark Mode** — Full light/dark theme support
- **Production Ready** — Logging, error handling, Docker Compose

## Tech Stack

| Layer | Technology |
|-------|-----------|
| Backend | Python + FastAPI + SQLAlchemy (async) + SQLite |
| Vector DB | ChromaDB |
| AI Engine | Saved model connection (LLM) + configurable local BGE embeddings |
| Frontend | React 18 + TypeScript + Tailwind CSS + Zustand |
| Auth | JWT + bcrypt |
| Deployment | Docker Compose |

## Architecture

```
┌─────────────┐     ┌──────────────┐     ┌─────────────┐
│   Frontend   │────▶│   FastAPI    │────▶│   SQLite    │
│  React + TS  │     │   Backend    │     │  (Metadata) │
└─────────────┘     └──────┬───────┘     └─────────────┘
                           │
                    ┌──────▼───────┐
                    │   ChromaDB   │
                    │ (Vectors)    │
                    └──────────────┘

Document Flow:
Upload → Parse (PDF/DOCX/MD/TXT) → RecursiveCharacterTextSplitter
→ Local BGE Embeddings → ChromaDB Store

Chat Flow:
User Question → Embed Query → Vector Search (top-K) → Context Assembly
→ DeepSeek LLM → Stream Response + Source Citations
```

## Quick Start

### Prerequisites

- Python 3.10+
- Node.js 18+
- A supported model provider API key for answers

### 1. Backend

```bash
cd backend
cp .env.example .env
# Set a unique SECRET_KEY in .env; the model key can be saved after login
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

### 2. Frontend

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173

Register or log in, open **Model Connections**, save a provider key, and select it as your default. The first document upload downloads the configured local embedding model if it is not cached; the example configuration uses `BAAI/bge-small-zh-v1.5` (512 dimensions). Keep the embedding model and dimension consistent for an existing knowledge base; changing either requires rebuilding its document index.

### 3. Docker

```bash
docker-compose up
```

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| POST | `/api/auth/register` | Register new user |
| POST | `/api/auth/login` | Login and get JWT |
| GET | `/api/auth/me` | Get current user |
| GET/POST | `/api/knowledge_bases` | List / Create knowledge bases |
| GET/PUT/DELETE | `/api/knowledge_bases/:id` | Get / Update / Delete KB |
| POST | `/api/knowledge_bases/:id/search-preview` | Owner-only retrieval preview with source snippets |
| GET/POST | `/api/knowledge_bases/:id/access-tokens` | List / issue read-only tokens for this KB |
| DELETE | `/api/knowledge_bases/:id/access-tokens/:token_id` | Revoke one KB token |
| POST | `/api/knowledge_bases/:id/search-agent` | Search this KB using its read-only token |
| GET | `/api/knowledge_bases/:id/stats` | KB statistics |
| POST | `/api/knowledge_bases/:id/upload` | Upload document (multipart) |
| GET | `/api/knowledge_bases/:id/documents` | List documents |
| DELETE | `/api/knowledge_bases/:id/documents/:doc_id` | Delete document |
| POST | `/api/knowledge_bases/:id/documents/:doc_id/reprocess` | Reprocess document |
| GET/POST | `/api/conversations` | List / Create conversations |
| DELETE | `/api/conversations/:id` | Delete conversation |
| POST | `/api/conversations/:id/chat` | Chat with KB (SSE stream) |
| GET | `/api/conversations/:id/export` | Export conversation |
| GET | `/api/health` | Health check |
| GET | `/api/stats` | Platform statistics |

KB access tokens are limited to one knowledge base, expire after 1–30 days, and can only call `search-agent`. Owners can issue and revoke them in the knowledge base's Documents page. The token value is returned once at creation; RagFlow stores only its hash. A normal login token cannot call `search-agent`, and a KB token cannot modify documents or search another knowledge base. The management endpoints require the knowledge base owner's login. Store the returned token in an encrypted connection store in any consuming app; do not put it in a workflow or tool definition. Token searches are capped at four concurrent requests per server process; callers receive HTTP 429 when all slots remain occupied for one second and HTTP 503 if a search exceeds 30 seconds. These limits protect the local service from overload, but are not a distributed rate quota across multiple server processes.

## Project Structure

```
ragflow/
├── backend/
│   ├── app/
│   │   ├── core/               # Config, database, auth, logging, middleware
│   │   ├── models/             # User, KnowledgeBase, Document, Chunk, Conversation
│   │   ├── schemas/            # Pydantic request/response validation
│   │   ├── services/           # Document processing, vector store, RAG engine
│   │   ├── routers/            # Auth, KB, documents, conversations
│   │   └── main.py             # FastAPI entry point
│   ├── requirements.txt
│   └── .env.example
├── frontend/
│   ├── src/
│   │   ├── api/                # API client with JWT
│   │   ├── components/         # Layout, Toast
│   │   ├── pages/              # Dashboard, KB, Documents, Chat
│   │   ├── stores/             # Auth store
│   │   └── types/              # TypeScript definitions
│   └── package.json
├── docker-compose.yml
└── README.md
```

## Supported File Types

| Format | Extension | Parser |
|--------|-----------|--------|
| PDF | `.pdf` | PyPDF2 |
| Word | `.docx` | python-docx |
| Markdown | `.md` | Built-in |
| Plain Text | `.txt` | Built-in |
| CSV | `.csv` | Built-in |

## Configuration

| Env Variable | Default | Description |
|-------------|---------|-------------|
| `DEEPSEEK_API_KEY` | - | Optional server fallback key; users can save a connection in the app |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com/v1` | DeepSeek API endpoint |
| `DEEPSEEK_MODEL` | `deepseek-flash` | Server fallback model name |
| `EMBEDDING_MODEL` | `BAAI/bge-small-zh-v1.5` in `.env.example` | Local document and query embedding model |
| `EMBEDDING_DIM` | `512` in `.env.example` | Embedding vector dimension |
| `CHUNK_SIZE` | `500` | Text chunk size for splitting |
| `CHUNK_OVERLAP` | `50` | Chunk overlap amount |
| `RETRIEVAL_TOP_K` | `5` | Number of chunks to retrieve |
| `RETRIEVAL_MIN_SIMILARITY` | `0.5` | Minimum cosine similarity for answer evidence; tune with your own relevant and unrelated queries |
| `MAX_UPLOAD_SIZE_MB` | `20` | Max file upload size |

## License

MIT
### 回答与原文核查

知识库回答中的有效来源编号可点击跳到该回答对应的原文卡片；组合编号如 `[1，2]` 可分别点击。卡片区分“已引用”和“仅检索到”，并保留文档位置及完整检索片段。编号存在不代表该片段支持模型的说法，仍需逐项核对。代码中的数组下标和已有 Markdown 链接保持原样；不存在的编号不会生成跳转。不同回答使用独立定位，不会跳到其他回答的同号来源。

实现沿用 [react-markdown 的语法树插件接口](https://github.com/remarkjs/react-markdown#plugins)，没有开启原始 HTML，也没有增加模型或检索调用。前端 14 项测试和正式构建通过，其中新增测试直接经过实际 Markdown 渲染验证分组编号、跨回答定位、代码和原链接保留及无效编号。

引用编号检查现在按 CommonMark 文本节点解析，排除已有链接（含引用式链接）、图片说明、行内代码、缩进代码以及不同长度的围栏代码，避免将网页编号或数组下标误报为来源。API、流式结束消息和历史记录继续共享同一检查；仅核对编号范围，不证明内容支持关系。依赖明确加入 markdown-it-py，解析依据见[官方文档](https://markdown-it-py.readthedocs.io/en/latest/using.html)。后端安全与检索相关 65 项通过。

知识库模型回答新增累计 50,000 字符上限，服务商未遵守输出 Token 上限时也停止消费，超限不会标为完成；保留已输出草稿并标记未完成。模型底层流与会话包装流在超限、异常、取消及完成时及时关闭，避免继续消费。后端完整 73 项通过，包括恰好达到上限的成功路径、超过上限即停止后续片段和即时关闭，以及原有部分回答保存、协议与检索回归。

对话页新增“导出核查报告”，可下载 Markdown，包含原回答、检索时保存的原文片段、PDF 页码或表格行号，以及引用编号检查。每份片段最多 4,000 字符，超出明确标记截断；保留未完成回答标记。原文围栏按内容选择更长的分隔符，避免文档里的 Markdown 围栏改变报告结构。导出不重新检索、不调用模型，不把编号范围有效视为内容支持已验证。2 项导出相关后端测试确认原位置、快照、截断、无效引用与跨账号拒绝；前端原 14 项、新增导出接口契约测试及正式构建通过。

引用解析增加最多 64 条、每条不超过 50,000 字符的进程内缓存，较长旧回答不进入缓存，不缓存解析树。缓存仅保存不可变编号集合，每次重新按本条回答的来源数量检查范围并创建独立结果，调用方修改结果不会污染其他请求。6 项引用、API/历史一致性与导出相关测试通过；缓存数量、旧长回答绕过缓存和不同来源数量均验证。没有据此宣称未经测量的响应时间收益。
