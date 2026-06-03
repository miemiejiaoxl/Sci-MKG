import asyncio
import logging
import os
import re
from collections import OrderedDict
from functools import partial

import numpy as np
from raganything import RAGAnything, RAGAnythingConfig
from lightrag.llm.openai import openai_complete_if_cache, openai_embed
from lightrag.utils import EmbeddingFunc

from app.config import get_config
from app.database import get_session_factory
from app.models import GraphProject

logger = logging.getLogger(__name__)

MAX_RETRIES = 8
RETRY_BASE_DELAY = 3.0
RETRY_MAX_DELAY = 120.0
LLM_TIMEOUT = int(os.getenv("LLM_TIMEOUT", "480"))
API_TIMEOUT = LLM_TIMEOUT
SKIP_EMBEDDING = os.getenv("SKIP_EMBEDDING", "").lower() in ("1", "true", "yes")

_ILLEGAL_XML_CHARS = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f]')


def _clean_llm_output(text):
    if isinstance(text, str):
        return _ILLEGAL_XML_CHARS.sub('', text)
    return text


async def _call_with_retry(func, *args, **kwargs):
    for attempt in range(MAX_RETRIES):
        try:
            return await func(*args, **kwargs)
        except Exception as e:
            err_str = str(e)
            is_retryable = any(k in err_str for k in (
                "429", "503", "500", "502", "throttl", "rate", "capacity",
                "timeout", "Timeout", "Connection", "connection",
                "ConnectError", "RemoteDisconnected", "ServerDisconnected",
            ))
            if not is_retryable or attempt == MAX_RETRIES - 1:
                raise
            delay = min(RETRY_BASE_DELAY * (2 ** attempt), RETRY_MAX_DELAY)
            logger.warning("API call failed (attempt %d/%d), retrying in %.1fs: %s",
                           attempt + 1, MAX_RETRIES, delay, err_str[:200])
            await asyncio.sleep(delay)


def resolve_model_config(project_cfg: dict | None, global_cfg: dict) -> dict:
    if not project_cfg:
        return dict(global_cfg)
    merged = dict(global_cfg)
    merged.update({k: v for k, v in project_cfg.items() if v})
    return merged


def make_llm_func(cfg: dict):
    model = cfg["model"]
    base_url = cfg.get("base_url")
    api_key = cfg.get("api_key")

    async def _llm_func(prompt, **kwargs):
        kwargs.setdefault("timeout", API_TIMEOUT)
        kwargs.setdefault("extra_body", {
            "chat_template_kwargs": {"enable_thinking": False},
        })
        result = await _call_with_retry(
            openai_complete_if_cache,
            model=model,
            prompt=prompt,
            base_url=base_url,
            api_key=api_key,
            **kwargs,
        )
        return _clean_llm_output(result)

    return _llm_func


def make_vision_func(cfg: dict):
    model = cfg["model"]
    base_url = cfg.get("base_url")
    api_key = cfg.get("api_key")

    async def _vision_func(prompt, **kwargs):
        image_data = kwargs.pop("image_data", None)
        kwargs.setdefault("timeout", API_TIMEOUT)
        if image_data:
            multimodal_prompt = [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_data}"}},
            ]
            result = await _call_with_retry(
                openai_complete_if_cache,
                model=model,
                prompt=multimodal_prompt,
                base_url=base_url,
                api_key=api_key,
                **kwargs,
            )
            return _clean_llm_output(result)
        result = await _call_with_retry(
            openai_complete_if_cache,
            model=model,
            prompt=prompt,
            base_url=base_url,
            api_key=api_key,
            **kwargs,
        )
        return _clean_llm_output(result)

    return _vision_func


def make_embedding_func(cfg: dict) -> EmbeddingFunc:
    if SKIP_EMBEDDING:
        dim = cfg.get("dimensions", 1536)
        logger.info("SKIP_EMBEDDING=true: using no-op embedding (dim=%d)", dim)

        async def _noop_embed(texts, **kwargs):
            return np.zeros((len(texts), dim), dtype=np.float32)

        return EmbeddingFunc(
            embedding_dim=dim,
            max_token_size=8192,
            func=_noop_embed,
        )

    return EmbeddingFunc(
        embedding_dim=cfg.get("dimensions", 1536),
        max_token_size=8192,
        send_dimensions=True,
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

        lock = self._locks.setdefault(project_id, asyncio.Lock())
        async with lock:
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
                evicted_id, old_rag = self._cache.popitem(last=False)
                self._locks.pop(evicted_id, None)
                if old_rag.lightrag:
                    try:
                        await old_rag.lightrag.finalize_storages()
                    except Exception:
                        pass

            self._cache[project_id] = rag
            # Eagerly initialize LightRAG so read operations (graph, query) work
            await rag._ensure_lightrag_initialized()
            return rag

    async def invalidate(self, project_id: int):
        self._locks.pop(project_id, None)
        if project_id in self._cache:
            old_rag = self._cache.pop(project_id)
            if old_rag.lightrag:
                try:
                    await old_rag.lightrag.finalize_storages()
                except Exception:
                    pass
            del old_rag
            import gc
            gc.collect()
            await asyncio.sleep(0.5)


rag_manager = RAGInstanceManager(max_size=10)
