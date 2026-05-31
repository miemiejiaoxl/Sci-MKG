"""
RAG-Anything 国产模型替代测试脚本
测试 DashScope API 下 Qwen 系列模型在 RAG-Anything 各槽位的可用性

测试项目:
1. LLM (qwen3.6-plus) - 文本生成 / 实体抽取
2. VLM (qwen3.6-plus) - 多模态图片理解
3. Embedding (text-embedding-v3 / Qwen3-Embedding-8B) - 文本向量化
4. Reranker (gte-rerank) - 文档重排序
"""

import asyncio
import json
import os
import time
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

sys.path.append(str(Path(__file__).parent / "RAG-Anything"))

import aiohttp

API_KEY = os.environ.get("DASHSCOPE_API_KEY", "")
BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
RERANK_URL = "https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank"

if not API_KEY:
    print("ERROR: DASHSCOPE_API_KEY not set. Create test/model_test/.env with DASHSCOPE_API_KEY=sk-xxx")
    sys.exit(1)

HEADERS = {
    "Authorization": f"Bearer {API_KEY}",
    "Content-Type": "application/json",
}

results = []


def record(test_name, success, detail="", latency=0):
    status = "PASS" if success else "FAIL"
    results.append({
        "test": test_name,
        "status": status,
        "detail": detail,
        "latency_ms": round(latency * 1000),
    })
    print(f"  [{status}] {test_name} ({round(latency*1000)}ms) - {detail[:80]}")


async def test_llm_basic():
    """测试1: LLM 基础文本生成"""
    print("\n=== 测试1: LLM 基础文本生成 (qwen3.6-plus) ===")
    payload = {
        "model": "qwen3.6-plus",
        "messages": [{"role": "user", "content": "用一句话解释什么是知识图谱"}],
        "max_tokens": 200,
        "temperature": 0,
    }
    start = time.time()
    async with aiohttp.ClientSession() as session:
        async with session.post(f"{BASE_URL}/chat/completions", headers=HEADERS, json=payload) as resp:
            latency = time.time() - start
            if resp.status == 200:
                data = await resp.json()
                content = data["choices"][0]["message"]["content"]
                record("LLM基础文本生成", True, content[:60], latency)
            else:
                err = await resp.text()
                record("LLM基础文本生成", False, f"HTTP {resp.status}: {err[:60]}", latency)


async def test_llm_entity_extraction():
    """测试2: LLM 实体关系抽取能力 (模拟 LightRAG 的核心功能)"""
    print("\n=== 测试2: LLM 实体关系抽取 (qwen3.6-plus) ===")
    prompt = """从以下文本中抽取实体和关系，以JSON格式输出。

文本: "清华大学位于北京市海淀区，由梅贻琦于1911年创建，是中国顶尖的研究型大学。"

请输出格式:
{"entities": [{"name": "...", "type": "..."}], "relations": [{"source": "...", "target": "...", "relation": "..."}]}"""

    payload = {
        "model": "qwen3.6-plus",
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 500,
        "temperature": 0,
    }
    start = time.time()
    async with aiohttp.ClientSession() as session:
        async with session.post(f"{BASE_URL}/chat/completions", headers=HEADERS, json=payload) as resp:
            latency = time.time() - start
            if resp.status == 200:
                data = await resp.json()
                content = data["choices"][0]["message"]["content"]
                has_entities = "entities" in content and "relations" in content
                record("LLM实体关系抽取", has_entities,
                       "JSON结构正确" if has_entities else content[:60], latency)
            else:
                err = await resp.text()
                record("LLM实体关系抽取", False, f"HTTP {resp.status}", latency)


async def test_vlm_image():
    """测试3: VLM 多模态图片理解"""
    print("\n=== 测试3: VLM 多模态图片理解 (qwen3.6-plus) ===")
    payload = {
        "model": "qwen3.6-plus",
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": "描述这张图片的内容，用中文回答，一句话即可。"},
                {"type": "image_url", "image_url": {
                    "url": "https://dashscope.oss-cn-beijing.aliyuncs.com/images/dog_and_girl.jpeg"
                }},
            ],
        }],
        "max_tokens": 200,
    }
    start = time.time()
    async with aiohttp.ClientSession() as session:
        async with session.post(f"{BASE_URL}/chat/completions", headers=HEADERS, json=payload) as resp:
            latency = time.time() - start
            if resp.status == 200:
                data = await resp.json()
                content = data["choices"][0]["message"]["content"]
                record("VLM图片理解", bool(content), content[:60], latency)
            else:
                err = await resp.text()
                record("VLM图片理解", False, f"HTTP {resp.status}: {err[:60]}", latency)


async def test_embedding():
    """测试4: Embedding 文本向量化"""
    print("\n=== 测试4: Embedding 文本向量化 (text-embedding-v3) ===")
    payload = {
        "model": "text-embedding-v3",
        "input": [
            "知识图谱是一种结构化的语义知识库",
            "机器学习是人工智能的一个子领域",
            "深度学习使用多层神经网络",
        ],
        "dimensions": 1024,
    }
    start = time.time()
    async with aiohttp.ClientSession() as session:
        async with session.post(f"{BASE_URL}/embeddings", headers=HEADERS, json=payload) as resp:
            latency = time.time() - start
            if resp.status == 200:
                data = await resp.json()
                embeddings = data["data"]
                dim = len(embeddings[0]["embedding"])
                count = len(embeddings)
                record("Embedding向量化", dim == 1024 and count == 3,
                       f"返回{count}个向量, 维度={dim}", latency)
            else:
                err = await resp.text()
                record("Embedding向量化", False, f"HTTP {resp.status}: {err[:60]}", latency)


async def test_embedding_similarity():
    """测试5: Embedding 语义相似度验证"""
    print("\n=== 测试5: Embedding 语义相似度验证 ===")
    payload = {
        "model": "text-embedding-v3",
        "input": [
            "人工智能改变了世界",
            "AI技术正在变革全球",
            "今天天气很好适合出去玩",
        ],
        "dimensions": 1024,
    }
    start = time.time()
    async with aiohttp.ClientSession() as session:
        async with session.post(f"{BASE_URL}/embeddings", headers=HEADERS, json=payload) as resp:
            latency = time.time() - start
            if resp.status == 200:
                data = await resp.json()
                vecs = [item["embedding"] for item in data["data"]]
                sim_01 = sum(a * b for a, b in zip(vecs[0], vecs[1]))
                sim_02 = sum(a * b for a, b in zip(vecs[0], vecs[2]))
                correct = sim_01 > sim_02
                record("Embedding语义相似度", correct,
                       f"相关对相似度={sim_01:.4f} > 无关对={sim_02:.4f}" if correct
                       else f"语义区分失败: {sim_01:.4f} vs {sim_02:.4f}", latency)
            else:
                record("Embedding语义相似度", False, "请求失败", latency)


async def test_reranker():
    """测试6: Reranker 文档重排序"""
    print("\n=== 测试6: Reranker 文档重排序 (gte-rerank) ===")
    payload = {
        "model": "gte-rerank",
        "input": {
            "query": "什么是知识图谱的实体关系抽取",
            "documents": [
                "实体关系抽取是从非结构化文本中识别实体及其之间关系的NLP任务",
                "今天的天气预报显示明天会下雨",
                "知识图谱通过三元组(头实体,关系,尾实体)来表示知识",
                "Python是一种流行的编程语言",
                "命名实体识别(NER)是信息抽取的基础步骤",
            ],
        },
        "parameters": {"top_n": 3, "return_documents": True},
    }
    start = time.time()
    async with aiohttp.ClientSession() as session:
        async with session.post(RERANK_URL, headers=HEADERS, json=payload) as resp:
            latency = time.time() - start
            if resp.status == 200:
                data = await resp.json()
                rerank_results = data.get("output", {}).get("results", [])
                if rerank_results:
                    top_idx = rerank_results[0]["index"]
                    top_score = rerank_results[0]["relevance_score"]
                    correct = top_idx in [0, 2, 4]
                    detail = f"Top1: doc[{top_idx}] score={top_score:.4f}, 共返回{len(rerank_results)}条"
                    record("Reranker文档重排序", correct, detail, latency)
                else:
                    record("Reranker文档重排序", False, "返回结果为空", latency)
            else:
                err = await resp.text()
                record("Reranker文档重排序", False, f"HTTP {resp.status}: {err[:60]}", latency)


async def test_lightrag_compatibility():
    """测试7: 验证 LightRAG ali_rerank 兼容性"""
    print("\n=== 测试7: LightRAG ali_rerank 兼容性验证 ===")
    try:
        from lightrag.rerank import ali_rerank
        start = time.time()
        result = await ali_rerank(
            query="知识图谱构建方法",
            documents=[
                "知识图谱通过实体识别和关系抽取来构建",
                "今天股市大涨",
                "图数据库Neo4j常用于存储知识图谱",
            ],
            top_n=2,
            api_key=API_KEY,
            model="gte-rerank",
            base_url=RERANK_URL,
        )
        latency = time.time() - start
        if result and len(result) > 0:
            record("LightRAG ali_rerank兼容", True,
                   f"返回{len(result)}条, top_score={result[0].get('relevance_score', 'N/A')}", latency)
        else:
            record("LightRAG ali_rerank兼容", False, "返回空结果", latency)
    except Exception as e:
        record("LightRAG ali_rerank兼容", False, str(e)[:60], 0)


async def test_raganything_init():
    """测试8: RAGAnything 初始化验证"""
    print("\n=== 测试8: RAGAnything 初始化验证 ===")
    try:
        from functools import partial
        from lightrag.llm.openai import openai_complete_if_cache, openai_embed
        from lightrag.utils import EmbeddingFunc
        from raganything import RAGAnything, RAGAnythingConfig

        config = RAGAnythingConfig(working_dir="./test_rag_storage")

        def llm_model_func(prompt, system_prompt=None, history_messages=[], **kwargs):
            return openai_complete_if_cache(
                "qwen3.6-plus", prompt,
                system_prompt=system_prompt,
                history_messages=history_messages,
                api_key=API_KEY,
                base_url=BASE_URL,
                **kwargs,
            )

        def vision_model_func(prompt, system_prompt=None, history_messages=[],
                              image_data=None, messages=None, **kwargs):
            if messages:
                return openai_complete_if_cache(
                    "qwen3.6-plus", "", system_prompt=None,
                    history_messages=[], messages=messages,
                    api_key=API_KEY, base_url=BASE_URL, **kwargs,
                )
            elif image_data:
                return openai_complete_if_cache(
                    "qwen3.6-plus", "", system_prompt=None,
                    history_messages=[],
                    messages=[
                        {"role": "system", "content": system_prompt} if system_prompt else None,
                        {"role": "user", "content": [
                            {"type": "text", "text": prompt},
                            {"type": "image_url", "image_url": {
                                "url": f"data:image/jpeg;base64,{image_data}"
                            }},
                        ]},
                    ],
                    api_key=API_KEY, base_url=BASE_URL, **kwargs,
                )
            else:
                return llm_model_func(prompt, system_prompt, history_messages, **kwargs)

        embedding_func = EmbeddingFunc(
            embedding_dim=1024,
            max_token_size=8192,
            func=partial(
                openai_embed.func,
                model="text-embedding-v3",
                api_key=API_KEY,
                base_url=BASE_URL,
            ),
        )

        start = time.time()
        rag = RAGAnything(
            config=config,
            llm_model_func=llm_model_func,
            vision_model_func=vision_model_func,
            embedding_func=embedding_func,
        )
        latency = time.time() - start
        record("RAGAnything初始化", True, "成功创建实例", latency)
    except Exception as e:
        record("RAGAnything初始化", False, str(e)[:80], 0)


async def main():
    print("=" * 60)
    print("RAG-Anything 国产模型替代测试")
    print("全部使用阿里云 DashScope Qwen 系列")
    print("=" * 60)
    print(f"\nAPI Base: {BASE_URL}")
    print(f"LLM/VLM: qwen3.6-plus")
    print(f"Embedding: text-embedding-v3 (Qwen3-Embedding-8B)")
    print(f"Reranker: gte-rerank")
    print("=" * 60)

    await test_llm_basic()
    await test_llm_entity_extraction()
    await test_vlm_image()
    await test_embedding()
    await test_embedding_similarity()
    await test_reranker()
    await test_lightrag_compatibility()
    await test_raganything_init()

    print("\n" + "=" * 60)
    print("测试结果汇总")
    print("=" * 60)
    passed = sum(1 for r in results if r["status"] == "PASS")
    failed = sum(1 for r in results if r["status"] == "FAIL")
    print(f"\n总计: {len(results)} 项测试, {passed} 通过, {failed} 失败\n")

    for r in results:
        icon = "+" if r["status"] == "PASS" else "x"
        print(f"  [{icon}] {r['test']:<25} {r['latency_ms']:>6}ms  {r['detail'][:50]}")

    print("\n" + "=" * 60)

    with open("test_results.json", "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print("详细结果已保存到 test_results.json")

    return 0 if failed == 0 else 1


if __name__ == "__main__":
    exit_code = asyncio.run(main())
    sys.exit(exit_code)
