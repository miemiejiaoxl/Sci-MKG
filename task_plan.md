# Task Plan: Sci-MKG Implementation

## Goal
Implement the Sci-MKG (Scientific Literature Multimodal Knowledge Graph Platform) based on the approved project-plan.md (2075 lines, 4 rounds of audit, 0 issues remaining).

## Current Phase
Phase 0 — Pre-Preparation (Environment & Infrastructure)

## Phases

### Phase 0: Pre-Preparation — Environment & Infrastructure
- [x] Scan available skills (12 skills found, 4 relevant)
- [x] Detect development environment (Python 3.12, Node 20, conda, uv)
- [x] Test infrastructure connectivity (PG/MinIO/RMQ/MinerU)
- [x] Verify YOYO reference code available at f:/YOYO/backend/app/
- [x] Create conda environment `sci-mkg` with all dependencies
- [x] Verify all Python packages installed (18/18 OK)
- [ ] Initialize git repo
- [ ] Create project directory structure (Section 3 of plan)
- [ ] Create config.yaml + .env + .env.example
- [ ] Create database `sci_mkg` in PostgreSQL
- [ ] Create MinIO buckets `sci-mkg` and `sci-mkg-images`
- **Status:** in_progress

### Phase 1a: Backend Skeleton + DB + Config + MinerU
- [ ] FastAPI app skeleton (main.py, lifespan, CORS)
- [ ] SQLAlchemy models (6 tables from Section 4)
- [ ] Alembic migration setup
- [ ] config.py (YAML + env loading)
- [ ] minio_service.py (upload, signed URL, public URL)
- [ ] mineru_service.py (async task submission + polling)
- [ ] hash_service.py (SHA-256 dedup)
- [ ] Basic CRUD routes for batches and files
- **Status:** pending

### Phase 1b: Worker + Batch Processing + WebSocket
- [ ] worker.py (in-process asyncio.Task, RabbitMQ consumer)
- [ ] batch_service.py (file receive, save, MQ publish)
- [ ] image_service.py (ZIP extract, img_path resolve, MinIO upload, Markdown URL replace)
- [ ] ws_manager.py (WebSocket broadcast per batch/project)
- [ ] End-to-end test: upload PDF → MinerU → process → metadata
- **Status:** pending

### Phase 2: Knowledge Graph (RAG-Anything + LightRAG)
- [ ] rag_instance_manager.py (LRU cache + asyncio.Lock)
- [ ] build_service.py (incremental graph build from project_sources)
- [ ] graph_service.py (labels, subgraph, entity/relation CRUD)
- [ ] query_service.py (query, stream, data — 3 endpoints)
- [ ] Project management routes (CRUD + sources + build trigger)
- **Status:** pending

### Phase 3: Frontend
- [ ] React/Vite project setup
- [ ] Batch management pages (upload, progress, file list)
- [ ] Project detail pages (graph viz, Q&A, data sources, settings)
- [ ] WebSocket integration for real-time progress
- **Status:** pending

## Skill Usage Strategy

| Skill | When to Use | Phase |
|-------|-------------|-------|
| **planning-with-files** (active) | Track all progress, findings, decisions | All |
| **code-review-skill** | After completing each Phase milestone | 1a, 1b, 2, 3 |
| **code-simplifier** | Refine code after major feature completion | 1a, 1b, 2 |
| **webapp-uat** | Test frontend after Phase 3 | 3 |
| **Claude (direct)** | All implementation coding | All |

Skills NOT used: mineru-ai (CLI tool, not Router API), pptx, openfoam, cdem, paper-finder, doi-finder, fastmcp-builder

## Key Infrastructure Status (2026-05-18)

| Component | Status | Details |
|-----------|--------|---------|
| PostgreSQL | ✅ OK | localhost:5433, password=root, sci_mkg DB not yet created |
| MinIO | ✅ OK | hydroenvmech.cn:5122, admin/adminpw123, buckets not yet created |
| RabbitMQ | ✅ OK | localhost:5672, user/root (differs from plan's pw123!@#) |
| MinerU Router | ✅ OK | 192.168.199.73:9501, v3.1.11, 2 GPUs healthy, max 6 concurrent |
| Conda env | ✅ OK | sci-mkg, Python 3.12, all 18 packages installed |
| YOYO ref | ✅ OK | f:/YOYO/backend/app/ (models, services, routes, worker) |

## Config Corrections Needed in project-plan.md

| Item | Plan Says | Actual |
|------|-----------|--------|
| PostgreSQL host | 192.168.199.200:5433 | localhost:5433 (same machine, 192.168.199.200 is local IP) |
| PostgreSQL password | root | root ✓ |
| RabbitMQ credentials | user:pw123!@# | user:root |
| MinIO endpoint | hydroenvmech.cn:5122 | hydroenvmech.cn:5122 ✓ |
| MinIO credentials | admin/adminpw123 | admin/adminpw123 ✓ |

## Errors Encountered
| Error | Attempt | Resolution |
|-------|---------|------------|
| psycopg2 UnicodeDecodeError on Windows | 1 | Use asyncpg instead; psycopg2 has Windows locale bug |
| PostgreSQL unreachable at 192.168.199.200 | 1 | 192.168.199.200 IS localhost; use localhost for connections |
| RabbitMQ auth refused with pw123!@# | 1 | Actual password is "root" (verified from YOYO .env) |
| conda TOS error | 1 | Use --override-channels -c conda-forge |
