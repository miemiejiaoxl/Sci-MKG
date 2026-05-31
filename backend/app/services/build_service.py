import asyncio
import json
import logging
import os
import re
import time
from pathlib import Path

from raganything import RAGAnything, RAGAnythingConfig

from app.config import get_config
from app.database import get_session_factory
from app.models import GraphProject, ProjectSource, LiteratureMetadata
from app.services.rag_instance_manager import (
    rag_manager, resolve_model_config,
    make_llm_func, make_vision_func, make_embedding_func,
)
from app.services.ws_manager import manager as ws_manager

from sqlalchemy import select

logger = logging.getLogger(__name__)

_build_semaphore = asyncio.Semaphore(1)

MULTIMODAL_TYPES = {"image", "table", "chart", "equation"}
REF_PATTERN = re.compile(
    r"^\s*(References|Bibliography|参考文献|REFERENCES|Works Cited)\s*$",
    re.IGNORECASE,
)

DOC_TIMEOUT = int(os.getenv("BUILD_DOC_TIMEOUT", "1800"))
MULTIMODAL_DOC_CONCURRENCY = int(os.getenv("MULTIMODAL_DOC_CONCURRENCY", "5"))
VL_MAX_CONCURRENT = int(os.getenv("VL_MAX_CONCURRENT", "32"))


def _get_build_config() -> dict:
    cfg = get_config()
    build_cfg = cfg.get("build", {})

    def _int(key, env_key, default):
        val = build_cfg.get(key, "")
        if val and str(val).isdigit():
            return int(val)
        return int(os.getenv(env_key, str(default)))

    return {
        "llm_max_async": _int("llm_max_concurrent", "LLM_MAX_CONCURRENT", 32),
        "embedding_max_async": _int("embedding_max_concurrent", "EMBEDDING_MAX_CONCURRENT", 64),
        "embedding_batch_size": _int("embedding_batch_size", "EMBEDDING_BATCH_SIZE", 16),
        "max_parallel_insert": _int("concurrency", "BUILD_CONCURRENCY", 4),
    }


def _filter_content_list(content_list: list) -> list:
    filtered = [
        item for item in content_list
        if item.get("type", "text") == "text" or item.get("type") in MULTIMODAL_TYPES
    ]

    result = []
    in_references = False
    for item in filtered:
        if item.get("type", "text") == "text":
            text = item.get("text", "") or item.get("content", "")
            if REF_PATTERN.match(text.strip()):
                in_references = True
                continue
            if in_references:
                continue
        result.append(item)
    return result


async def build_graph(project_id: int):
    global_cfg = get_config()
    factory = get_session_factory()

    async with factory() as db:
        project = await db.get(GraphProject, project_id)
        if not project:
            raise ValueError(f"Project {project_id} not found")

        result = await db.execute(
            select(ProjectSource, LiteratureMetadata)
            .join(LiteratureMetadata, ProjectSource.file_id == LiteratureMetadata.id)
            .where(
                ProjectSource.project_id == project_id,
                ProjectSource.insert_status.in_(["pending", "failed"]),
            )
        )
        pending = result.all()

        # If no pending/failed sources but graph is empty, reset all to pending
        if not pending and (project.node_count or 0) == 0:
            from sqlalchemy import update
            await db.execute(
                update(ProjectSource)
                .where(
                    ProjectSource.project_id == project_id,
                    ProjectSource.insert_status == "completed",
                )
                .values(insert_status="pending", error_message=None)
            )
            await db.commit()
            result = await db.execute(
                select(ProjectSource, LiteratureMetadata)
                .join(LiteratureMetadata, ProjectSource.file_id == LiteratureMetadata.id)
                .where(
                    ProjectSource.project_id == project_id,
                    ProjectSource.insert_status == "pending",
                )
            )
            pending = result.all()
            if pending:
                logger.info("Reset %d completed sources to pending (graph was empty)", len(pending))

        if not pending:
            logger.info("No pending sources for project %d", project_id)
            project.status = "ready" if (project.node_count or 0) > 0 else "created"
            await db.commit()
            return

        project.status = "queued"
        project.build_progress = {"total": len(pending), "completed": 0, "current_file": None}
        await db.commit()

    await ws_manager.send_to_project(project_id, {
        "type": "build_status", "status": "queued",
        "message": "等待其他构建任务完成...",
    })

    async with _build_semaphore:
        async with factory() as db:
            project = await db.get(GraphProject, project_id)
            project.status = "building"
            await db.commit()

        await ws_manager.send_to_project(project_id, {
            "type": "build_status", "status": "building",
        })

        await _do_build(project_id, pending, global_cfg, factory)


async def _do_build(project_id: int, pending: list, global_cfg: dict, factory):
    async with factory() as db:
        project = await db.get(GraphProject, project_id)

    llm_cfg = resolve_model_config(project.llm_config, global_cfg["llm"])
    emb_cfg = resolve_model_config(project.embedding_config, global_cfg["embedding"])
    vis_cfg = resolve_model_config(project.vision_config, global_cfg["vision"])
    default_entity_types = global_cfg.get("lightrag", {}).get("entity_types", [])
    relation_types = global_cfg.get("lightrag", {}).get("relation_types", [])

    _original_prompt = None
    if relation_types:
        from lightrag.prompt import PROMPTS
        _original_prompt = PROMPTS["entity_extraction_system_prompt"]
        relation_hint = (
            "\n9.  **Relationship Type Guidance:**\n"
            "    *   When extracting relationships, prefer using the following relationship keywords "
            f"when applicable: {', '.join(relation_types)}. "
            "You may use other keywords if none of these fit the relationship.\n"
        )
        if "Relationship Type Guidance" not in _original_prompt:
            PROMPTS["entity_extraction_system_prompt"] = _original_prompt.replace(
                "8.  **Completion Signal:**",
                relation_hint + "\n8.  **Completion Signal:**",
            )

    build_cfg = _get_build_config()
    logger.info(
        "Building project %d: %d sources, llm_max_async=%d, embedding_max_async=%d, "
        "embedding_batch=%d, max_parallel_insert=%d",
        project_id, len(pending),
        build_cfg["llm_max_async"], build_cfg["embedding_max_async"],
        build_cfg["embedding_batch_size"], build_cfg["max_parallel_insert"],
    )

    rag = RAGAnything(
        config=RAGAnythingConfig(working_dir=project.working_dir),
        llm_model_func=make_llm_func(llm_cfg),
        vision_model_func=make_vision_func(vis_cfg),
        embedding_func=make_embedding_func(emb_cfg),
        lightrag_kwargs={
            "addon_params": {
                "entity_types": project.entity_types or default_entity_types,
                "language": project.language or "Chinese",
            },
            "chunk_token_size": global_cfg.get("lightrag", {}).get("chunk_token_size", 1200),
            "chunk_overlap_token_size": global_cfg.get("lightrag", {}).get("chunk_overlap_token_size", 100),
            "llm_model_max_async": build_cfg["llm_max_async"],
            "embedding_func_max_async": build_cfg["embedding_max_async"],
            "embedding_batch_num": build_cfg["embedding_batch_size"],
            "max_parallel_insert": build_cfg["max_parallel_insert"],
        },
    )

    # Reset LightRAG doc tracking before initialization.
    # LightRAG is just a tool — our system manages document lifecycle.
    # Only keep "processed" entries (successfully built into graph);
    # remove everything else so pending docs can be re-inserted cleanly.
    try:
        working = Path(project.working_dir)
        doc_status_path = working / "kv_store_doc_status.json"
        if doc_status_path.exists():
            raw = doc_status_path.read_text(encoding="utf-8")
            doc_data = json.loads(raw) if raw.strip() else {}
            keep = {k: v for k, v in doc_data.items() if v.get("status") == "processed"}
            removed = len(doc_data) - len(keep)
            if removed > 0:
                logger.info("Resetting LightRAG doc_status: keeping %d processed, removing %d others",
                            len(keep), removed)
                doc_status_path.write_text(json.dumps(keep, ensure_ascii=False, indent=2), encoding="utf-8")
                # Also clean full_docs to match — only keep entries for processed docs
                full_docs_path = working / "kv_store_full_docs.json"
                if full_docs_path.exists():
                    fd_raw = full_docs_path.read_text(encoding="utf-8")
                    fd_data = json.loads(fd_raw) if fd_raw.strip() else {}
                    fd_keep = {k: v for k, v in fd_data.items() if k in keep}
                    full_docs_path.write_text(json.dumps(fd_keep, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        logger.warning("Failed to reset LightRAG doc_status: %s", e)

    init_result = await rag._ensure_lightrag_initialized()
    if isinstance(init_result, dict) and not init_result.get("success", True):
        raise RuntimeError(f"LightRAG initialization failed: {init_result.get('error')}")

    completed = 0
    total = len(pending)
    node_count = 0
    edge_count = 0
    failed_count = 0
    build_start = time.time()
    batch_size = build_cfg["max_parallel_insert"]
    batch_num = 0
    final_status = "failed"
    error_msg = None

    async def _push_source_status(source_id: int, file_name: str, status: str, error: str | None = None):
        msg = {"type": "source_update", "source_id": source_id, "file_name": file_name, "status": status}
        if error:
            msg["error"] = error[:200]
        await ws_manager.send_to_project(project_id, msg)

    async def _load_content_list(lit) -> list | None:
        if not lit.content_list_local_path:
            return None
        cl_path = Path(lit.content_list_local_path)
        if not cl_path.exists():
            return None
        raw = await asyncio.to_thread(cl_path.read_text, encoding="utf-8")
        data = json.loads(raw)
        return _filter_content_list(data) if data else None

    def _extract_text(content_list: list) -> str:
        """Extract text content from content_list (same logic as RAGAnything's separate_content)."""
        parts = [
            item.get("text", "")
            for item in content_list
            if item.get("type", "text") == "text" and item.get("text", "").strip()
        ]
        return "\n\n".join(parts)

    try:
        # Process in batches — call lightrag.ainsert with multiple docs at once
        for batch_start in range(0, total, batch_size):
            batch_items = pending[batch_start:batch_start + batch_size]
            batch_num = batch_start // batch_size + 1
            total_batches = (total + batch_size - 1) // batch_size

            # Pre-load and prepare batch
            batch_docs = []  # (source_id, file_name, text, content_list)
            for ps, lit in batch_items:
                content_list = await _load_content_list(lit)
                if not content_list:
                    logger.warning("Empty content_list for %s, marking completed", lit.name)
                    async with factory() as db:
                        source = await db.get(ProjectSource, ps.id)
                        if source:
                            source.insert_status = "completed"
                            source.error_message = "empty content_list"
                            await db.commit()
                    completed += 1
                    continue

                text = _extract_text(content_list)
                if not text.strip():
                    logger.warning("No text content in %s, marking completed", lit.name)
                    async with factory() as db:
                        source = await db.get(ProjectSource, ps.id)
                        if source:
                            source.insert_status = "completed"
                            source.error_message = "no text content"
                            await db.commit()
                    completed += 1
                    continue

                batch_docs.append((ps.id, lit.name, text, content_list))

            if not batch_docs:
                continue

            # Mark all as processing
            for source_id, file_name, _, _ in batch_docs:
                async with factory() as db:
                    source = await db.get(ProjectSource, source_id)
                    if source:
                        source.insert_status = "processing"
                        await db.commit()
                await _push_source_status(source_id, file_name, "processing")

            file_names = [d[1] for d in batch_docs]
            logger.info("[Batch %d/%d] Inserting %d docs: %s",
                        batch_num, total_batches, len(batch_docs),
                        ", ".join(file_names))

            await ws_manager.send_to_project(project_id, {
                "type": "build_progress",
                "total": total,
                "completed": completed,
                "failed": failed_count,
                "current_file": " | ".join(file_names),
            })

            batch_start_time = time.time()
            try:
                # Batch insert: pass all texts to lightrag.ainsert at once
                # LightRAG internally uses max_parallel_insert to process them in parallel
                texts = [d[2] for d in batch_docs]
                fps = [d[1] for d in batch_docs]

                await asyncio.wait_for(
                    rag.lightrag.ainsert(
                        input=texts,
                        file_paths=fps,
                    ),
                    timeout=DOC_TIMEOUT * len(batch_docs),
                )

                batch_elapsed = time.time() - batch_start_time
                logger.info("[Batch %d/%d] Text insertion done in %.1fs (%.1fs/doc)",
                            batch_num, total_batches, batch_elapsed,
                            batch_elapsed / len(batch_docs))

                # Check per-doc status from LightRAG's internal doc_status
                # Distinguish: duplicates → skip, VDB failures → warn but continue
                failed_in_lightrag = set()
                skipped_duplicates = set()
                current_batch_files = set(d[1] for d in batch_docs)
                try:
                    from lightrag.base import DocStatus as LRDocStatus
                    failed_docs = await rag.lightrag.doc_status.get_docs_by_status(
                        LRDocStatus.FAILED
                    )
                    if failed_docs:
                        for _did, dinfo in failed_docs.items():
                            fp = getattr(dinfo, 'file_path', '') or ''
                            if not fp or fp not in current_batch_files:
                                continue
                            meta = getattr(dinfo, 'metadata', None) or {}
                            if isinstance(meta, dict) and meta.get('is_duplicate'):
                                skipped_duplicates.add(fp)
                            else:
                                failed_in_lightrag.add(fp)
                except Exception:
                    pass

                if skipped_duplicates:
                    logger.info("[Batch %d/%d] %d docs skipped (duplicate content): %s",
                                batch_num, total_batches, len(skipped_duplicates),
                                ", ".join(list(skipped_duplicates)[:5]))

                if failed_in_lightrag:
                    logger.warning("[Batch %d/%d] %d docs had VDB/embedding failures (non-fatal): %s",
                                   batch_num, total_batches, len(failed_in_lightrag),
                                   ", ".join(list(failed_in_lightrag)[:5]))

                # Multimodal: process all docs concurrently (方案2+3)
                # VL_MAX_CONCURRENT is the GLOBAL VL capacity — divide among concurrent docs
                original_max_parallel = getattr(rag.lightrag, 'max_parallel_insert', 10)
                vl_per_doc = max(2, VL_MAX_CONCURRENT // MULTIMODAL_DOC_CONCURRENCY)
                rag.lightrag.max_parallel_insert = vl_per_doc

                mm_semaphore = asyncio.Semaphore(MULTIMODAL_DOC_CONCURRENCY)
                docs_with_mm = [d for d in batch_docs if any(
                    item.get("type", "text") != "text" for item in d[3]
                )]
                logger.info("[Batch %d/%d] Multimodal phase: %d docs, doc_concurrency=%d, vl_total=%d, vl_per_doc=%d",
                            batch_num, total_batches, len(docs_with_mm),
                            MULTIMODAL_DOC_CONCURRENCY, VL_MAX_CONCURRENT, vl_per_doc)

                per_doc_mm_timeout = 600

                async def _process_doc_multimodal(src_id, fname, txt, cl):
                    multimodal_items = [
                        item for item in cl
                        if item.get("type", "text") != "text"
                    ]
                    if not multimodal_items or not hasattr(rag, '_process_multimodal_content'):
                        return
                    async with mm_semaphore:
                        try:
                            doc_id = None
                            if hasattr(rag, '_generate_content_based_doc_id'):
                                doc_id = rag._generate_content_based_doc_id(cl)
                            if doc_id:
                                await asyncio.wait_for(
                                    rag._process_multimodal_content(
                                        multimodal_items, fname, doc_id
                                    ),
                                    timeout=per_doc_mm_timeout,
                                )
                        except asyncio.TimeoutError:
                            logger.warning("Multimodal timed out for %s after %ds, skipping", fname, per_doc_mm_timeout)
                        except Exception as e:
                            logger.warning("Multimodal processing failed for %s: %s", fname, e)

                mm_timeout = per_doc_mm_timeout * min(len(docs_with_mm), MULTIMODAL_DOC_CONCURRENCY) + 60
                try:
                    await asyncio.wait_for(
                        asyncio.gather(*[
                            _process_doc_multimodal(sid, fn, t, cl)
                            for sid, fn, t, cl in batch_docs
                        ]),
                        timeout=mm_timeout,
                    )
                except asyncio.TimeoutError:
                    logger.warning("[Batch %d/%d] Multimodal phase timed out after %ds, continuing",
                                   batch_num, total_batches, mm_timeout)

                rag.lightrag.max_parallel_insert = original_max_parallel

                # Mark docs based on their actual outcome
                for source_id, file_name, _, _ in batch_docs:
                    async with factory() as db:
                        source = await db.get(ProjectSource, source_id)
                        if source:
                            if file_name in skipped_duplicates:
                                source.insert_status = "completed"
                                source.error_message = "skipped: duplicate content"
                                completed += 1
                            elif file_name in failed_in_lightrag:
                                source.insert_status = "completed"
                                source.error_message = "VDB upsert partial failure (graph data intact)"
                                completed += 1
                            else:
                                source.insert_status = "completed"
                                completed += 1
                            await db.commit()
                    await _push_source_status(source_id, file_name, "completed")

            except asyncio.TimeoutError:
                batch_elapsed = time.time() - batch_start_time
                logger.error("[Batch %d/%d] TIMEOUT after %.0fs — aborting build",
                             batch_num, total_batches, batch_elapsed)
                err_msg = f"Batch timeout after {int(batch_elapsed)}s"
                for source_id, file_name, _, _ in batch_docs:
                    async with factory() as db:
                        source = await db.get(ProjectSource, source_id)
                        if source:
                            source.insert_status = "failed"
                            source.error_message = err_msg
                            await db.commit()
                    await _push_source_status(source_id, file_name, "failed", err_msg)
                    failed_count += 1
                break

            except Exception as e:
                batch_elapsed = time.time() - batch_start_time
                logger.error("[Batch %d/%d] Failed after %.1fs — aborting build: %s",
                             batch_num, total_batches, batch_elapsed, e, exc_info=True)
                err_msg = str(e)[:500]
                for source_id, file_name, _, _ in batch_docs:
                    async with factory() as db:
                        source = await db.get(ProjectSource, source_id)
                        if source:
                            source.insert_status = "failed"
                            source.error_message = err_msg
                            await db.commit()
                    await _push_source_status(source_id, file_name, "failed", err_msg)
                    failed_count += 1
                break

            # Progress persist after each batch
            async with factory() as db:
                project = await db.get(GraphProject, project_id)
                project.build_progress = {
                    "total": total, "completed": completed,
                    "failed": failed_count, "current_batch": batch_num,
                }
                await db.commit()

        total_elapsed = time.time() - build_start
        logger.info("Build loop done for project %d: %d/%d succeeded, %d failed, %.1fs total (%.1fs/doc avg)",
                    project_id, completed, total, failed_count, total_elapsed,
                    total_elapsed / max(completed + failed_count, 1))

        if rag.lightrag:
            graph_storage = rag.lightrag.chunk_entity_relation_graph
            if hasattr(graph_storage, '_graph') and graph_storage._graph is not None:
                node_count = graph_storage._graph.number_of_nodes()
                edge_count = graph_storage._graph.number_of_edges()

        logger.info("Graph stats for project %d: %d nodes, %d edges", project_id, node_count, edge_count)

        error_msg = None
        if failed_count > 0:
            final_status = "failed"
            error_msg = f"Build stopped: {failed_count} docs failed in batch {batch_num}"
            # Only the failed batch's sources are marked failed (done in except block above).
            # Remaining pending sources stay pending for resume on next build.
        elif node_count > 0:
            final_status = "ready"
        else:
            final_status = "failed"
            error_msg = "Build completed but no graph data produced"

        async with factory() as db:
            project = await db.get(GraphProject, project_id)
            project.status = final_status
            project.node_count = node_count
            project.edge_count = edge_count
            project.build_progress = {"total": total, "completed": completed, "failed": failed_count}
            project.error_message = error_msg
            await db.commit()

        await rag_manager.invalidate(project_id)

    except Exception as e:
        logger.error("Build failed for project %d: %s", project_id, e, exc_info=True)
        error_msg = str(e)[:500]
        async with factory() as db:
            project = await db.get(GraphProject, project_id)
            project.status = "failed"
            project.error_message = error_msg
            project.build_progress = {"total": total, "completed": completed, "failed": failed_count}
            await db.commit()
        # Only mark currently-processing sources as failed; leave pending ones for resume
        from sqlalchemy import update
        async with factory() as db:
            await db.execute(
                update(ProjectSource)
                .where(
                    ProjectSource.project_id == project_id,
                    ProjectSource.insert_status == "processing",
                )
                .values(insert_status="failed", error_message=str(e)[:200])
            )
            await db.commit()
    finally:
        if _original_prompt is not None:
            from lightrag.prompt import PROMPTS
            PROMPTS["entity_extraction_system_prompt"] = _original_prompt

        try:
            if rag.lightrag:
                await rag.lightrag.finalize_storages()
        except Exception:
            pass

    await ws_manager.send_to_project(project_id, {
        "type": "build_completed",
        "status": final_status,
        "total": total,
        "completed": completed,
        "failed": failed_count,
        "node_count": node_count,
        "edge_count": edge_count,
        "error_message": error_msg,
    })
