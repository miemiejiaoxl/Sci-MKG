import asyncio
import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import LiteratureMetadata, BatchFile
from app.services import minio_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/library", tags=["library"])


@router.get("")
async def list_library(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    search: str | None = Query(None),
    literature_type: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    q = select(LiteratureMetadata).where(
        LiteratureMetadata.text_md_object_name.isnot(None)
    ).order_by(LiteratureMetadata.created_at.desc())

    count_q = select(func.count(LiteratureMetadata.id)).where(
        LiteratureMetadata.text_md_object_name.isnot(None)
    )

    if search:
        escaped = search.replace("%", r"\%").replace("_", r"\_")
        pattern = f"%{escaped}%"
        q = q.where(LiteratureMetadata.name.ilike(pattern))
        count_q = count_q.where(LiteratureMetadata.name.ilike(pattern))
    if literature_type:
        q = q.where(LiteratureMetadata.literature_type == literature_type)
        count_q = count_q.where(LiteratureMetadata.literature_type == literature_type)

    total = (await db.execute(count_q)).scalar()
    result = await db.execute(q.offset((page - 1) * page_size).limit(page_size))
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
                "identifier_doi": f.identifier_doi,
                "importance_tag": f.importance_tag,
                "access_count": f.access_count,
                "created_at": f.created_at.isoformat() if f.created_at else None,
            }
            for f in files
        ],
    }


@router.get("/{file_id}")
async def get_library_item(file_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(LiteratureMetadata).where(LiteratureMetadata.id == file_id)
    )
    lit = result.scalar_one_or_none()
    if not lit:
        raise HTTPException(404, "File not found")
    if not lit.text_md_object_name:
        raise HTTPException(404, "File not yet processed")

    # Extract ALL attributes before any mutation — access_count += 1 makes the
    # object dirty, and the subsequent BatchFile query triggers autoflush, which
    # causes updated_at (onupdate=func.now()) to be marked server-refreshed.
    # Accessing it after that point raises MissingGreenlet.
    file_bucket = lit.file_bucket
    text_md_obj = lit.text_md_object_name
    original_obj = lit.original_file_object_name
    response_data = {
        "id": lit.id,
        "name": lit.name,
        "original_file_format": lit.original_file_format,
        "original_file_hash": lit.original_file_hash,
        "literature_type": lit.literature_type,
        "identifier_doi": lit.identifier_doi,
        "identifier_isbn": lit.identifier_isbn,
        "sensitivity_level": lit.sensitivity_level,
        "importance_tag": lit.importance_tag,
        "access_count": (lit.access_count or 0) + 1,
        "created_at": str(lit.created_at) if lit.created_at else None,
        "updated_at": str(lit.updated_at) if lit.updated_at else None,
    }

    lit.access_count = response_data["access_count"]

    batch_info = None
    bf_result = await db.execute(
        select(BatchFile).where(BatchFile.file_id == file_id).limit(1)
    )
    bf = bf_result.scalar_one_or_none()
    if bf:
        batch_info = {"batch_id": bf.batch_id, "status": bf.status}
    response_data["batch_info"] = batch_info

    await db.commit()

    # Blocking MinIO calls — run in thread to avoid breaking greenlet context
    try:
        md_url = await asyncio.to_thread(minio_service.get_signed_url, file_bucket, text_md_obj)
    except Exception as e:
        logger.error("MinIO get_signed_url failed for md: bucket=%s obj=%s err=%s", file_bucket, text_md_obj, e)
        md_url = None

    pdf_url = None
    if original_obj:
        try:
            pdf_url = await asyncio.to_thread(minio_service.get_signed_url, file_bucket, original_obj)
        except Exception as e:
            logger.error("MinIO get_signed_url failed for pdf: bucket=%s obj=%s err=%s", file_bucket, original_obj, e)

    response_data["md_download_url"] = md_url
    response_data["pdf_download_url"] = pdf_url

    return response_data
