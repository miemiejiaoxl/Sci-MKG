import asyncio
import json
import logging
import uuid
from pathlib import Path

import aio_pika
from sqlalchemy import select, update

from app.config import get_config
from app.database import get_session_factory
from app.models import Batch, BatchFile, LiteratureMetadata
from app.services.hash_service import compute_sha256
from app.services.mineru_service import MineruService
from app.services import minio_service, image_service
from app.services.ws_manager import manager as ws_manager

logger = logging.getLogger(__name__)

ALLOWED_EXTENSIONS = {".pdf", ".doc", ".docx", ".ppt", ".pptx"}


async def start_consumer():
    cfg = get_config()
    rmq_cfg = cfg["rabbitmq"]
    factory = get_session_factory()

    # Recover interrupted batches on startup
    try:
        async with factory() as db:
            result = await db.execute(
                select(Batch).where(Batch.status == "processing")
            )
            interrupted = result.scalars().all()
            for batch in interrupted:
                logger.info("Recovering interrupted batch %d (from chunk %d)", batch.id, batch.last_processed_chunk or 0)
                await process_batch(batch.id, resume=True)
    except Exception as e:
        logger.error("Batch recovery failed: %s — continuing to consumer", e)

    # Main consumer loop with reconnect
    while True:
        try:
            connection = await aio_pika.connect(rmq_cfg["url"])
            channel = await connection.channel()
            await channel.set_qos(prefetch_count=1)
            queue = await channel.declare_queue(
                rmq_cfg["queue_name"],
                durable=True,
                arguments={"x-max-priority": rmq_cfg.get("max_priority", 3)},
            )
            logger.info("Worker connected to RabbitMQ, waiting for tasks")
            async with queue.iterator() as queue_iter:
                async for message in queue_iter:
                    async with message.process():
                        data = json.loads(message.body)
                        batch_id = data["batch_id"]
                        logger.info("Received task for batch %d", batch_id)
                        await process_batch(batch_id, resume=False)
        except asyncio.CancelledError:
            logger.info("Worker cancelled, shutting down")
            break
        except Exception as e:
            logger.error("RabbitMQ connection lost: %s", e)
            await asyncio.sleep(5)


async def process_batch(batch_id: int, resume: bool = False):
    cfg = get_config()
    factory = get_session_factory()
    mineru = MineruService()

    async with factory() as db:
        batch = await db.get(Batch, batch_id)
        if not batch:
            logger.error("Batch %d not found", batch_id)
            return

        batch.status = "processing"
        await db.commit()

    # 1. Collect files to process
    batch_dir = Path(cfg["storage"]["batches_dir"]) / str(batch_id)
    original_dir = batch_dir / "original"

    async with factory() as db:
        batch = await db.get(Batch, batch_id)

        if batch.source_type == "upload":
            if not original_dir.exists():
                logger.error("Original dir not found for batch %d", batch_id)
                batch.status = "failed"
                await db.commit()
                return
            all_files = [f for f in original_dir.iterdir()
                         if f.is_file() and f.suffix.lower() in ALLOWED_EXTENSIONS]
        else:
            server_dir = Path(batch.source_path)
            if not server_dir.is_dir():
                logger.error("Server path not found: %s", batch.source_path)
                batch.status = "failed"
                await db.commit()
                return
            all_files = [f for f in server_dir.iterdir()
                         if f.is_file() and f.suffix.lower() in ALLOWED_EXTENSIONS]

        # 2. Dedup before MinerU submission
        to_process = []
        for fp in all_files:
            file_hash = compute_sha256(fp)
            existing = (await db.execute(
                select(LiteratureMetadata).where(LiteratureMetadata.original_file_hash == file_hash)
            )).scalar_one_or_none()

            if existing:
                db.add(BatchFile(
                    batch_id=batch_id, file_id=existing.id,
                    filename=fp.name, status="skipped",
                    error_message="duplicate file",
                ))
                batch.skipped_files = (batch.skipped_files or 0) + 1
            else:
                to_process.append((fp, file_hash))

        batch.total_files = len(all_files)
        await db.commit()

    if not to_process:
        async with factory() as db:
            batch = await db.get(Batch, batch_id)
            batch.status = "completed"
            await db.commit()
        await ws_manager.send_to_batch(batch_id, {"type": "batch_completed"})
        return

    # 3. Dynamic chunking
    try:
        chunk_size = await mineru.get_chunk_size()
    except Exception:
        chunk_size = 6
        logger.warning("Failed to get chunk size from MinerU, using default %d", chunk_size)

    chunks = [to_process[i:i + chunk_size] for i in range(0, len(to_process), chunk_size)]

    # 4. Resume support
    async with factory() as db:
        batch = await db.get(Batch, batch_id)
        start_chunk = batch.last_processed_chunk or 0 if resume else 0

    raw_base = batch_dir / "raw"
    raw_base.mkdir(parents=True, exist_ok=True)

    for chunk_idx in range(start_chunk, len(chunks)):
        chunk = chunks[chunk_idx]
        file_paths = [item[0] for item in chunk]

        await ws_manager.send_to_batch(batch_id, {
            "type": "chunk_progress",
            "chunk": chunk_idx + 1,
            "total_chunks": len(chunks),
            "files_in_chunk": len(file_paths),
        })

        try:
            task_id = await mineru.submit_chunk(file_paths)
            status = await mineru.poll_until_done(task_id)

            if status["status"] == "failed":
                async with factory() as db:
                    batch = await db.get(Batch, batch_id)
                    for fp, fh in chunk:
                        db.add(BatchFile(
                            batch_id=batch_id, file_id=None,
                            filename=fp.name, status="failed",
                            error_message=status.get("error", "MinerU task failed"),
                        ))
                        batch.failed_files = (batch.failed_files or 0) + 1
                    batch.last_processed_chunk = chunk_idx + 1
                    await db.commit()
                continue

            zip_bytes = await mineru.download_result_zip(task_id)
            MineruService.extract_zip(zip_bytes, raw_base)

        except Exception as e:
            logger.error("Chunk %d failed for batch %d: %s", chunk_idx, batch_id, e)
            async with factory() as db:
                batch = await db.get(Batch, batch_id)
                for fp, fh in chunk:
                    db.add(BatchFile(
                        batch_id=batch_id, file_id=None,
                        filename=fp.name, status="failed",
                        error_message=str(e),
                    ))
                    batch.failed_files = (batch.failed_files or 0) + 1
                batch.last_processed_chunk = chunk_idx + 1
                await db.commit()
            continue

        # 5. Per-file post-processing
        async with factory() as db:
            batch = await db.get(Batch, batch_id)
            for fp, file_hash in chunk:
                file_raw_dir = raw_base / fp.stem
                if not file_raw_dir.exists():
                    db.add(BatchFile(
                        batch_id=batch_id, file_id=None,
                        filename=fp.name, status="failed",
                        error_message="Output not found in ZIP",
                    ))
                    batch.failed_files = (batch.failed_files or 0) + 1
                    continue

                try:
                    # Upload original file to MinIO (deferred until MinerU success)
                    original_obj_name = f"{uuid.uuid4()}{fp.suffix}"
                    minio_service.upload_file(batch.file_bucket, original_obj_name, fp)

                    lit = LiteratureMetadata(
                        name=fp.name,
                        original_file_format=fp.suffix.lstrip("."),
                        original_file_hash=file_hash,
                        file_bucket=batch.file_bucket,
                        original_file_object_name=original_obj_name,
                    )
                    db.add(lit)
                    await db.flush()

                    result = await image_service.process_file_output(
                        file_id=lit.id,
                        raw_dir=file_raw_dir,
                        batch_dir=batch_dir,
                        file_bucket=batch.file_bucket,
                        db=db,
                    )

                    lit.text_md_object_name = result["text_md_object_name"]
                    lit.content_list_object_name = result["content_list_object_name"]
                    lit.content_list_local_path = result["content_list_local_path"]
                    lit.images_dir_local_path = result["images_dir_local_path"]

                    db.add(BatchFile(
                        batch_id=batch_id, file_id=lit.id,
                        filename=fp.name, status="processed",
                    ))
                    batch.processed_files = (batch.processed_files or 0) + 1

                except Exception as e:
                    logger.error("Post-processing failed for %s in batch %d: %s", fp.name, batch_id, e)
                    db.add(BatchFile(
                        batch_id=batch_id, file_id=None,
                        filename=fp.name, status="failed",
                        error_message=str(e),
                    ))
                    batch.failed_files = (batch.failed_files or 0) + 1

                await ws_manager.send_to_batch(batch_id, {
                    "type": "file_status",
                    "filename": fp.name,
                    "processed": batch.processed_files or 0,
                    "failed": batch.failed_files or 0,
                    "skipped": batch.skipped_files or 0,
                    "total": batch.total_files or 0,
                })

            batch.last_processed_chunk = chunk_idx + 1
            await db.commit()

    # 6. Batch complete
    async with factory() as db:
        batch = await db.get(Batch, batch_id)
        batch.status = "completed"
        await db.commit()

    await ws_manager.send_to_batch(batch_id, {"type": "batch_completed"})
    logger.info("Batch %d completed", batch_id)
