# Progress Log

## Session: 2026-05-17 — Planning & Audit

### Phase 1: Review & Identify Issues — complete
### Phase 2 (first pass): MinerU pipeline + DB redesign — complete

### Phase 2 (round 2): 8 design issues — complete
- Async + ZIP, dynamic concurrency, no single-file mode, object keys, cross-bucket dedup

### Phase 2 (round 3): 5 more design issues — complete

| # | Issue | Resolution |
|---|-------|-----------|
| 1 | content_list img_path is relative in MinerU output | Confirmed: RAG-Anything does NOT auto-resolve. Our post-processing is required. |
| 2 | Need batch_files many-to-many table | Added `batch_files` table (batch_id, file_id, status). Removed `batch_id` FK from literature_metadata. |
| 3 | Use object_name not URL/key | Renamed all `*_object_key` → `*_object_name` throughout plan. |
| 4 | Priority: no preemption | Added: prefetch_count=1, no interruption mid-batch, priority only affects queue ordering. |
| 5 | Task resumption | Added `last_processed_chunk` field, `paused` status, startup recovery logic. |

### Phase 2 (rounds 4-7): Additional design refinements — complete
- RAG-Anything path handling alignment (3 image path fields, MinerU 2.0 field name changes)
- Incremental build design (LightRAG built-in dedup via `doc_status.filter_keys()`)
- 10 design issues fixed (batch expansion, RAG instance caching, naming conflicts, deletion cascades, streaming Q&A)
- User requirements: 3-model independent URL config, custom schema, project-level API endpoints

### Phase 2 (rounds 8-11): Full audit — complete
- 29 cumulative fixes, 0 remaining, 20 cross-checks all passed
- Output: `docs/project-readiness-report.md` — conclusion: ready for development

---

## Session: 2026-05-18 — Implementation

### Phase 0: Pre-Preparation — complete
- Skill scan: 12 skills found, 4 relevant (planning-with-files, code-review, code-simplifier, webapp-uat)
- Environment: Windows 10 (MINGW64), Python 3.12, Node v20.15.0, conda 25.11.1
- Infrastructure verified: PG localhost:5433, MinIO hydroenvmech.cn:5122, RMQ localhost:5672, MinerU 192.168.199.73:9501
- RabbitMQ password corrected: `root` (not `pw123!@#` from plan)
- Conda env `sci-mkg` created: 18 core packages installed (raganything 1.3.0, lightrag-hku 1.4.16, torch 2.12.0, fastapi 0.136.1)
- Git repo initialized, .gitignore created
- Project directory structure created, config.yaml + .env.example written
- Database `sci_mkg` created, MinIO buckets created programmatically

### Phase 1a: Backend Skeleton — complete
- config.py (YAML + env), database.py (async engine), models.py (6 ORM tables)
- main.py (FastAPI app, lifespan, CORS)
- Services: minio_service.py, hash_service.py, mineru_service.py
- Routes: health.py (2), batches.py (4), files.py (4) — 10 HTTP endpoints
- Alembic async migration setup + initial migration applied (6 tables created)

### Phase 1b: Worker + Batch Processing — complete
- queue_service.py (aio-pika publish with priority)
- ws_manager.py (WebSocket broadcast per batch/project)
- image_service.py (ZIP extract, 3 img path fields resolve, MinIO upload, Markdown URL replace)
- worker.py (in-process asyncio.Task, RabbitMQ consumer, chunk processing with resume)
- Refactored batches.py (MQ publish, server_path support, Form() for multipart)
- Wired worker + WebSocket into main.py lifespan
- Smoke test: 14 HTTP + 2 WS routes verified

### Phase 2: Knowledge Graph — complete
- rag_instance_manager.py (LRU cache, asyncio.Lock, 3-model config merge, invalidate)
- build_service.py (incremental build, per-file status, WS progress, NetworkX stats)
- graph_service.py (labels, popular, search, subgraph, entity/relation CRUD, merge)
- query_service.py (sync query, SSE stream, data-only)
- projects.py route (23 endpoints: CRUD + sources + build + graph + query)
- Smoke test: 35 total routes (33 HTTP + 2 WS) verified

### Phase 3: Frontend — complete
- React 18 + Vite 6 + Tailwind CSS v4 setup
- Layout.tsx (sidebar navigation), App.tsx (routing)
- BatchesPage (table + upload) + BatchDetailPage (WS progress, file list, delete)
- FileDetailPage (Markdown preview via react-markdown + rehype-raw)
- ProjectsPage (card grid + create dialog) + ProjectDetailPage (4 tabs: graph/query/sources/settings)
- SettingsPage (system config display)
- 0 TypeScript errors, production build 590KB

### Implementation Errors & Fixes
| Error | Fix |
|-------|-----|
| psycopg2 Windows encoding bug | Use asyncpg |
| PG unreachable at 192.168.199.200 | Use localhost (same machine) |
| RMQ auth failed with pw123!@# | Password is "root" |
| conda TOS error | --override-channels -c conda-forge |
| npm cache EPERM | npm config set cache "C:/Users/86150/.npm-cache" |
| create-vite@9 Node incompatible | Use create-vite@6 |
| config key `storage.base_path` | Fixed to `storage.batches_dir` |

---

## Summary

All 4 phases (0-3) complete in 1 session.

**Backend**: 22 Python files, 33 HTTP + 2 WS routes, 6 DB tables, Alembic migration
**Frontend**: 11 TS/TSX files, 6 pages, Tailwind UI, WebSocket integration, Markdown preview
**Not yet committed**: Only 1 git commit (plan docs). All implementation code is untracked.

## 5-Question Reboot Check
| Question | Answer |
|----------|--------|
| Where am I? | All phases complete (0-3), code untracked in git |
| Where am I going? | Phase 4 (polish, testing, deployment) — awaiting user direction |
| What's the goal? | Sci-MKG: batch PDF processing + multimodal knowledge graph platform |
| What have I learned? | PG/RMQ on localhost; RMQ pw=root; psycopg2 Windows bug; RAG-Anything needs absolute img_path; create-vite@6 for Node 20.15 |
| What have I done? | Full backend (FastAPI + worker + RAG services) + full frontend (React + Tailwind) |
