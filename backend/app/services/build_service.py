import json
import logging
from pathlib import Path

from raganything import RAGAnything, RAGAnythingConfig
from lightrag.llm.openai import openai_complete_if_cache, openai_embed

from app.config import get_config
from app.database import get_session_factory
from app.models import GraphProject, ProjectSource, LiteratureMetadata
from app.services.rag_instance_manager import (
    rag_manager, resolve_model_config,
    make_llm_func, make_vision_func, make_embedding_func,
)
from app.services.ws_manager import manager as ws_manager

from sqlalchemy import select
from sqlalchemy.orm import joinedload

logger = logging.getLogger(__name__)


async def build_graph(project_id: int):
    global_cfg = get_config()
    factory = get_session_factory()

    async with factory() as db:
        project = await db.get(GraphProject, project_id)
        if not project:
            raise ValueError(f"Project {project_id} not found")

        # Fetch pending sources with file metadata
        result = await db.execute(
            select(ProjectSource, LiteratureMetadata)
            .join(LiteratureMetadata, ProjectSource.file_id == LiteratureMetadata.id)
            .where(
                ProjectSource.project_id == project_id,
                ProjectSource.insert_status == "pending",
            )
        )
        pending = result.all()

        if not pending:
            logger.info("No pending sources for project %d", project_id)
            return

        project.status = "building"
        project.build_progress = {"total": len(pending), "completed": 0, "current_file": None}
        await db.commit()

    # Build with a fresh RAG instance (not cached — build modifies data)
    llm_cfg = resolve_model_config(project.llm_config, global_cfg["llm"])
    emb_cfg = resolve_model_config(project.embedding_config, global_cfg["embedding"])
    vis_cfg = resolve_model_config(project.vision_config, global_cfg["vision"])
    default_entity_types = global_cfg.get("lightrag", {}).get("entity_types", [])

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
        },
    )

    completed = 0
    total = len(pending)
    node_count = 0
    edge_count = 0

    try:
        for ps, lit in pending:
            async with factory() as db:
                source = await db.get(ProjectSource, ps.id)
                source.insert_status = "processing"
                await db.commit()

            await ws_manager.send_to_project(project_id, {
                "type": "build_progress",
                "total": total,
                "completed": completed,
                "current_file": lit.name,
            })

            try:
                content_list = []
                if lit.content_list_local_path:
                    cl_path = Path(lit.content_list_local_path)
                    if cl_path.exists():
                        content_list = json.loads(cl_path.read_text(encoding="utf-8"))

                await rag.insert_content_list(
                    content_list=content_list,
                    file_path=lit.name,
                    doc_id=lit.original_file_hash,
                )

                async with factory() as db:
                    source = await db.get(ProjectSource, ps.id)
                    source.insert_status = "completed"
                    await db.commit()
                completed += 1

            except Exception as e:
                logger.error("Failed to insert %s into project %d: %s", lit.name, project_id, e)
                async with factory() as db:
                    source = await db.get(ProjectSource, ps.id)
                    source.insert_status = "failed"
                    source.error_message = str(e)[:500]
                    await db.commit()

        # Update graph stats
        node_count = 0
        edge_count = 0
        if rag.lightrag:
            graph_storage = rag.lightrag.chunk_entity_relation_graph
            if hasattr(graph_storage, '_graph') and graph_storage._graph is not None:
                node_count = graph_storage._graph.number_of_nodes()
                edge_count = graph_storage._graph.number_of_edges()

        async with factory() as db:
            project = await db.get(GraphProject, project_id)
            project.status = "ready"
            project.node_count = node_count
            project.edge_count = edge_count
            project.build_progress = {"total": total, "completed": completed}
            project.error_message = None
            await db.commit()

        await rag_manager.invalidate(project_id)

    except Exception as e:
        logger.error("Build failed for project %d: %s", project_id, e, exc_info=True)
        async with factory() as db:
            project = await db.get(GraphProject, project_id)
            project.status = "failed"
            project.error_message = str(e)[:500]
            await db.commit()
    finally:
        if rag.lightrag:
            try:
                await rag.lightrag.finalize_storages()
            except Exception:
                pass

    await ws_manager.send_to_project(project_id, {
        "type": "build_completed",
        "total": total,
        "completed": completed,
        "node_count": node_count,
        "edge_count": edge_count,
    })
