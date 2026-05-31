import asyncio
import json
import logging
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
from app.models import Batch, GraphProject, ProjectSource, BatchFile, LiteratureMetadata
from app.services import graph_service, query_service
from app.services.build_service import build_graph
from app.services.rag_instance_manager import rag_manager

logger = logging.getLogger(__name__)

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

    if project.status in ("building", "queued"):
        raise HTTPException(409, "Cannot delete project while build is in progress")

    await rag_manager.invalidate(project_id)

    if project.working_dir:
        wd = Path(project.working_dir)
        if wd.exists():
            await asyncio.to_thread(shutil.rmtree, wd, True)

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


@router.post("/{project_id}/sources/clear_failed")
async def clear_failed_sources(project_id: int, db: AsyncSession = Depends(get_db)):
    project = await db.get(GraphProject, project_id)
    if not project:
        raise HTTPException(404, "Project not found")

    result = await db.execute(
        ProjectSource.__table__.update()
        .where(
            ProjectSource.project_id == project_id,
            ProjectSource.insert_status == "failed",
        )
        .values(insert_status="pending", error_message=None)
    )
    await db.commit()
    return {"ok": True, "reset_count": result.rowcount}


@router.get("/{project_id}/sources/available")
async def list_available_sources(
    project_id: int,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    search: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    project = await db.get(GraphProject, project_id)
    if not project:
        raise HTTPException(404, "Project not found")

    already_added = select(ProjectSource.file_id).where(
        ProjectSource.project_id == project_id
    ).scalar_subquery()

    base_filter = [
        LiteratureMetadata.text_md_object_name.isnot(None),
        LiteratureMetadata.id.notin_(already_added),
    ]
    if search:
        escaped = search.replace("%", r"\%").replace("_", r"\_")
        base_filter.append(LiteratureMetadata.name.ilike(f"%{escaped}%"))

    count_q = select(func.count(LiteratureMetadata.id)).where(*base_filter)
    total = (await db.execute(count_q)).scalar()

    q = (
        select(LiteratureMetadata)
        .where(*base_filter)
        .order_by(LiteratureMetadata.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    result = await db.execute(q)
    files = result.scalars().all()

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": [
            {
                "id": f.id,
                "name": f.name,
                "original_file_format": f.original_file_format,
                "literature_type": f.literature_type,
                "created_at": f.created_at.isoformat() if f.created_at else None,
            }
            for f in files
        ],
    }


class BatchAddSourcesRequest(BaseModel):
    file_ids: list[int] | None = None
    batch_id: int | None = None


@router.post("/{project_id}/sources/batch")
async def batch_add_sources(
    project_id: int, body: BatchAddSourcesRequest, db: AsyncSession = Depends(get_db)
):
    project = await db.get(GraphProject, project_id)
    if not project:
        raise HTTPException(404, "Project not found")

    file_ids = []
    batch_id_val = body.batch_id

    if batch_id_val:
        result = await db.execute(
            select(BatchFile.file_id)
            .where(BatchFile.batch_id == batch_id_val, BatchFile.file_id.isnot(None))
        )
        file_ids = [r[0] for r in result.all()]
    elif body.file_ids:
        file_ids = body.file_ids

    if not file_ids:
        return {"added": 0, "skipped": 0}

    added = 0
    skipped = 0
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
            source_type="batch" if batch_id_val else "file",
            batch_id=batch_id_val,
            file_id=fid,
            insert_status="pending",
        ))
        added += 1

    await db.commit()
    return {"added": added, "skipped": skipped}


@router.get("/{project_id}/sources/available_batches")
async def list_available_batches(
    project_id: int,
    db: AsyncSession = Depends(get_db),
):
    project = await db.get(GraphProject, project_id)
    if not project:
        raise HTTPException(404, "Project not found")

    result = await db.execute(
        select(Batch)
        .where(Batch.status.in_(["completed", "processing", "queued"]))
        .order_by(Batch.created_at.desc())
    )
    batches = result.scalars().all()
    if not batches:
        return []

    batch_ids = [b.id for b in batches]

    bf_result = await db.execute(
        select(BatchFile.batch_id, BatchFile.file_id)
        .where(BatchFile.batch_id.in_(batch_ids), BatchFile.file_id.isnot(None))
    )
    batch_file_map: dict[int, list[int]] = {}
    for row in bf_result.all():
        batch_file_map.setdefault(row[0], []).append(row[1])

    all_file_ids = [fid for fids in batch_file_map.values() for fid in fids]
    added_set: set[int] = set()
    if all_file_ids:
        added_result = await db.execute(
            select(ProjectSource.file_id)
            .where(
                ProjectSource.project_id == project_id,
                ProjectSource.file_id.in_(all_file_ids),
            )
        )
        added_set = {r[0] for r in added_result.all()}

    items = []
    for b in batches:
        file_ids = batch_file_map.get(b.id, [])
        total_files = len(file_ids)
        if total_files == 0:
            continue
        already_count = sum(1 for fid in file_ids if fid in added_set)
        available_count = total_files - already_count

        items.append({
            "id": b.id,
            "name": b.name,
            "tag": b.tag,
            "status": b.status,
            "total_files": total_files,
            "already_added": already_count,
            "available": available_count,
            "created_at": b.created_at.isoformat() if b.created_at else None,
        })

    return items


# --- Build ---

@router.post("/{project_id}/build")
async def trigger_build(project_id: int, db: AsyncSession = Depends(get_db)):
    project = await db.get(GraphProject, project_id)
    if not project:
        raise HTTPException(404, "Project not found")
    if project.status in ("building", "queued"):
        raise HTTPException(409, "Build already in progress or queued")

    # When graph is empty (initial build or previous failure), reset ALL sources to pending
    if (project.node_count or 0) == 0:
        await db.execute(
            ProjectSource.__table__.update()
            .where(
                ProjectSource.project_id == project_id,
                ProjectSource.insert_status.in_(["failed", "completed", "processing"]),
            )
            .values(insert_status="pending", error_message=None)
        )
    else:
        # Incremental: only reset failed sources
        await db.execute(
            ProjectSource.__table__.update()
            .where(
                ProjectSource.project_id == project_id,
                ProjectSource.insert_status == "failed",
            )
            .values(insert_status="pending", error_message=None)
        )
    project.status = "queued"
    project.error_message = None
    await db.commit()

    def _build_done(task):
        if task.cancelled():
            return
        exc = task.exception()
        if exc:
            logger.error("Build task for project %d failed: %s", project_id, exc, exc_info=exc)

    task = asyncio.create_task(build_graph(project_id))
    task.add_done_callback(_build_done)
    return {"status": "queued", "message": "Build queued"}


@router.post("/{project_id}/rebuild")
async def rebuild_graph(project_id: int, db: AsyncSession = Depends(get_db)):
    """Clear all graph data and rebuild from scratch."""
    project = await db.get(GraphProject, project_id)
    if not project:
        raise HTTPException(404, "Project not found")
    if project.status in ("building", "queued"):
        raise HTTPException(409, "Build already in progress or queued")

    await rag_manager.invalidate(project_id)

    if project.working_dir:
        wd = Path(project.working_dir)
        if wd.exists():
            for attempt in range(3):
                await asyncio.to_thread(shutil.rmtree, wd, False)
                if not wd.exists():
                    break
                await asyncio.sleep(0.5)
            else:
                for f in wd.rglob("*"):
                    if f.is_file():
                        f.unlink(missing_ok=True)
        wd.mkdir(parents=True, exist_ok=True)
        remaining = list(wd.iterdir())
        if remaining:
            raise HTTPException(500, f"Failed to clear graph directory: {[str(f.name) for f in remaining[:5]]}")

    await db.execute(
        ProjectSource.__table__.update()
        .where(ProjectSource.project_id == project_id)
        .values(insert_status="pending", error_message=None)
    )
    project.node_count = 0
    project.edge_count = 0
    project.status = "created"
    project.error_message = None
    await db.commit()

    def _build_done(task):
        if task.cancelled():
            return
        exc = task.exception()
        if exc:
            logger.error("Rebuild task for project %d failed: %s", project_id, exc, exc_info=exc)

    task = asyncio.create_task(build_graph(project_id))
    task.add_done_callback(_build_done)
    return {"status": "rebuilding", "message": "Graph cleared and rebuild started"}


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


@router.get("/{project_id}/graph/full")
async def full_graph(project_id: int, max_nodes: int = Query(500)):
    try:
        return await graph_service.get_full_graph(project_id, max_nodes)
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


@router.post("/{project_id}/query/multimodal")
async def query_multimodal_endpoint(project_id: int, body: QueryRequest):
    """Multimodal query — supports image/table/equation content in the query."""
    try:
        result = await query_service.query_multimodal(
            project_id, body.query, body.mode, body.multimodal_content,
            body.top_k, body.chunk_top_k, body.conversation_history, body.user_prompt,
        )
        return {"answer": result}
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/{project_id}/query/vlm")
async def query_vlm_endpoint(project_id: int, body: QueryRequest):
    """VLM-enhanced query — image paths in context are replaced with base64 for vision model."""
    try:
        result = await query_service.query_vlm_enhanced(
            project_id, body.query, body.mode, body.top_k, body.chunk_top_k, body.user_prompt,
        )
        return {"answer": result}
    except ValueError as e:
        raise HTTPException(400, str(e))


# --- Graph info & delete ---

@router.get("/{project_id}/graph/files")
async def list_graph_files(project_id: int, db: AsyncSession = Depends(get_db)):
    project = await db.get(GraphProject, project_id)
    if not project:
        raise HTTPException(404, "Project not found")

    graph_dir = Path(project.working_dir)
    if not graph_dir.exists():
        raise HTTPException(404, "Graph data not found — project may not have been built yet")

    files = []
    for fp in sorted(graph_dir.rglob("*")):
        if fp.is_file():
            rel = str(fp.relative_to(graph_dir)).replace("\\", "/")
            files.append({"name": rel, "size": fp.stat().st_size})
    return {"files": files}


@router.get("/{project_id}/graph/files/download")
async def download_graph_file(
    project_id: int,
    filename: str = Query(..., description="Relative path within graph directory"),
    db: AsyncSession = Depends(get_db),
):
    project = await db.get(GraphProject, project_id)
    if not project:
        raise HTTPException(404, "Project not found")

    graph_dir = Path(project.working_dir)
    file_path = (graph_dir / filename).resolve()
    if not file_path.is_relative_to(graph_dir.resolve()):
        raise HTTPException(403, "Invalid file path")
    if not file_path.is_file():
        raise HTTPException(404, f"File not found: {filename}")

    def _read_file() -> bytes:
        return file_path.read_bytes()

    content = await asyncio.to_thread(_read_file)
    media_type = "application/octet-stream"
    if filename.endswith(".json"):
        media_type = "application/json"
    elif filename.endswith(".graphml"):
        media_type = "application/xml"

    return StreamingResponse(
        iter([content]),
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{file_path.name}"'},
    )

@router.get("/{project_id}/graph/entity/info")
async def entity_info(project_id: int, name: str = Query(...)):
    try:
        info = await graph_service.get_entity_info(project_id, name)
        if info is None:
            raise HTTPException(404, f"Entity '{name}' not found")
        return info
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/{project_id}/graph/relation/info")
async def relation_info(project_id: int, source: str = Query(...), target: str = Query(...)):
    try:
        info = await graph_service.get_relation_info(project_id, source, target)
        if info is None:
            raise HTTPException(404, "Relation not found")
        return info
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.delete("/{project_id}/graph/entity")
async def delete_entity(project_id: int, name: str = Query(...)):
    try:
        return await graph_service.delete_by_entity(project_id, name)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.delete("/{project_id}/graph/relation")
async def delete_relation(project_id: int, source: str = Query(...), target: str = Query(...)):
    try:
        return await graph_service.delete_by_relation(project_id, source, target)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.delete("/{project_id}/graph/document")
async def delete_document(project_id: int, doc_id: str = Query(...)):
    try:
        return await graph_service.delete_by_doc_id(project_id, doc_id)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/{project_id}/graph/export")
async def export_graph(project_id: int):
    try:
        return await graph_service.export_data(project_id)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/{project_id}/graph/documents/status")
async def documents_status(project_id: int):
    try:
        return await graph_service.get_docs_status(project_id)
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
