import logging

from lightrag import QueryParam

from app.services.rag_instance_manager import rag_manager

logger = logging.getLogger(__name__)


def _build_query_param(mode: str = "mix", top_k: int = 60, chunk_top_k: int = 20,
                       conversation_history: list | None = None,
                       include_references: bool = True,
                       user_prompt: str | None = None, **overrides) -> QueryParam:
    return QueryParam(
        mode=mode,
        top_k=top_k,
        chunk_top_k=chunk_top_k,
        conversation_history=conversation_history or [],
        include_references=include_references,
        user_prompt=user_prompt,
        **overrides,
    )


async def query(project_id: int, query_text: str, mode: str = "mix",
                multimodal_content: list | None = None,
                top_k: int = 60, chunk_top_k: int = 20,
                conversation_history: list | None = None,
                include_references: bool = True, user_prompt: str | None = None):
    rag = await rag_manager.get_rag(project_id)
    param = _build_query_param(
        mode=mode, top_k=top_k, chunk_top_k=chunk_top_k,
        conversation_history=conversation_history,
        include_references=include_references,
        user_prompt=user_prompt,
    )

    if multimodal_content:
        result = await rag.aquery_with_multimodal(
            query=query_text,
            multimodal_content=multimodal_content,
            param=param,
        )
    else:
        result = await rag.aquery(query=query_text, param=param)

    return result


async def query_stream(project_id: int, query_text: str, mode: str = "mix",
                       top_k: int = 60, chunk_top_k: int = 20,
                       conversation_history: list | None = None,
                       user_prompt: str | None = None):
    rag = await rag_manager.get_rag(project_id)
    param = _build_query_param(
        mode=mode, top_k=top_k, chunk_top_k=chunk_top_k,
        conversation_history=conversation_history,
        user_prompt=user_prompt, stream=True,
    )
    result = await rag.aquery(query=query_text, param=param)
    return result


async def query_data(project_id: int, query_text: str, mode: str = "mix",
                     top_k: int = 60, chunk_top_k: int = 20):
    rag = await rag_manager.get_rag(project_id)
    param = _build_query_param(
        mode=mode, top_k=top_k, chunk_top_k=chunk_top_k,
        only_need_context=True,
    )
    result = await rag.aquery(query=query_text, param=param)
    return result
