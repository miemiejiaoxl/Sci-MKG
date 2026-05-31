import asyncio

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import LiteratureMetadata
from app.services import minio_service

router = APIRouter(prefix="/api/files", tags=["files"])


@router.get("")
async def list_files(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    search: str | None = Query(None),
    literature_type: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    q = select(LiteratureMetadata).order_by(LiteratureMetadata.created_at.desc())
    count_q = select(func.count(LiteratureMetadata.id))

    if search:
        pattern = f"%{search}%"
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
                "access_count": f.access_count,
                "created_at": f.created_at.isoformat() if f.created_at else None,
            }
            for f in files
        ],
    }


@router.get("/{file_id}")
async def get_file(file_id: int, db: AsyncSession = Depends(get_db)):
    lit = await db.get(LiteratureMetadata, file_id)
    if not lit:
        raise HTTPException(404, "File not found")

    lit.access_count = (lit.access_count or 0) + 1
    await db.commit()

    return {
        "id": lit.id,
        "name": lit.name,
        "original_file_format": lit.original_file_format,
        "original_file_hash": lit.original_file_hash,
        "literature_type": lit.literature_type,
        "identifier_doi": lit.identifier_doi,
        "identifier_isbn": lit.identifier_isbn,
        "sensitivity_level": lit.sensitivity_level,
        "importance_tag": lit.importance_tag,
        "access_count": lit.access_count,
        "text_md_object_name": lit.text_md_object_name,
        "content_list_object_name": lit.content_list_object_name,
        "created_at": lit.created_at.isoformat() if lit.created_at else None,
        "updated_at": lit.updated_at.isoformat() if lit.updated_at else None,
    }


@router.get("/{file_id}/preview")
async def preview_file(file_id: int, db: AsyncSession = Depends(get_db)):
    lit = await db.get(LiteratureMetadata, file_id)
    if not lit:
        raise HTTPException(404, "File not found")
    if not lit.text_md_object_name:
        raise HTTPException(404, "Markdown preview not available")

    url = await asyncio.to_thread(minio_service.get_signed_url, lit.file_bucket, lit.text_md_object_name)
    return {"url": url}


@router.get("/{file_id}/download")
async def download_file(file_id: int, db: AsyncSession = Depends(get_db)):
    lit = await db.get(LiteratureMetadata, file_id)
    if not lit:
        raise HTTPException(404, "File not found")
    if not lit.original_file_object_name:
        raise HTTPException(404, "Original file not available")

    url = await asyncio.to_thread(minio_service.get_signed_url, lit.file_bucket, lit.original_file_object_name)
    return {"url": url, "filename": lit.name}
