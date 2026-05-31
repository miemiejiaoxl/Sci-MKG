import logging

from app.services.rag_instance_manager import rag_manager

logger = logging.getLogger(__name__)

CHINESE_ANSWER_PROMPT = "请用中文回答用户的问题。"


async def query(project_id: int, query_text: str, mode: str = "mix",
                multimodal_content: list | None = None,
                top_k: int = 60, chunk_top_k: int = 20,
                conversation_history: list | None = None,
                include_references: bool = True, user_prompt: str | None = None):
    rag = await rag_manager.get_rag(project_id)
    effective_prompt = user_prompt or CHINESE_ANSWER_PROMPT

    if multimodal_content:
        result = await rag.aquery_with_multimodal(
            query=query_text,
            multimodal_content=multimodal_content,
            mode=mode,
            user_prompt=effective_prompt,
        )
    else:
        result = await rag.aquery(
            query=query_text,
            mode=mode,
            top_k=top_k,
            chunk_top_k=chunk_top_k,
            conversation_history=conversation_history or [],
            include_references=include_references,
            user_prompt=effective_prompt,
            vlm_enhanced=False,
        )

    return result


async def query_multimodal(project_id: int, query_text: str, mode: str = "mix",
                           multimodal_content: list | None = None,
                           top_k: int = 60, chunk_top_k: int = 20,
                           conversation_history: list | None = None,
                           user_prompt: str | None = None):
    rag = await rag_manager.get_rag(project_id)
    result = await rag.aquery_with_multimodal(
        query=query_text,
        multimodal_content=multimodal_content or [],
        mode=mode,
        top_k=top_k,
        chunk_top_k=chunk_top_k,
        conversation_history=conversation_history or [],
        user_prompt=user_prompt,
    )
    return result


async def query_vlm_enhanced(project_id: int, query_text: str, mode: str = "mix",
                             top_k: int = 60, chunk_top_k: int = 20,
                             user_prompt: str | None = None):
    rag = await rag_manager.get_rag(project_id)
    result = await rag.aquery(
        query=query_text,
        mode=mode,
        top_k=top_k,
        chunk_top_k=chunk_top_k,
        user_prompt=user_prompt,
        vlm_enhanced=True,
    )
    return result


async def query_stream(project_id: int, query_text: str, mode: str = "mix",
                       top_k: int = 60, chunk_top_k: int = 20,
                       conversation_history: list | None = None,
                       user_prompt: str | None = None):
    rag = await rag_manager.get_rag(project_id)
    effective_prompt = user_prompt or CHINESE_ANSWER_PROMPT
    result = await rag.aquery(
        query=query_text,
        mode=mode,
        top_k=top_k,
        chunk_top_k=chunk_top_k,
        conversation_history=conversation_history or [],
        user_prompt=effective_prompt,
        stream=True,
        vlm_enhanced=False,
    )
    if isinstance(result, dict):
        llm_resp = result.get("llm_response", {})
        if llm_resp.get("is_streaming"):
            return llm_resp.get("response_iterator")
        content = llm_resp.get("content", str(result))
        async def _single():
            yield content
        return _single()
    if hasattr(result, "response_iterator") and result.response_iterator:
        return result.response_iterator
    # Fallback: wrap any non-iterable result as a single-yield async generator
    content = str(result) if not isinstance(result, str) else result
    async def _wrap():
        yield content
    return _wrap()


async def query_data(project_id: int, query_text: str, mode: str = "mix",
                     top_k: int = 60, chunk_top_k: int = 20):
    rag = await rag_manager.get_rag(project_id)
    result = await rag.aquery(
        query=query_text,
        mode=mode,
        top_k=top_k,
        chunk_top_k=chunk_top_k,
        only_need_context=True,
        vlm_enhanced=False,
    )
    return result
