import asyncio
import logging
from collections import OrderedDict
from functools import partial

from raganything import RAGAnything, RAGAnythingConfig
from lightrag.llm.openai import openai_complete_if_cache, openai_embed
from lightrag.utils import EmbeddingFunc

from app.config import get_config
from app.database import get_session_factory
from app.models import GraphProject

logger = logging.getLogger(__name__)


def resolve_model_config(project_cfg: dict | None, global_cfg: dict) -> dict:
    if not project_cfg:
        return dict(global_cfg)
    merged = dict(global_cfg)
    merged.update({k: v for k, v in project_cfg.items() if v})
    return merged


def make_llm_func(cfg: dict):
    return partial(
        openai_complete_if_cache,
        model=cfg["model"],
        base_url=cfg.get("base_url"),
        api_key=cfg.get("api_key"),
    )


def make_vision_func(cfg: dict):
    return partial(
        openai_complete_if_cache,
        model=cfg["model"],
        base_url=cfg.get("base_url"),
        api_key=cfg.get("api_key"),
    )


def make_embedding_func(cfg: dict) -> EmbeddingFunc:
    return EmbeddingFunc(
        embedding_dim=cfg.get("dimensions", 1536),
        max_token_size=8192,
        func=partial(
            openai_embed.func,
            model=cfg["model"],
            base_url=cfg.get("base_url"),
            api_key=cfg.get("api_key"),
        ),
    )


class RAGInstanceManager:
    def __init__(self, max_size: int = 10):
        self._cache: OrderedDict[int, RAGAnything] = OrderedDict()
        self._locks: dict[int, asyncio.Lock] = {}
        self._max_size = max_size

    async def get_rag(self, project_id: int) -> RAGAnything:
        if project_id in self._cache:
            self._cache.move_to_end(project_id)
            return self._cache[project_id]

        if project_id not in self._locks:
            self._locks[project_id] = asyncio.Lock()
        async with self._locks[project_id]:
            if project_id in self._cache:
                return self._cache[project_id]

            global_cfg = get_config()
            factory = get_session_factory()
            async with factory() as db:
                project = await db.get(GraphProject, project_id)
                if not project:
                    raise ValueError(f"Project {project_id} not found")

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

            if len(self._cache) >= self._max_size:
                _, old_rag = self._cache.popitem(last=False)
                if old_rag.lightrag:
                    try:
                        await old_rag.lightrag.finalize_storages()
                    except Exception:
                        pass

            self._cache[project_id] = rag
            return rag

    async def invalidate(self, project_id: int):
        if project_id in self._cache:
            old_rag = self._cache.pop(project_id)
            if old_rag.lightrag:
                try:
                    await old_rag.lightrag.finalize_storages()
                except Exception:
                    pass


rag_manager = RAGInstanceManager(max_size=10)
