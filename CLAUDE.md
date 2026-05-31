# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Sci-MKG (科学文献多模态知识图谱平台) — batch-parses scientific PDFs via GPU-accelerated MinerU, builds knowledge graphs with LightRAG/RAGAnything, and provides graph visualization + intelligent Q&A.

Architecture: React frontend → FastAPI backend → MinerU Router (remote GPU server).

## Development Commands

```bash
# Backend (from backend/ directory, conda env: sci-mkg)
python run_server.py                    # Starts on port 9000
# or: uvicorn app.main:app --host 0.0.0.0 --port 9000

# Frontend (from web/ directory)
npm run dev                             # Vite dev server on port 5173
npm run build                           # tsc --noEmit && vite build
npm run lint                            # ESLint

# Database migrations (from backend/ directory)
alembic upgrade head
alembic revision --autogenerate -m "description"

# Type checking
cd web && npx tsc --noEmit              # Frontend TS check
cd backend && python -m py_compile app/main.py  # Syntax check

# Check batch processing progress
python scripts/check_progress.py
python scripts/fix_batch_counts.py      # Repair duplicate records / stale counts
```

## Architecture

### Backend (FastAPI + async worker in same process)

- `app/main.py` — Lifespan starts the RabbitMQ consumer as a background task; mounts routers; WebSocket endpoints for real-time progress.
- `app/worker.py` — `start_consumer()`: connects to RabbitMQ, processes batches in chunks. On startup, auto-recovers batches stuck in `processing` status. Uses slow-start ramp, health watchdog, and submit semaphore for MinerU concurrency control.
- `app/services/mineru_service.py` — Async HTTP client to MinerU Router (submit task → poll status → download ZIP result). Connection pool reuse, fine-grained timeouts, extended retry.
- `app/services/build_service.py` — Orchestrates LightRAG graph construction for a project.
- `app/services/rag_instance_manager.py` — Manages LightRAG instances per project.
- `app/services/image_service.py` — Extracts images from MinerU ZIP output, uploads to MinIO, rewrites markdown URLs.
- `app/services/graph_service.py` / `query_service.py` — Graph CRUD and RAG query.

### Frontend (React 19 + Vite + Tailwind v4)

- Graph visualization: sigma.js + graphology (ForceAtlas2 layout)
- Markdown rendering: react-markdown + KaTeX math support
- State: zustand
- Routing: react-router-dom v7, default route → `/projects`

### Infrastructure

| Service | Purpose |
|---------|---------|
| PostgreSQL | Metadata storage (batches, files, projects) |
| MinIO | Object storage (original PDFs, parsed markdown, images) |
| RabbitMQ | Task queue with priority (0-3) |
| MinerU Router | GPU PDF parsing |
| DashScope API | LLM, embedding, vision |

## Key Design Decisions

- **All secrets in .env only** — code reads from env vars via config.yaml interpolation (`${VAR}`). Never hardcode credentials.
- **Batch status lifecycle**: `queued` → `processing` → `completed` | `partial` | `failed`. `partial` is terminal (user must click retry). `processing` is auto-recovered on restart.
- **Dedup by SHA-256**: `LiteratureMetadata.file_hash` is unique. Same file uploaded twice reuses existing record.
- **Worker is in-process**: runs as asyncio.Task inside the FastAPI lifespan, not a separate process.
- **MinerU concurrency**: controlled by asyncio.Semaphore, with slow-start (45s/90s warmup) and health watchdog.
- **Port 9000**: backend runs on 9000 (not 8000). Vite proxies `/api` and `/ws` to localhost:9000.

## Configuration

All config in `backend/config.yaml` with env-var interpolation. Copy `backend/.env.example` to `backend/.env` before running.

LightRAG entity types (20): ScientificProblem, Method, Mechanism, Phenomenon, System, Condition, Assumption, Limitation, Result, Metric, Benchmark, Dataset, Equation, Figure, Table, Instrument, Paper, Person, Organization, Other.

## File Conventions

- Backend routes: `backend/app/routes/{resource}.py` with `APIRouter(prefix="/api/{resource}")`
- Backend services: `backend/app/services/{name}.py` — stateless modules or singletons
- Frontend pages: `web/src/pages/{Name}Page.tsx`
- Migrations: `backend/alembic/versions/`
- Batch data: `backend/data/batches/{batch_id}/` (original/, content_list/, images/, text_md/)
- Graph data: `backend/data/graphs/{project_id}/`
