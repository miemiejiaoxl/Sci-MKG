import asyncio
import logging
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
    tag: str | None = Form(None),
    priority: int = Form(2, ge=0, le=3),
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
        allowed_root = Path(cfg["storage"]["data_dir"]).resolve()
        if not server_dir.is_relative_to(allowed_root):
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
        tag=tag,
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
            content = await uf.read()
            await asyncio.to_thread(local_path.write_bytes, content)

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
                "tag": b.tag,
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

    file_bucket = batch.file_bucket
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
                            await asyncio.to_thread(minio_service.delete_objects, file_bucket, objects_to_delete)
                        except Exception as e:
                            logging.getLogger(__name__).warning(
                                "Failed to delete MinIO objects for file %d: %s", fid, e
                            )
                    await db.delete(lit)

    await db.commit()

    local_dir = _batch_base_dir(batch_id)
    if local_dir.exists():
        await asyncio.to_thread(shutil.rmtree, local_dir, True)

    return {"ok": True}


@router.post("/{batch_id}/retry")
async def retry_batch(batch_id: int, db: AsyncSession = Depends(get_db)):
    batch = await db.get(Batch, batch_id)
    if not batch:
        raise HTTPException(404, "Batch not found")
    if batch.status not in ("failed", "completed_with_errors", "partial"):
        raise HTTPException(400, "Can only retry failed or partially failed batches")

    # Only clear failed BatchFile records — keep processed/skipped intact
    from sqlalchemy import delete
    await db.execute(
        delete(BatchFile).where(
            BatchFile.batch_id == batch_id,
            BatchFile.status == "failed",
        )
    )

    batch.status = "queued"
    batch.failed_files = 0
    batch.last_processed_chunk = 0
    await db.commit()

    await queue_service.publish(
        body={"batch_id": batch.id, "resume": True},
        priority=batch.priority,
    )

    return {"ok": True, "status": "queued"}


@router.post("/{batch_id}/finalize")
async def finalize_batch(batch_id: int, db: AsyncSession = Depends(get_db)):
    batch = await db.get(Batch, batch_id)
    if not batch:
        raise HTTPException(404, "Batch not found")
    if batch.status not in ("failed", "completed_with_errors", "partial", "processing"):
        raise HTTPException(400, "Batch is already completed or queued")

    from sqlalchemy import delete
    result = await db.execute(
        delete(BatchFile).where(
            BatchFile.batch_id == batch_id,
            BatchFile.status == "failed",
        )
    )
    removed_count = result.rowcount

    batch.status = "completed"
    batch.total_files = batch.total_files - removed_count
    batch.failed_files = 0
    await db.commit()
    await db.refresh(batch)

    return {
        "ok": True,
        "status": "completed",
        "removed_failed": removed_count,
        "processed_files": batch.processed_files,
        "skipped_files": batch.skipped_files,
        "total_files": batch.total_files,
    }
