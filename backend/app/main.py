import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_config
from app.services.ws_manager import manager as ws_manager

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)


_worker_task: asyncio.Task | None = None


def _task_done_callback(task: asyncio.Task):
    global _worker_task
    if task.cancelled():
        return
    exc = task.exception()
    if exc:
        logger.error("Worker task crashed: %s — restarting in 5s", exc, exc_info=exc)
        loop = asyncio.get_event_loop()
        loop.call_later(5, _restart_worker)


def _restart_worker():
    global _worker_task
    from app.worker import start_consumer
    logger.info("Restarting worker...")
    _worker_task = asyncio.create_task(start_consumer())
    _worker_task.add_done_callback(_task_done_callback)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _worker_task
    from app.worker import start_consumer
    _worker_task = asyncio.create_task(start_consumer())
    _worker_task.add_done_callback(_task_done_callback)
    logger.info("Sci-MKG backend started")
    yield
    logger.info("Sci-MKG backend shutting down")
    if _worker_task and not _worker_task.done():
        _worker_task.cancel()
        try:
            await _worker_task
        except asyncio.CancelledError:
            pass
    from app.services import queue_service
    await queue_service.close()


config = get_config()
app = FastAPI(title="Sci-MKG", lifespan=lifespan)

cors_origins = config.get("app", {}).get("cors_origins", [])
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

from app.routes.health import router as health_router
from app.routes.batches import router as batches_router
from app.routes.files import router as files_router
from app.routes.projects import router as projects_router
from app.routes.library import router as library_router

app.include_router(health_router)
app.include_router(batches_router)
app.include_router(files_router)
app.include_router(projects_router)
app.include_router(library_router)


@app.websocket("/ws/batches/{batch_id}")
async def ws_batch(websocket: WebSocket, batch_id: int):
    from app.database import get_session_factory
    from app.models import Batch
    factory = get_session_factory()
    async with factory() as db:
        batch = await db.get(Batch, batch_id)
        if not batch:
            await websocket.close(code=4004)
            return
    await ws_manager.connect_batch(batch_id, websocket)
    try:
        while True:
            await websocket.receive_text()
    except (WebSocketDisconnect, Exception):
        pass
    finally:
        ws_manager.disconnect_batch(batch_id, websocket)


@app.websocket("/ws/projects/{project_id}/build")
async def ws_project_build(websocket: WebSocket, project_id: int):
    await ws_manager.connect_project(project_id, websocket)
    try:
        while True:
            await websocket.receive_text()
    except (WebSocketDisconnect, Exception):
        pass
    finally:
        ws_manager.disconnect_project(project_id, websocket)
