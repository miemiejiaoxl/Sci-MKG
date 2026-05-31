import asyncio
import json
import logging
import uuid
from pathlib import Path

import aio_pika
from sqlalchemy import select, update, func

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

    # Recover interrupted batches on startup (only "processing" — not "partial")
    # "partial" is a terminal state waiting for user to click "retry"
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
                        resume = data.get("resume", False)
                        logger.info("Received task for batch %d (resume=%s)", batch_id, resume)
                        try:
                            await process_batch(batch_id, resume=resume)
                        except Exception as e:
                            logger.exception("process_batch failed for batch %d: %s", batch_id, e)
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
            all_files = sorted(
                (f for f in original_dir.iterdir()
                 if f.is_file() and f.suffix.lower() in ALLOWED_EXTENSIONS),
                key=lambda f: f.name,
            )
        else:
            server_dir = Path(batch.source_path).resolve()
            allowed_root = Path(cfg["storage"]["data_dir"]).resolve()
            if not server_dir.is_relative_to(allowed_root):
                logger.error("Server path outside allowed root: %s", batch.source_path)
                batch.status = "failed"
                await db.commit()
                return
            if not server_dir.is_dir():
                logger.error("Server path not found: %s", batch.source_path)
                batch.status = "failed"
                await db.commit()
                return
            all_files = sorted(
                (f for f in server_dir.iterdir()
                 if f.is_file() and f.suffix.lower() in ALLOWED_EXTENSIONS),
                key=lambda f: f.name,
            )

        # 2. Dedup before MinerU submission
        to_process = []
        for fp in all_files:
            file_hash = await asyncio.to_thread(compute_sha256, fp)

            # Skip if this file already has any BatchFile record (processed/skipped/failed)
            existing_bf = (await db.execute(
                select(BatchFile).where(
                    BatchFile.batch_id == batch_id,
                    BatchFile.filename == fp.name,
                )
            )).scalar_one_or_none()
            if existing_bf:
                continue

            existing = (await db.execute(
                select(LiteratureMetadata).where(LiteratureMetadata.original_file_hash == file_hash)
            )).scalar_one_or_none()

            if existing:
                # Check if this file was previously processed by this same batch
                was_own = (await db.execute(
                    select(BatchFile).where(
                        BatchFile.batch_id == batch_id,
                        BatchFile.file_id == existing.id,
                    )
                )).scalar_one_or_none()
                if was_own:
                    # Same batch already processed this file (retry scenario)
                    if was_own.status != "processed":
                        was_own.status = "processed"
                        was_own.error_message = None
                else:
                    db.add(BatchFile(
                        batch_id=batch_id, file_id=existing.id,
                        filename=fp.name, status="skipped",
                        error_message="duplicate file (exists in system)",
                    ))
                    batch.skipped_files = (batch.skipped_files or 0) + 1
            else:
                to_process.append((fp, file_hash))

        batch.total_files = len(all_files)
        await db.commit()

    if not to_process:
        async with factory() as db:
            batch = await db.get(Batch, batch_id)
            result = await db.execute(
                select(BatchFile.status, func.count(BatchFile.id))
                .where(BatchFile.batch_id == batch_id)
                .group_by(BatchFile.status)
            )
            counts = {row[0]: row[1] for row in result.all()}
            batch.processed_files = counts.get("processed", 0)
            batch.failed_files = counts.get("failed", 0)
            batch.skipped_files = counts.get("skipped", 0)
            if batch.failed_files > 0:
                batch.status = "partial"
            else:
                batch.status = "completed"
            await db.commit()
        await ws_manager.send_to_batch(batch_id, {"type": "batch_completed"})
        logger.info("Batch %d done (no new files to process, processed=%d, failed=%d)", batch_id, batch.processed_files, batch.failed_files)
        return

    # 3. Wait for all MinerU GPUs to be ready, then set concurrency
    await mineru.wait_until_ready(timeout=180)
    num_workers = 8
    logger.info("Batch %d: %d files to process, %d workers", batch_id, len(to_process), num_workers)

    # 4. Resume support — to_process already excludes files with existing BatchFile records,
    # so always start from index 0 (dedup handles the "resume" logic)
    start_idx = 0

    raw_base = batch_dir / "raw"
    raw_base.mkdir(parents=True, exist_ok=True)

    # 5. File queue — each worker grabs one file at a time
    file_queue = asyncio.Queue()
    for idx in range(start_idx, len(to_process)):
        await file_queue.put(idx)

    total_to_process = len(to_process) - start_idx
    results_queue = asyncio.Queue()

    # Shared throttle: workers acquire before submitting to MinerU
    submit_semaphore = asyncio.Semaphore(num_workers)
    health_pause = asyncio.Event()
    health_pause.set()
    batch_cancelled = asyncio.Event()

    async def _health_watchdog():
        """Periodically check GPU health; pause submissions if GPUs go down."""
        consecutive_failures = 0
        while not file_queue.empty() or not all(t.done() for t in worker_tasks):
            try:
                healthy, total = await mineru.get_healthy_count()
                if total > 0 and healthy < total:
                    if health_pause.is_set():
                        logger.warning("Health watchdog: %d/%d GPUs healthy — pausing submissions", healthy, total)
                        health_pause.clear()
                    consecutive_failures = 0
                elif healthy == total and total > 0:
                    if not health_pause.is_set():
                        logger.info("Health watchdog: all %d GPUs recovered — resuming", total)
                        health_pause.set()
                    consecutive_failures = 0
                else:
                    consecutive_failures += 1
                    if consecutive_failures >= 3 and health_pause.is_set():
                        logger.warning("Health watchdog: MinerU unreachable %d times — pausing", consecutive_failures)
                        health_pause.clear()
            except Exception:
                consecutive_failures += 1
            await asyncio.sleep(15)

    async def _check_paused() -> bool:
        """Check if batch has been paused via API."""
        try:
            async with factory() as db:
                b = await db.get(Batch, batch_id)
                if b and b.status == "paused":
                    return True
        except Exception:
            pass
        return False

    async def _worker(worker_name: str):
        while True:
            if batch_cancelled.is_set():
                return
            try:
                f_idx = file_queue.get_nowait()
            except asyncio.QueueEmpty:
                return
            fp, file_hash = to_process[f_idx]

            # Guarantee results_queue gets a signal even on unexpected exceptions
            try:
                # Wait if health watchdog paused submissions
                if not health_pause.is_set():
                    logger.info("[%s] Waiting for GPU recovery before submitting %s", worker_name, fp.name)
                    await health_pause.wait()

                if batch_cancelled.is_set():
                    await results_queue.put(None)
                    return

                async with submit_semaphore:
                    logger.info("[%s] Processing file %d/%d: %s", worker_name, f_idx + 1, len(to_process), fp.name)
                    try:
                        task_id = await mineru.submit_task(fp)
                    except Exception as e:
                        logger.error("[%s] Submit failed for %s: %r", worker_name, fp.name, e)
                        try:
                            async with factory() as db:
                                db.add(BatchFile(
                                    batch_id=batch_id, file_id=None,
                                    filename=fp.name, status="failed",
                                    error_message=str(e)[:500],
                                ))
                                await db.execute(
                                    update(Batch).where(Batch.id == batch_id).values(
                                        failed_files=Batch.failed_files + 1,
                                        last_processed_chunk=f_idx + 1,
                                    )
                                )
                                await db.commit()
                        except Exception as db_err:
                            logger.error("[%s] DB update also failed: %r", worker_name, db_err)
                        await results_queue.put(None)
                        continue

                # Poll and download outside semaphore (doesn't consume MinerU capacity)
                try:
                    status = await mineru.poll_until_done(task_id)

                    if status["status"] == "failed":
                        err_msg = status.get("error") or status.get("message") or str(status)
                        logger.warning("[%s] MinerU failed for %s: %s", worker_name, fp.name, err_msg[:300])
                        async with factory() as db:
                            db.add(BatchFile(
                                batch_id=batch_id, file_id=None,
                                filename=fp.name, status="failed",
                                error_message=err_msg[:500] if err_msg else "MinerU task failed (no details)",
                            ))
                            await db.execute(
                                update(Batch).where(Batch.id == batch_id).values(
                                    failed_files=Batch.failed_files + 1,
                                    last_processed_chunk=f_idx + 1,
                                )
                            )
                            await db.commit()
                        await results_queue.put(None)
                        continue

                    zip_bytes = await mineru.download_result_zip(task_id)
                    await results_queue.put((f_idx, fp, file_hash, zip_bytes))

                except Exception as e:
                    logger.error("[%s] File %s failed: %r", worker_name, fp.name, e)
                    try:
                        async with factory() as db:
                            db.add(BatchFile(
                                batch_id=batch_id, file_id=None,
                                filename=fp.name, status="failed",
                                error_message=str(e)[:500],
                            ))
                            await db.execute(
                                update(Batch).where(Batch.id == batch_id).values(
                                    failed_files=Batch.failed_files + 1,
                                    last_processed_chunk=f_idx + 1,
                                )
                            )
                            await db.commit()
                    except Exception as db_err:
                        logger.error("[%s] DB update also failed: %r", worker_name, db_err)
                    await results_queue.put(None)

            except Exception as unhandled:
                logger.error("[%s] Unhandled exception for %s, signaling results_queue: %r", worker_name, fp.name, unhandled)
                await results_queue.put(None)

    await ws_manager.send_to_batch(batch_id, {
        "type": "chunk_progress",
        "chunk": start_idx,
        "total_chunks": len(to_process),
        "files_in_chunk": 1,
        "parallel": num_workers,
    })

    # Slow-start: launch workers in phases, verify health between phases
    # Skip ramp for small batches — no point waiting 90s for 16 files
    worker_tasks: list[asyncio.Task] = []
    if total_to_process <= 16:
        for i in range(num_workers):
            worker_tasks.append(asyncio.create_task(_worker(f"w-{i}")))
        logger.info("Small batch (%d files): launched all %d workers immediately", total_to_process, num_workers)
    else:
        ramp_schedule = [(2, 0), (4, 30), (num_workers, 60)]
        launched = 0
        for target, delay in ramp_schedule:
            if launched >= num_workers or file_queue.empty():
                break
            if delay > 0:
                logger.info("Slow-start: waiting %ds before launching more workers (%d→%d)", delay, launched, target)
                await asyncio.sleep(delay)
                healthy, total = await mineru.get_healthy_count()
                if total > 0 and healthy < total:
                    logger.warning("Slow-start: only %d/%d GPUs healthy after delay, waiting for recovery", healthy, total)
                    await mineru.wait_until_ready(timeout=120)
            while launched < min(target, num_workers):
                worker_tasks.append(asyncio.create_task(_worker(f"w-{launched}")))
                launched += 1
            logger.info("Slow-start: %d/%d workers launched", launched, num_workers)

    # Start health watchdog
    watchdog_task = asyncio.create_task(_health_watchdog())

    # 6. Concurrent post-processing pool
    post_semaphore = asyncio.Semaphore(4)
    post_tasks = []
    processed_counter = {"n": 0}

    async def _post_process_one(f_idx, fp, file_hash, zip_bytes):
        async with post_semaphore:
            await asyncio.to_thread(MineruService.extract_zip, zip_bytes, raw_base)
            del zip_bytes

            extracted_dirs = {d.name: d for d in raw_base.iterdir() if d.is_dir()}

            async with factory() as db:
                file_raw_dir = raw_base / fp.stem
                if not file_raw_dir.exists():
                    matched = None
                    for dname, dpath in extracted_dirs.items():
                        if dname == fp.stem or fp.stem.startswith(dname) or dname.startswith(fp.stem):
                            matched = dpath
                            break
                    if matched:
                        logger.info("Fuzzy matched '%s' -> '%s'", fp.stem, matched.name)
                        file_raw_dir = matched
                    else:
                        logger.error("No output dir for '%s'. Available: %s", fp.stem, list(extracted_dirs.keys()))
                        db.add(BatchFile(
                            batch_id=batch_id, file_id=None,
                            filename=fp.name, status="failed",
                            error_message="Output not found in ZIP",
                        ))
                        await db.execute(
                            update(Batch).where(Batch.id == batch_id).values(
                                failed_files=Batch.failed_files + 1,
                                last_processed_chunk=f_idx + 1,
                            )
                        )
                        await db.commit()
                        return

                try:
                    batch = await db.get(Batch, batch_id)
                    if not batch:
                        return
                    file_bucket = batch.file_bucket
                    original_obj_name = f"{uuid.uuid4()}{fp.suffix}"
                    await asyncio.to_thread(minio_service.upload_file, batch.file_bucket, original_obj_name, fp)

                    lit = LiteratureMetadata(
                        name=fp.name,
                        original_file_format=fp.suffix.lstrip("."),
                        original_file_hash=file_hash,
                        file_bucket=batch.file_bucket,
                        original_file_object_name=original_obj_name,
                    )
                    db.add(lit)
                    await db.flush()

                    file_result = await image_service.process_file_output(
                        file_id=lit.id,
                        raw_dir=file_raw_dir,
                        batch_dir=batch_dir,
                        file_bucket=batch.file_bucket,
                        db=db,
                    )

                    lit.text_md_object_name = file_result["text_md_object_name"]
                    lit.content_list_object_name = file_result["content_list_object_name"]
                    lit.content_list_local_path = file_result["content_list_local_path"]
                    lit.images_dir_local_path = file_result["images_dir_local_path"]

                    db.add(BatchFile(
                        batch_id=batch_id, file_id=lit.id,
                        filename=fp.name, status="processed",
                    ))
                    await db.execute(
                        update(Batch).where(Batch.id == batch_id).values(
                            processed_files=Batch.processed_files + 1,
                            last_processed_chunk=f_idx + 1,
                        )
                    )

                except Exception as e:
                    logger.error("Post-processing failed for %s in batch %d: %s", fp.name, batch_id, e)
                    db.add(BatchFile(
                        batch_id=batch_id, file_id=None,
                        filename=fp.name, status="failed",
                        error_message=str(e),
                    ))
                    await db.execute(
                        update(Batch).where(Batch.id == batch_id).values(
                            failed_files=Batch.failed_files + 1,
                            last_processed_chunk=f_idx + 1,
                        )
                    )

                await db.commit()

                # Re-read for accurate WS broadcast
                await db.refresh(batch)
                await ws_manager.send_to_batch(batch_id, {
                    "type": "file_status",
                    "filename": fp.name,
                    "processed": batch.processed_files or 0,
                    "failed": batch.failed_files or 0,
                    "skipped": batch.skipped_files or 0,
                    "total": batch.total_files or 0,
                })

            processed_counter["n"] += 1
            if processed_counter["n"] % num_workers == 0:
                await ws_manager.send_to_batch(batch_id, {
                    "type": "chunk_progress",
                    "chunk": start_idx + processed_counter["n"],
                    "total_chunks": len(to_process),
                    "files_in_chunk": 1,
                    "parallel": num_workers,
                })

    # Dispatcher: collect results and spawn concurrent post-processing
    for _ in range(total_to_process):
        result = await results_queue.get()
        if result is not None:
            f_idx, fp, file_hash, zip_bytes = result
            post_tasks.append(asyncio.create_task(_post_process_one(f_idx, fp, file_hash, zip_bytes)))

    # Wait for all post-processing to finish
    if post_tasks:
        await asyncio.gather(*post_tasks)
    await asyncio.gather(*worker_tasks)
    watchdog_task.cancel()
    await mineru.close()

    # 7. Batch complete — recount from actual records and set status
    async with factory() as db:
        batch = await db.get(Batch, batch_id)
        result = await db.execute(
            select(BatchFile.status, func.count(BatchFile.id))
            .where(BatchFile.batch_id == batch_id)
            .group_by(BatchFile.status)
        )
        counts = {row[0]: row[1] for row in result.all()}
        batch.processed_files = counts.get("processed", 0)
        batch.failed_files = counts.get("failed", 0)
        batch.skipped_files = counts.get("skipped", 0)

        if batch.failed_files > 0 and batch.processed_files == 0:
            batch.status = "failed"
        elif batch.failed_files > 0:
            batch.status = "partial"
        else:
            batch.status = "completed"
        await db.commit()

    await ws_manager.send_to_batch(batch_id, {"type": "batch_completed"})
    logger.info("Batch %d completed (processed=%s, failed=%s)", batch_id, batch.processed_files, batch.failed_files)
