import asyncio
import json
import logging
import uuid
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Image
from app.services import minio_service

logger = logging.getLogger(__name__)

_FIELD_ALIASES = {"img_caption": "image_caption", "img_footnote": "image_footnote"}


async def process_file_output(
    file_id: int,
    raw_dir: Path,
    batch_dir: Path,
    file_bucket: str,
    db: AsyncSession,
) -> dict:
    """Process a single file's MinerU output from raw/ into markdown/ and content_list/.

    raw_dir: data/batches/{batch_id}/raw/{filename}/ (read-only)
    batch_dir: data/batches/{batch_id}/
    """
    filename = raw_dir.name
    images_dir = raw_dir / "images"
    raw_md_file = raw_dir / f"{filename}.md"
    raw_cl_file = raw_dir / f"{filename}_content_list.json"

    md_out_dir = batch_dir / "markdown"
    cl_out_dir = batch_dir / "content_list"
    md_out_dir.mkdir(parents=True, exist_ok=True)
    cl_out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Images: upload from raw/ to MinIO public bucket, collect records
    md_content = raw_md_file.read_text(encoding="utf-8") if raw_md_file.exists() else ""

    if images_dir.exists():
        images_resolved = images_dir.resolve()
        for img_path in images_dir.iterdir():
            if not img_path.is_file():
                continue
            object_name = f"{uuid.uuid4()}{img_path.suffix}"
            await asyncio.to_thread(minio_service.upload_file_to_public, object_name, img_path)
            public_url = minio_service.get_public_url(object_name)

            md_content = md_content.replace(f"images/{img_path.name}", public_url)
            md_content = md_content.replace(f"./images/{img_path.name}", public_url)

            db.add(Image(
                file_id=file_id,
                image_name=img_path.name,
                image_object_name=object_name,
                local_path=str(img_path.absolute()),
            ))

    # 2. Processed Markdown -> markdown/ + MinIO
    processed_md_file = md_out_dir / f"{filename}.md"
    processed_md_file.write_text(md_content, encoding="utf-8")

    md_object_name = f"{uuid.uuid4()}.md"
    await asyncio.to_thread(minio_service.upload_text, file_bucket, md_object_name, md_content)

    # 3. content_list post-processing -> content_list/ + MinIO
    content_list = []
    if raw_cl_file.exists():
        content_list = json.loads(raw_cl_file.read_text(encoding="utf-8"))

    if images_dir.exists():
        images_resolved = images_dir.resolve()
    else:
        images_resolved = None

    for item in content_list:
        if not isinstance(item, dict):
            continue
        # Field alias sync
        for old_name, new_name in _FIELD_ALIASES.items():
            if old_name in item and new_name not in item:
                item[new_name] = item[old_name]
            elif new_name in item and old_name not in item:
                item[old_name] = item[new_name]
        # Convert relative img paths to absolute (pointing into raw/)
        for field in ("img_path", "table_img_path", "equation_img_path"):
            if field in item and item[field]:
                abs_path = (raw_dir / item[field]).resolve()
                if images_resolved and not abs_path.is_relative_to(images_resolved):
                    item[field] = ""
                    continue
                item[field] = str(abs_path)

    processed_cl_file = cl_out_dir / f"{filename}_content_list.json"
    cl_text = json.dumps(content_list, ensure_ascii=False, indent=2)
    processed_cl_file.write_text(cl_text, encoding="utf-8")

    cl_object_name = f"{uuid.uuid4()}.json"
    await asyncio.to_thread(minio_service.upload_text, file_bucket, cl_object_name, json.dumps(content_list, ensure_ascii=False))

    return {
        "text_md_object_name": md_object_name,
        "content_list_object_name": cl_object_name,
        "content_list_local_path": str(processed_cl_file.absolute()),
        "images_dir_local_path": str(images_dir.absolute()) if images_dir.exists() else None,
    }
