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
- Actual: `insert_content_list(content_list, file_path="unknown_document", split_by_character=None, split_by_character_only=False, doc_id=None, display_stats=None)`
- **CRITICAL: There is NO `images_dir` parameter!** Image paths must be absolute in the content_list items' `img_path` field
- This affects the entire data flow — images must be saved to local filesystem with absolute paths before calling insert_content_list

**Storage init/finalize not needed:**
- Plan shows manual `initialize_storages()` and `finalize_storages()` calls
- Actual: RAGAnything does this internally via lazy `_ensure_lightrag_initialized()` on first API call
- Only needed when using LightRAG directly (e.g., graph_service for reading graph data)

**RAGAnythingConfig exists:**
- Has fields: `working_dir`, `parser`, `parse_method`, `enable_image_processing`, `enable_table_processing`, `enable_equation_processing`, `context_window`, `context_mode`, etc.
- Not mentioned in plan at all

### 2. LightRAG API Mismatches

**Parameter names differ:**
- Plan: `get_knowledge_graph(label, depth, max_nodes)`
- Actual: `get_knowledge_graph(node_label, max_depth=3, max_nodes=None)`

**Entity types via `addon_params`:**
- Actual: `LightRAG(..., addon_params={"entity_types": [...], "language": "Chinese"})`
- Plan only mentions this briefly in Section 11

**`aquery()` uses `QueryParam` dataclass:**
- `QueryParam(mode, stream, top_k, conversation_history, include_references, ...)`
- Plan doesn't mention this

### 3. MinerU Router API Mismatches

**Missing sync endpoint:**
- Router has both `/tasks` (async) and `/file_parse` (sync/blocking)
- YOYO actually uses `/file_parse` (sync), not the async flow
- Plan only describes async flow

**Response structure not documented:**
- Results keyed by filename without extension
- `content_list` is a **JSON string** (needs `json.loads()`)
- Images are **base64-encoded** in JSON mode, not file paths
- Plan doesn't describe this at all

**Parameters are strings, not booleans:**
- `return_md="true"`, not `return_md=True` (multipart form data)

### 4. YOYO Architecture Differences

**Table name:** YOYO uses `jobs`, plan renames to `batches` (fine, but noted)

**Missing fields in `literature_metadata`:**
- YOYO has: `general_representation`, `original_file_format`, `original_file_local_url`, `institutional_repository_url`, `publication_url`, `identifier_isbn`, `identifier_patent`, `vector_db_url`, `knowledge_graph_url`, `es_index_url`, `data_hash`, `access_count`
- Plan drops most of these — intentional simplification or oversight?

**`processing_stage` is a 19-char bitmask** — each position "9" (has value) or "0" (empty) for 19 tracked fields. Plan doesn't explain this.

**Worker runs in-process** — as asyncio.Task during FastAPI lifespan, NOT a separate process/service. Plan's `worker.py` description is ambiguous.

**MinIO service is synchronous** — uses sync `minio` SDK, not async.

**Image handling pipeline** — YOYO has a dedicated `image_service.py` that:
1. Receives base64 images from MinerU response
2. Uploads to MinIO public images bucket
3. Creates Image DB records
4. Regex-replaces paths in Markdown with public MinIO URLs
Plan doesn't describe this pipeline.

### 5. Architecture Diagram Issues

**Misleading arrows:** `MinerU调用 → RAG-Anything → RAG-Anything` suggests direct flow. Actually: MinerU → storage → (user creates project later) → RAG-Anything reads from storage.

**Missing image pipeline:** No mention of how images flow from MinerU → MinIO → Markdown URL replacement → content_list img_path resolution.

## Research Findings
- RAG-Anything v1.3.0, LightRAG v1.4.16 from lightrag-hku package
- MinerU Router v3.1.11 with 2 GPU backends, max 6 concurrent requests
- YOYO worker processes 1 job at a time (prefetch_count=1), batch files processed in parallel bounded by server count

## Environment Findings (2026-05-18)

### Infrastructure Locations
| Component | Connection String | Notes |
|-----------|------------------|-------|
| PostgreSQL | localhost:5433, postgres/root | 192.168.199.200 IS localhost |
| MinIO | hydroenvmech.cn:5122, admin/adminpw123 | External domain, 8 existing buckets |
| RabbitMQ | localhost:5672, user/root | Password differs from plan (pw123!@#) |
| MinerU Router | 192.168.199.73:9501 | Different machine, 2 GPU servers |

### Key Discovery: psycopg2 Windows Bug
- psycopg2 throws `UnicodeDecodeError: 'utf-8' codec can't decode byte 0xd6` on Windows with Chinese locale
- Root cause: psycopg2's C extension doesn't handle Windows GBK locale properly
- Solution: Use asyncpg (which works perfectly) as the primary PostgreSQL driver
- This aligns with the project plan which already specifies `postgresql+asyncpg://`

### Package Versions (sci-mkg conda env)
- raganything: 1.3.0 (plan referenced 1.2.10 — newer is fine)
- lightrag-hku: 1.4.16
- torch: 2.12.0+cpu (sufficient for embedding/inference)
- fastapi: 0.136.1, sqlalchemy: 2.0.49, asyncpg: 0.31.0

## Technical Decisions
| Decision | Rationale |
|----------|-----------|
| Use Claude direct for all implementation | No existing skill covers FastAPI/RAG backend development |
| Use code-review-skill after milestones | Systematic quality checks at Phase boundaries |
| Use webapp-uat for frontend testing | Playwright-based UAT after Phase 3 |
| asyncpg over psycopg2 | psycopg2 has Windows encoding bug; plan already uses asyncpg |
| conda env `sci-mkg` with Python 3.12 | Isolated from system packages; matches plan Python version |
| RabbitMQ password = root | Verified from YOYO .env; plan's pw123!@# is wrong |

## Resources
- RAG-Anything source: f:\Sci-MKG\project\RAG-Anything\raganything\
- LightRAG source: f:\Sci-MKG\project\LightRAG\lightrag\
- MinerU Router API docs: f:\Sci-MKG\test\mineru_router\README.md
- YOYO backend: f:\YOYO\backend\app\ (models, services, routes, worker)
- Project plan: f:\Sci-MKG\docs\project-plan.md (2075 lines, 4 audits, 0 issues)
- Readiness report: f:\Sci-MKG\docs\project-readiness-report.md

---
*Updated 2026-05-18 after environment detection and infrastructure testing*
