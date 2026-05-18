# Findings & Decisions

## Current Plan Summary
Sci-MKG is a full-stack platform with two core features:
1. **Batch PDF processing** — upload PDFs, parse via MinerU Router to Markdown + images + content_list
2. **Knowledge graph projects** — build multimodal KGs using RAG-Anything, visualize with Sigma.js, support multimodal Q&A

## Key Discrepancies Found (2026-05-17)

### 1. RAG-Anything API Mismatches

**Initialization pattern wrong:**
- Plan shows: manually create `LightRAG` instance, pass to `RAGAnything(lightrag=...)`
- Actual recommended: pass `llm_model_func`, `vision_model_func`, `embedding_func` directly; RAGAnything creates LightRAG internally via `lightrag_kwargs`
- Both paths work, but the simpler one (no manual LightRAG) should be the default

**`insert_content_list` signature wrong:**
- Plan shows: `rag.insert_content_list(content_list=..., images_dir=...)`
- Actual: `insert_content_list(content_list, file_path="unknown_document", ...)`
- **CRITICAL: There is NO `images_dir` parameter!** Image paths must be absolute in the content_list items' `img_path` field
- This affects the entire data flow — images must be saved to local filesystem with absolute paths before calling insert_content_list

**Storage init/finalize not needed:**
- RAGAnything does this internally via lazy `_ensure_lightrag_initialized()` on first API call
- Only needed when using LightRAG directly (e.g., graph_service for reading graph data)

### 2. LightRAG API Mismatches

**Parameter names differ:**
- Plan: `get_knowledge_graph(label, depth, max_nodes)`
- Actual: `get_knowledge_graph(node_label, max_depth=3, max_nodes=None)`

**Entity types via `addon_params`:**
- Actual: `LightRAG(..., addon_params={"entity_types": [...], "language": "Chinese"})`

**`aquery()` uses `QueryParam` dataclass:**
- `QueryParam(mode, stream, top_k, conversation_history, include_references, ...)`

### 3. MinerU Router API Mismatches

**Missing sync endpoint:**
- Router has both `/tasks` (async) and `/file_parse` (sync/blocking)
- YOYO uses `/file_parse` (sync); plan only describes async flow

**Response structure:**
- Results keyed by filename without extension
- `content_list` is a JSON string (needs `json.loads()`)
- Images are base64-encoded in JSON mode
- Parameters are strings: `return_md="true"` not `True`

### 4. YOYO Architecture Differences

- Table name `jobs` → `batches` (intentional rename)
- Worker runs in-process as asyncio.Task (NOT separate process)
- MinIO service is synchronous (sync `minio` SDK)
- Image pipeline: base64 from MinerU → MinIO public bucket → regex-replace URLs in Markdown

### 5. MinerU 2.0 Field Name Changes
- `img_caption` → `image_caption`
- `img_footnote` → `image_footnote`
- Three image path fields: `img_path`, `table_img_path`, `equation_img_path`

## Implementation Decisions (2026-05-18)

| Decision | Rationale |
|----------|-----------|
| asyncpg over psycopg2 | psycopg2 has Windows GBK locale encoding bug |
| conda env `sci-mkg` Python 3.12 | Isolated from system; matches plan |
| RabbitMQ password = `root` | Verified from YOYO .env; plan's `pw123!@#` is wrong |
| Claude direct for all coding | No existing skill covers FastAPI/RAG backend |
| create-vite@6 not @9 | Node v20.15.0 < create-vite@9 requirement (^20.19.0) |
| Tailwind CSS v4 | Uses `@tailwindcss/vite` plugin, no PostCSS config needed |
| Form() not Query() for batch upload | FastAPI multipart/form-data requires Form() parameters |
| UUID object names in MinIO | Avoid naming conflicts across batches |
| In-process worker (asyncio.Task) | Same as YOYO; simpler than separate process |
| LRU cache for RAG instances | Avoid re-creating RAGAnything per request; OrderedDict with max size |

## Infrastructure (verified 2026-05-18)

| Component | Connection | Notes |
|-----------|-----------|-------|
| PostgreSQL 16.3 | localhost:5433, postgres/root | 192.168.199.200 IS localhost |
| MinIO | hydroenvmech.cn:5122, admin/adminpw123 | External domain, 8 existing buckets |
| RabbitMQ | localhost:5672, user/root | Password differs from plan |
| MinerU Router v3.1.11 | 192.168.199.73:9501 | Different machine, 2 GPU, max 6 concurrent |

## Package Versions (sci-mkg conda env)
- raganything: 1.3.0 (plan referenced 1.2.10)
- lightrag-hku: 1.4.16
- torch: 2.12.0+cpu
- fastapi: 0.136.1, sqlalchemy: 2.0.49, asyncpg: 0.31.0

## Resources
| Resource | Location |
|----------|----------|
| RAG-Anything source | f:\Sci-MKG\project\RAG-Anything\raganything\ |
| LightRAG source | f:\Sci-MKG\project\LightRAG\lightrag\ |
| MinerU Router API docs | f:\Sci-MKG\test\mineru_router\README.md |
| YOYO backend reference | f:\YOYO\backend\app\ |
| Project plan | f:\Sci-MKG\docs\project-plan.md (2074 lines) |
| Readiness report | f:\Sci-MKG\docs\project-readiness-report.md |
| Audit reports | f:\Sci-MKG\docs\audit-report.md, audit-report-r3.md |

---
*Updated 2026-05-18 — consolidated after all 4 phases complete*
