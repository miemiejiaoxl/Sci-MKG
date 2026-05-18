import shutil
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, Form
from pydantic import BaseModel
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import get_config
from app.database import get_db
from app.models import Batch, BatchFile, LiteratureMetadata, ProjectSource
from app.services import minio_service, queue_service

router = APIRouter(prefix="/api/batches", tags=["batches"])

ALLOWED_EXTENSIONS = {".pdf", ".doc", ".docx", ".ppt", ".pptx"}


def _batch_base_dir(batch_id: int) -> Path:
    cfg = get_config()
    return Path(cfg["storage"]["batches_dir"]) / str(batch_id)


@router.post("")
async def create_batch(
    files: list[UploadFile] = File(None),
    name: str | None = Form(None),
    priority: int = Form(2),
    source_type: str = Form("upload"),
    source_path: str | None = Form(None),
    db: AsyncSession = Depends(get_db),
):
    cfg = get_config()
    bucket = cfg["minio"]["default_bucket"]
    created_by = cfg.get("app", {}).get("default_user", "unknown")

    if source_type == "server_path":
        if not source_path:
            raise HTTPException(400, "source_path is required for server_path type")
        server_dir = Path(source_path).resolve()
        allowed_roots = [Path(cfg["storage"]["batches_dir"]).resolve().parent]
        if not any(server_dir.is_relative_to(root) for root in allowed_roots):
            raise HTTPException(403, "server_path must be within the configured data directory")
        if not server_dir.is_dir():
            raise HTTPException(400, f"Server path not found: {source_path}")
        file_count = sum(1 for f in server_dir.iterdir()
                         if f.is_file() and f.suffix.lower() in ALLOWED_EXTENSIONS)
        if file_count == 0:
            raise HTTPException(400, "No valid files found in server path")
    else:
        if not files:
            raise HTTPException(400, "No files uploaded")
        valid_files = [f for f in files if Path(f.filename).suffix.lower() in ALLOWED_EXTENSIONS]
        if not valid_files:
            raise HTTPException(400, "No valid files provided. Supported: PDF, DOC, DOCX, PPT, PPTX")
        file_count = len(valid_files)

    batch = Batch(
        name=name or "batch-upload",
        status="queued",
        priority=priority,
        source_type=source_type,
        source_path=source_path,
        file_bucket=bucket,
        total_files=file_count,
        created_by=created_by,
    )
    db.add(batch)
    await db.flush()

    if source_type == "upload":
        base_dir = _batch_base_dir(batch.id)
        original_dir = base_dir / "original"
        original_dir.mkdir(parents=True, exist_ok=True)
        for uf in valid_files:
            safe_name = Path(uf.filename).name
            local_path = original_dir / safe_name
            with open(local_path, "wb") as fp:
                content = await uf.read()
                fp.write(content)

    await db.commit()
    await db.refresh(batch)

    await queue_service.publish(
        body={"batch_id": batch.id},
        priority=priority,
    )

    return {
        "id": batch.id,
        "name": batch.name,
        "status": batch.status,
        "total_files": batch.total_files,
        "source_type": batch.source_type,
    }


@router.get("")
async def list_batches(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    q = select(Batch).order_by(Batch.created_at.desc())
    count_q = select(func.count(Batch.id))
    if status:
        q = q.where(Batch.status == status)
        count_q = count_q.where(Batch.status == status)

    total = (await db.execute(count_q)).scalar()
    result = await db.execute(q.offset((page - 1) * page_size).limit(page_size))
    batches = result.scalars().all()

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": [
            {
                "id": b.id,
                "name": b.name,
                "status": b.status,
                "priority": b.priority,
                "source_type": b.source_type,
                "total_files": b.total_files,
                "processed_files": b.processed_files,
                "skipped_files": b.skipped_files,
                "failed_files": b.failed_files,
                "created_at": b.created_at.isoformat() if b.created_at else None,
                "updated_at": b.updated_at.isoformat() if b.updated_at else None,
            }
            for b in batches
        ],
    }


@router.get("/{batch_id}")
async def get_batch(batch_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Batch)
        .where(Batch.id == batch_id)
        .options(selectinload(Batch.batch_files))
    )
    batch = result.scalar_one_or_none()
    if not batch:
        raise HTTPException(404, "Batch not found")

    return {
        "id": batch.id,
        "name": batch.name,
        "status": batch.status,
        "priority": batch.priority,
        "source_type": batch.source_type,
        "total_files": batch.total_files,
        "processed_files": batch.processed_files,
        "skipped_files": batch.skipped_files,
        "failed_files": batch.failed_files,
        "created_at": batch.created_at.isoformat() if batch.created_at else None,
        "updated_at": batch.updated_at.isoformat() if batch.updated_at else None,
        "files": [
            {
                "id": bf.id,
                "file_id": bf.file_id,
                "filename": bf.filename,
                "status": bf.status,
                "error_message": bf.error_message,
            }
            for bf in batch.batch_files
        ],
    }


@router.delete("/{batch_id}")
async def delete_batch(batch_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Batch)
        .where(Batch.id == batch_id)
        .options(selectinload(Batch.batch_files))
    )
    batch = result.scalar_one_or_none()
    if not batch:
        raise HTTPException(404, "Batch not found")

    file_ids = [bf.file_id for bf in batch.batch_files if bf.file_id is not None]

    if file_ids:
        conflict_q = (
            select(ProjectSource.project_id)
            .where(ProjectSource.file_id.in_(file_ids))
            .distinct()
        )
        conflicts = (await db.execute(conflict_q)).scalars().all()
        if conflicts:
            raise HTTPException(
                409,
                f"Files in this batch are used by graph projects: {conflicts}. "
                "Remove them from those projects first.",
            )

    await db.delete(batch)

    if file_ids:
        for fid in file_ids:
            other_batch = await db.execute(
                select(BatchFile.id).where(
                    BatchFile.file_id == fid, BatchFile.batch_id != batch_id
                ).limit(1)
            )
            other_project = await db.execute(
                select(ProjectSource.id).where(ProjectSource.file_id == fid).limit(1)
            )
            if other_batch.first() is None and other_project.first() is None:
                lit = await db.get(LiteratureMetadata, fid)
                if lit:
                    objects_to_delete = [
                        obj for obj in [
                            lit.original_file_object_name,
                            lit.text_md_object_name,
                            lit.content_list_object_name,
                        ] if obj
                    ]
                    if objects_to_delete:
                        try:
                            minio_service.delete_objects(batch.file_bucket, objects_to_delete)
                        except Exception:
                            pass
                    await db.delete(lit)

    await db.commit()

    local_dir = _batch_base_dir(batch_id)
    if local_dir.exists():
        shutil.rmtree(local_dir, ignore_errors=True)

    return {"ok": True}
