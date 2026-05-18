import asyncio
import json
import shutil
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import get_config
from app.database import get_db
from app.models import GraphProject, ProjectSource, BatchFile, LiteratureMetadata
from app.services import graph_service, query_service
from app.services.build_service import build_graph
from app.services.rag_instance_manager import rag_manager

router = APIRouter(prefix="/api/projects", tags=["projects"])


# --- Pydantic schemas ---

class ProjectCreate(BaseModel):
    name: str
    description: str | None = None
    llm_config: dict | None = None
    embedding_config: dict | None = None
    vision_config: dict | None = None
    entity_types: list[str] | None = None
    language: str | None = None


class ProjectUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    llm_config: dict | None = None
    embedding_config: dict | None = None
    vision_config: dict | None = None
    entity_types: list[str] | None = None
    language: str | None = None


class AddSourceRequest(BaseModel):
    source_type: str  # "batch" or "file"
    batch_id: int | None = None
    file_id: int | None = None


class QueryRequest(BaseModel):
    query: str
    mode: str = "mix"
    multimodal_content: list | None = None
    top_k: int = 60
    chunk_top_k: int = 20
    conversation_history: list | None = None
    include_references: bool = True
    user_prompt: str | None = None


class EntityCreateRequest(BaseModel):
    entity_name: str
    entity_data: dict


class EntityEditRequest(BaseModel):
    entity_name: str
    updated_data: dict
    allow_rename: bool = False
    allow_merge: bool = False


class MergeEntitiesRequest(BaseModel):
    entities_to_change: list[str]
    entity_to_change_into: str


class RelationCreateRequest(BaseModel):
    source_entity: str
    target_entity: str
    relation_data: dict


class RelationEditRequest(BaseModel):
    source_id: str
    target_id: str
    updated_data: dict


# --- Project CRUD ---

@router.post("")
async def create_project(body: ProjectCreate, db: AsyncSession = Depends(get_db)):
    cfg = get_config()
    graphs_dir = Path(cfg["storage"]["graphs_dir"])

    project = GraphProject(
        name=body.name,
        description=body.description,
        status="created",
        llm_config=body.llm_config,
        embedding_config=body.embedding_config,
        vision_config=body.vision_config,
        entity_types=body.entity_types or cfg.get("lightrag", {}).get("entity_types"),
        language=body.language or cfg.get("lightrag", {}).get("language", "Chinese"),
        created_by=cfg.get("app", {}).get("default_user", "unknown"),
    )
    db.add(project)
    await db.flush()

    working_dir = graphs_dir / str(project.id)
    working_dir.mkdir(parents=True, exist_ok=True)
    project.working_dir = str(working_dir.absolute())
    await db.commit()
    await db.refresh(project)

    return _project_to_dict(project)


@router.get("")
async def list_projects(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    count_q = select(func.count(GraphProject.id))
    total = (await db.execute(count_q)).scalar()

    q = select(GraphProject).order_by(GraphProject.created_at.desc())
    result = await db.execute(q.offset((page - 1) * page_size).limit(page_size))
    projects = result.scalars().all()

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": [_project_to_dict(p) for p in projects],
    }


@router.get("/{project_id}")
async def get_project(project_id: int, db: AsyncSession = Depends(get_db)):
    project = await db.get(GraphProject, project_id)
    if not project:
        raise HTTPException(404, "Project not found")
    return _project_to_dict(project)


@router.put("/{project_id}")
async def update_project(project_id: int, body: ProjectUpdate, db: AsyncSession = Depends(get_db)):
    project = await db.get(GraphProject, project_id)
    if not project:
        raise HTTPException(404, "Project not found")

    for field in ("name", "description", "llm_config", "embedding_config",
                  "vision_config", "entity_types", "language"):
        value = getattr(body, field)
        if value is not None:
            setattr(project, field, value)

    await db.commit()
    await db.refresh(project)

    await rag_manager.invalidate(project_id)
    return _project_to_dict(project)


@router.delete("/{project_id}")
async def delete_project(project_id: int, db: AsyncSession = Depends(get_db)):
    project = await db.get(GraphProject, project_id)
    if not project:
        raise HTTPException(404, "Project not found")

    await rag_manager.invalidate(project_id)

    if project.working_dir:
        wd = Path(project.working_dir)
        if wd.exists():
            shutil.rmtree(wd, ignore_errors=True)

    await db.delete(project)
    await db.commit()
    return {"ok": True}


# --- Sources ---

@router.get("/{project_id}/sources")
async def list_sources(project_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(ProjectSource)
        .where(ProjectSource.project_id == project_id)
        .options(selectinload(ProjectSource.file))
    )
    sources = result.scalars().all()
    return [
        {
            "id": s.id,
            "source_type": s.source_type,
            "batch_id": s.batch_id,
            "file_id": s.file_id,
            "file_name": s.file.name if s.file else None,
            "insert_status": s.insert_status,
            "error_message": s.error_message,
            "created_at": s.created_at.isoformat() if s.created_at else None,
        }
        for s in sources
    ]


@router.post("/{project_id}/sources")
async def add_source(project_id: int, body: AddSourceRequest, db: AsyncSession = Depends(get_db)):
    project = await db.get(GraphProject, project_id)
    if not project:
        raise HTTPException(404, "Project not found")

    added = 0
    skipped = 0

    if body.source_type == "batch":
        if not body.batch_id:
            raise HTTPException(400, "batch_id required for batch source type")
        result = await db.execute(
            select(BatchFile.file_id)
            .where(BatchFile.batch_id == body.batch_id, BatchFile.status == "processed")
            .where(BatchFile.file_id.isnot(None))
        )
        file_ids = [row[0] for row in result.all()]

        for fid in file_ids:
            existing = await db.execute(
                select(ProjectSource.id)
                .where(ProjectSource.project_id == project_id, ProjectSource.file_id == fid)
                .limit(1)
            )
            if existing.first():
                skipped += 1
                continue
            db.add(ProjectSource(
                project_id=project_id,
                source_type="batch",
                batch_id=body.batch_id,
                file_id=fid,
                insert_status="pending",
            ))
            added += 1

    elif body.source_type == "file":
        if not body.file_id:
            raise HTTPException(400, "file_id required for file source type")
        existing = await db.execute(
            select(ProjectSource.id)
            .where(ProjectSource.project_id == project_id, ProjectSource.file_id == body.file_id)
            .limit(1)
        )
        if existing.first():
            skipped = 1
        else:
            db.add(ProjectSource(
                project_id=project_id,
                source_type="file",
                file_id=body.file_id,
                insert_status="pending",
            ))
            added = 1
    else:
        raise HTTPException(400, f"Invalid source_type: {body.source_type}")

    await db.commit()
    return {"added": added, "skipped": skipped}


@router.delete("/{project_id}/sources/{source_id}")
async def remove_source(project_id: int, source_id: int, db: AsyncSession = Depends(get_db)):
    source = await db.get(ProjectSource, source_id)
    if not source or source.project_id != project_id:
        raise HTTPException(404, "Source not found")
    await db.delete(source)
    await db.commit()
    return {
        "ok": True,
        "message": "Source removed. Already-built graph content will not be reverted.",
    }


# --- Build ---

@router.post("/{project_id}/build")
async def trigger_build(project_id: int, db: AsyncSession = Depends(get_db)):
    project = await db.get(GraphProject, project_id)
    if not project:
        raise HTTPException(404, "Project not found")
    if project.status == "building":
        raise HTTPException(409, "Build already in progress")

    import logging
    _logger = logging.getLogger(__name__)

    def _build_done(task):
        if task.cancelled():
            return
        exc = task.exception()
        if exc:
            _logger.error("Build task for project %d failed: %s", project_id, exc, exc_info=exc)

    task = asyncio.create_task(build_graph(project_id))
    task.add_done_callback(_build_done)
    return {"status": "building", "message": "Build started"}


@router.get("/{project_id}/build/status")
async def build_status(project_id: int, db: AsyncSession = Depends(get_db)):
    project = await db.get(GraphProject, project_id)
    if not project:
        raise HTTPException(404, "Project not found")
    return {
        "status": project.status,
        "build_progress": project.build_progress,
        "node_count": project.node_count,
        "edge_count": project.edge_count,
        "error_message": project.error_message,
    }


# --- Graph ---

@router.get("/{project_id}/graph/labels")
async def labels(project_id: int):
    try:
        return await graph_service.get_labels(project_id)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/{project_id}/graph/labels/popular")
async def popular_labels(project_id: int, limit: int = Query(300)):
    try:
        return await graph_service.get_popular_labels(project_id, limit)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/{project_id}/graph/labels/search")
async def search_labels(project_id: int, q: str = Query(...), limit: int = Query(50)):
    try:
        return await graph_service.search_labels(project_id, q, limit)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/{project_id}/graph")
async def graph_data(
    project_id: int,
    label: str = Query(...),
    max_depth: int = Query(3),
    max_nodes: int = Query(1000),
):
    try:
        kg = await graph_service.get_graph_data(project_id, label, max_depth, max_nodes)
        return kg
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/{project_id}/graph/entity/exists")
async def entity_exists(project_id: int, name: str = Query(...)):
    try:
        return {"exists": await graph_service.entity_exists(project_id, name)}
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/{project_id}/graph/entity/create")
async def create_entity(project_id: int, body: EntityCreateRequest):
    try:
        return await graph_service.create_entity(project_id, body.entity_name, body.entity_data)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/{project_id}/graph/entity/edit")
async def edit_entity(project_id: int, body: EntityEditRequest):
    try:
        return await graph_service.edit_entity(
            project_id, body.entity_name, body.updated_data,
            body.allow_rename, body.allow_merge,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/{project_id}/graph/entities/merge")
async def merge_entities(project_id: int, body: MergeEntitiesRequest):
    try:
        return await graph_service.merge_entities(
            project_id, body.entities_to_change, body.entity_to_change_into,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/{project_id}/graph/relation/create")
async def create_relation(project_id: int, body: RelationCreateRequest):
    try:
        return await graph_service.create_relation(
            project_id, body.source_entity, body.target_entity, body.relation_data,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/{project_id}/graph/relation/edit")
async def edit_relation(project_id: int, body: RelationEditRequest):
    try:
        return await graph_service.edit_relation(
            project_id, body.source_id, body.target_id, body.updated_data,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))


# --- Query ---

@router.post("/{project_id}/query")
async def query_endpoint(project_id: int, body: QueryRequest):
    try:
        result = await query_service.query(
            project_id, body.query, body.mode, body.multimodal_content,
            body.top_k, body.chunk_top_k, body.conversation_history,
            body.include_references, body.user_prompt,
        )
        return {"answer": result}
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/{project_id}/query/stream")
async def query_stream_endpoint(project_id: int, body: QueryRequest):
    try:
        stream = await query_service.query_stream(
            project_id, body.query, body.mode,
            body.top_k, body.chunk_top_k,
            body.conversation_history, body.user_prompt,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))

    async def event_generator():
        async for chunk in stream:
            yield f"data: {json.dumps({'content': chunk})}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@router.post("/{project_id}/query/data")
async def query_data_endpoint(project_id: int, body: QueryRequest):
    try:
        result = await query_service.query_data(
            project_id, body.query, body.mode, body.top_k, body.chunk_top_k,
        )
        return {"data": result}
    except ValueError as e:
        raise HTTPException(400, str(e))


# --- Helpers ---

def _project_to_dict(p: GraphProject) -> dict:
    return {
        "id": p.id,
        "name": p.name,
        "description": p.description,
        "status": p.status,
        "working_dir": p.working_dir,
        "llm_config": p.llm_config,
        "embedding_config": p.embedding_config,
        "vision_config": p.vision_config,
        "entity_types": p.entity_types,
        "language": p.language,
        "node_count": p.node_count,
        "edge_count": p.edge_count,
        "build_progress": p.build_progress,
        "error_message": p.error_message,
        "created_by": p.created_by,
        "created_at": p.created_at.isoformat() if p.created_at else None,
        "updated_at": p.updated_at.isoformat() if p.updated_at else None,
    }
