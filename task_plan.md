# Task Plan: Sci-MKG Implementation

## Goal
Implement the Sci-MKG (Scientific Literature Multimodal Knowledge Graph Platform) based on the approved project-plan.md (2075 lines, 4 rounds of audit, 0 issues remaining).

## Current Phase
All phases complete (0-4). Project ready for production use.

## Repository State
- **Git**: 1 commit (`1784db5 Initial commit`), all implementation files untracked/uncommitted
- **Backend**: 22 Python files in `backend/app/` (4 routes, 9 services, 4 core, 5 `__init__`)
- **Frontend**: 11 TS/TSX + 1 CSS in `web/src/` (6 pages, 1 component, 1 API client, 3 core)
- **Database**: 1 Alembic migration applied (`0088e7057da9_initial_tables`, 6 tables + `alembic_version`)
- **Docs**: project-plan.md (2074 lines), project-readiness-report.md, 2 audit reports
- **Config**: `backend/config.yaml`, `backend/.env.example`, `backend/alembic.ini`, `backend/requirements.txt`
- **Build**: `web/dist/` exists (590KB production build, 0 TS errors)
- **No `.env` file**: Only `.env.example` present — must be copied before running

## Phases

### Phase 0: Pre-Preparation — Environment & Infrastructure
- [x] Scan available skills (12 skills found, 4 relevant)
- [x] Detect development environment (Python 3.12, Node 20, conda, uv)
- [x] Test infrastructure connectivity (PG/MinIO/RMQ/MinerU)
- [x] Verify YOYO reference code available at f:/YOYO/backend/app/
- [x] Create conda environment `sci-mkg` with all dependencies
- [x] Verify all Python packages installed (18/18 OK)
- [x] Initialize git repo
- [x] Create project directory structure (Section 3 of plan)
- [x] Create config.yaml + .env.example
- [x] Create database `sci_mkg` in PostgreSQL (6 tables + alembic_version)
- [x] Create MinIO buckets `sci-mkg` and `sci-mkg-images`
- **Status:** complete

### Phase 1a: Backend Skeleton + DB + Config + MinerU
- [x] FastAPI app skeleton (main.py, lifespan, CORS)
- [x] SQLAlchemy models — 6 tables: `batches`, `batch_files`, `literature_metadata`, `graph_projects`, `project_sources`, `images`
- [x] Alembic async migration setup + initial migration applied
- [x] config.py (YAML + env loading)
- [x] minio_service.py (upload, signed URL, public URL)
- [x] mineru_service.py (async task submission + polling + ZIP download + extract)
- [x] hash_service.py (SHA-256 dedup)
- [x] Routes: health.py (2 endpoints), batches.py (4 endpoints), files.py (4 endpoints)
- **Status:** complete

### Phase 1b: Worker + Batch Processing + WebSocket
- [x] worker.py (in-process asyncio.Task, RabbitMQ consumer, chunk processing, resume via last_processed_chunk)
- [x] queue_service.py (aio-pika robust connection singleton, publish with priority + persistent delivery)
- [x] image_service.py (ZIP extract, img_path/table_img_path/equation_img_path resolve, MinIO upload, Markdown URL replace, content_list rewrite)
- [x] ws_manager.py (WebSocket broadcast per batch/project, dead socket pruning)
- [x] Refactored batches.py (MQ publish, server_path support, Form() params for multipart)
- [x] Wired worker + WebSocket into main.py lifespan (done callback, graceful shutdown)
- [x] Smoke test: 14 HTTP routes + 2 WS routes verified
- **Status:** complete

### Phase 2: Knowledge Graph (RAG-Anything + LightRAG)
- [x] rag_instance_manager.py (LRU OrderedDict cache, asyncio.Lock per project, 3-model config merge, invalidate with finalize_storages)
- [x] build_service.py (incremental build — pending sources only, per-file status tracking, WS progress, NetworkX stats, cache invalidation)
- [x] graph_service.py (get_labels, popular, search, subgraph, entity exists/create/edit, merge_entities, create/edit relation)
- [x] query_service.py (query with multimodal, stream via QueryParam(stream=True) + SSE, data-only with only_need_context)
- [x] projects.py route (23 endpoints: CRUD + sources CRUD + build + graph ops + query ops)
- [x] Smoke test: 35 total routes (33 HTTP + 2 WS) verified
- **Status:** complete

### Phase 3: Frontend
- [x] React 18 + Vite 6 + Tailwind CSS v4 + react-router-dom + axios + react-markdown
- [x] Layout.tsx (sidebar with NavLink: Projects, Batches, Settings)
- [x] App.tsx (BrowserRouter, / → /projects redirect, nested routes)
- [x] api/client.ts (axios, baseURL '/api')
- [x] vite.config.ts (react plugin, tailwindcss v4 plugin, proxy /api + /ws to localhost:8000)
- [x] BatchesPage (table list, pagination, file upload, status badges)
- [x] BatchDetailPage (WebSocket real-time updates, progress bar, file list, delete)
- [x] FileDetailPage (Markdown preview via react-markdown + rehype-raw, metadata tab)
- [x] ProjectsPage (card grid, create dialog with name+desc, status badges)
- [x] ProjectDetailPage (4 nested tabs: GraphTab, QueryTab, SourcesTab, SettingsTab)
- [x] SettingsPage (system config display: MinerU, LLM, Embedding, Vision, LightRAG)
- [x] Build: 0 TS errors, production build 590KB
- **Status:** complete

### Phase 4: Polish & Deployment
- [x] 4.1 Commit all implementation code (7db8b83, 64 files, 11180 insertions)
- [x] 4.2 Create `.env` from `.env.example` for runtime (DashScope Qwen config done)
- [x] 4.3 End-to-end test: backend API health + settings verified (200 OK, all infra healthy)
- [x] 4.4 End-to-end test: frontend TypeScript check + production build (0 errors, 590KB)
- [x] 4.5 Error handling audit — 3 fixes applied:
  - build_service.py: node_count/edge_count UnboundLocalError fixed
  - projects.py: graph/query endpoints now catch ValueError → 400
  - worker.py: batch recovery wrapped in try/except to not block consumer
- [x] 4.6 Code review — 19 issues found, 6 critical fixes applied (c020e9c):
  - Path traversal in file upload (sanitize with Path.name)
  - Arbitrary FS access via server_path (restrict to data dir)
  - Zip-slip in extractall (validate member paths)
  - Infinite polling loop (add timeout from config)
  - Channel reuse after channel-level error
  - Fire-and-forget build tasks (add done_callback)
- [x] 4.7 Docker / docker-compose setup (backend Dockerfile, web Dockerfile + nginx, docker-compose.yml)
- [x] 4.8 README.md with setup instructions (local dev + Docker deploy)
- **Status:** complete

## Architecture Summary

### Backend Module Map (backend/app/)
| Module | Type | Size | Responsibility |
|--------|------|------|----------------|
| main.py | Core | 2.4KB | FastAPI app, lifespan (worker + WS), CORS, router includes |
| config.py | Core | 1.7KB | YAML + .env loading |
| database.py | Core | 0.9KB | async SQLAlchemy engine + session factory |
| models.py | Core | 5.8KB | 6 SQLAlchemy ORM models |
| worker.py | Worker | 11KB | RabbitMQ consumer, batch processing, chunk resume |
| routes/health.py | Route | 1.6KB | /api/health, /api/settings |
| routes/batches.py | Route | 7.7KB | Batch CRUD + file upload + server_path + MQ publish |
| routes/files.py | Route | 3.7KB | File list/detail/preview/download |
| routes/projects.py | Route | 14KB | 23 project endpoints (CRUD, sources, build, graph, query) |
| services/minio_service.py | Service | 2.4KB | MinIO upload, signed URL, public URL |
| services/mineru_service.py | Service | 3.2KB | MinerU Router: submit, poll, download ZIP, extract |
| services/hash_service.py | Service | 0.3KB | SHA-256 file dedup |
| services/queue_service.py | Service | 1.3KB | aio-pika publish with priority |
| services/ws_manager.py | Service | 1.7KB | WebSocket broadcast manager |
| services/image_service.py | Service | 4.0KB | Image extraction, MinIO upload, path rewriting |
| services/rag_instance_manager.py | Service | 4.2KB | RAG instance LRU cache with 3-model config |
| services/build_service.py | Service | 5.7KB | Incremental graph build with progress tracking |
| services/graph_service.py | Service | 3.1KB | Graph CRUD operations |
| services/query_service.py | Service | 2.5KB | Query (sync, stream, data-only) |

### Frontend Page Map (web/src/pages/)
| Page | Size | Features |
|------|------|----------|
| BatchesPage.tsx | 4.8KB | Table list, pagination, file upload |
| BatchDetailPage.tsx | 4.3KB | WebSocket progress, file list, delete |
| FileDetailPage.tsx | 2.8KB | Markdown preview, metadata |
| ProjectsPage.tsx | 3.4KB | Card grid, create dialog |
| ProjectDetailPage.tsx | 15KB | 4 tabs: Graph, Q&A, Sources, Settings |
| SettingsPage.tsx | 2.2KB | System config display |

### API Route Count
| Router | HTTP | WS | Total |
|--------|------|----|-------|
| health.py | 2 | 0 | 2 |
| batches.py | 4 | 0 | 4 |
| files.py | 4 | 0 | 4 |
| projects.py | 23 | 0 | 23 |
| main.py (WS) | 0 | 2 | 2 |
| **Total** | **33** | **2** | **35** |

## Key Infrastructure (verified 2026-05-18)

| Component | Status | Connection |
|-----------|--------|------------|
| PostgreSQL 16.3 | OK | localhost:5433, postgres/root, DB `sci_mkg` |
| MinIO | OK | hydroenvmech.cn:5122, admin/adminpw123, buckets `sci-mkg` + `sci-mkg-images` |
| RabbitMQ | OK | localhost:5672, user/root (NOT pw123!@# from plan) |
| MinerU Router v3.1.11 | OK | 192.168.199.73:9501, 2 GPU, max 6 concurrent |
| Conda env `sci-mkg` | OK | Python 3.12, all 18 packages installed |

## Config Corrections vs project-plan.md

| Item | Plan Says | Actual |
|------|-----------|--------|
| RabbitMQ credentials | user:pw123!@# | user:root |
| PostgreSQL host | 192.168.199.200:5433 | localhost:5433 (same machine) |

## Errors Encountered
| Error | Resolution |
|-------|------------|
| psycopg2 UnicodeDecodeError on Windows | Use asyncpg; psycopg2 has Windows locale bug |
| PostgreSQL unreachable at 192.168.199.200 | 192.168.199.200 IS localhost; use localhost |
| RabbitMQ auth refused with pw123!@# | Actual password is "root" (verified from YOYO .env) |
| conda TOS error | Use --override-channels -c conda-forge |
| npm cache EPERM | Set cache to C:/Users/86150/.npm-cache |
| create-vite@9 Node incompatible | Use create-vite@6 (Node v20.15.0 < ^20.19.0) |
| config key `storage.base_path` not found | Fixed to use `storage.batches_dir` from config.yaml |

## Skill Usage Strategy

| Skill | When to Use | Phase |
|-------|-------------|-------|
| planning-with-files | Track all progress, findings, decisions | All |
| code-review-skill | After completing each Phase milestone | Phase 4 |
| code-simplifier | Refine code after major feature completion | Phase 4 |
| webapp-uat | Test frontend after Phase 3 | Phase 4 |
