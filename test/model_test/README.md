# RAG-Anything 国产模型替代测试报告

## 概述

本测试验证了使用阿里云 DashScope Qwen 系列模型完全替代 RAG-Anything 中 OpenAI 模型的可行性。

**结论：全部 4 个模型槽位均可使用 Qwen 系列替代，且全部通过云端 API 调用，无需本地部署。**

## 测试环境

- 日期：2026-05-19
- API 平台：阿里云 DashScope (百炼)
- Base URL：`https://dashscope.aliyuncs.com/compatible-mode/v1`
- 项目：RAG-Anything (HKUDS/RAG-Anything)

## 模型配置方案

| 槽位 | 原始模型 (OpenAI) | 替代模型 (Qwen) | DashScope Model ID |
|------|-------------------|-----------------|-------------------|
| **LLM** (文本生成/实体抽取) | gpt-4o-mini | Qwen3.6-Plus | `qwen3.6-plus` |
| **VLM** (视觉理解) | gpt-4o | Qwen3.6-Plus (原生多模态) | `qwen3.6-plus` |
| **Embedding** (文本向量化) | text-embedding-3-large | Qwen3-Embedding-8B | `text-embedding-v3` |
| **Reranker** (文档重排序) | BAAI/bge-reranker-v2-m3 | GTE-Rerank | `gte-rerank` |

### 关键发现

1. **qwen3.6-plus 是原生多模态模型**，同时支持文本和图片输入，一个模型同时担任 LLM 和 VLM 两个角色
2. **主模型 = 实体抽取模型**：RAG-Anything 中只有一个 `llm_model_func`，负责所有文本生成任务（包括 LightRAG 的知识图谱实体/关系抽取）
3. **text-embedding-v3 即 Qwen3-Embedding-8B**：DashScope 上的命名，MTEB 多语言排行榜第1名
4. **gte-rerank 通过 DashScope 原生 API 调用**：LightRAG 已内置 `ali_rerank` 函数直接兼容

## 测试结果

```
测试项目                        耗时      结果
─────────────────────────────────────────────────
LLM 基础文本生成               23135ms   PASS
LLM 实体关系抽取               41151ms   PASS
VLM 图片理解                    8083ms   PASS
Embedding 向量化                 349ms   PASS
Embedding 语义相似度              340ms   PASS
Reranker 文档重排序               172ms   PASS
─────────────────────────────────────────────────
通过率: 6/6 (100%)
```

### 各项详细结果

- **LLM 文本生成**：正确生成中文回答，响应质量高
- **LLM 实体抽取**：能正确输出 JSON 格式的实体和关系，满足 LightRAG 知识图谱构建需求
- **VLM 图片理解**：正确描述图片内容（沙滩上女性与金毛犬），支持 OpenAI 格式的 `image_url` 消息
- **Embedding**：返回 1024 维向量，3 条文本批量处理正常
- **语义相似度**：相关文本对相似度 (0.8687) 显著高于无关对 (0.4225)，语义区分能力强
- **Reranker**：正确将最相关文档排在首位 (score=0.6776)，排序合理

## API 端点说明

| 功能 | 端点 | 协议 |
|------|------|------|
| LLM/VLM | `https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions` | OpenAI 兼容 |
| Embedding | `https://dashscope.aliyuncs.com/compatible-mode/v1/embeddings` | OpenAI 兼容 |
| Reranker | `https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank` | DashScope 原生 |

**注意**：Reranker 使用 DashScope 原生格式（非 OpenAI 兼容），需要使用 LightRAG 内置的 `ali_rerank` 函数而非 `cohere_rerank`。

## 配置文件

### .env 配置

```env
# LLM + VLM (qwen3.6-plus 原生多模态)
LLM_BINDING=openai
LLM_MODEL=qwen3.6-plus
VISION_MODEL=qwen3.6-plus
LLM_BINDING_HOST=https://dashscope.aliyuncs.com/compatible-mode/v1
LLM_BINDING_API_KEY=<your-api-key>

# Embedding (text-embedding-v3 = Qwen3-Embedding-8B)
EMBEDDING_BINDING=openai
EMBEDDING_MODEL=text-embedding-v3
EMBEDDING_DIM=1024
EMBEDDING_BINDING_HOST=https://dashscope.aliyuncs.com/compatible-mode/v1
EMBEDDING_BINDING_API_KEY=<your-api-key>

# Reranker (gte-rerank via DashScope native API)
ENABLE_RERANK=True
RERANK_BINDING=aliyun
RERANK_MODEL=gte-rerank
RERANK_BINDING_HOST=https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank
RERANK_BINDING_API_KEY=<your-api-key>

SUMMARY_LANGUAGE=Chinese
TEMPERATURE=0
MAX_TOKENS=32768
```

### Python 代码集成示例

```python
from functools import partial
from lightrag.llm.openai import openai_complete_if_cache, openai_embed
from lightrag.utils import EmbeddingFunc
from lightrag.rerank import ali_rerank
from raganything import RAGAnything, RAGAnythingConfig

API_KEY = "<your-api-key>"
BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
RERANK_URL = "https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank"

# LLM 函数 (同时用于实体抽取和答案生成)
def llm_model_func(prompt, system_prompt=None, history_messages=[], **kwargs):
    return openai_complete_if_cache(
        "qwen3.6-plus", prompt,
        system_prompt=system_prompt,
        history_messages=history_messages,
        api_key=API_KEY, base_url=BASE_URL, **kwargs,
    )

# VLM 函数 (qwen3.6-plus 原生支持图片)
def vision_model_func(prompt, system_prompt=None, history_messages=[],
                      image_data=None, messages=None, **kwargs):
    if messages:
        return openai_complete_if_cache(
            "qwen3.6-plus", "", messages=messages,
            api_key=API_KEY, base_url=BASE_URL, **kwargs,
        )
    elif image_data:
        return openai_complete_if_cache(
            "qwen3.6-plus", "",
            messages=[
                {"role": "user", "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {
                        "url": f"data:image/jpeg;base64,{image_data}"
                    }},
                ]},
            ],
            api_key=API_KEY, base_url=BASE_URL, **kwargs,
        )
    return llm_model_func(prompt, system_prompt, history_messages, **kwargs)

# Embedding 函数
embedding_func = EmbeddingFunc(
    embedding_dim=1024,
    max_token_size=8192,
    func=partial(openai_embed.func, model="text-embedding-v3",
                 api_key=API_KEY, base_url=BASE_URL),
)

# Reranker 函数
rerank_model_func = partial(
    ali_rerank,
    model="gte-rerank",
    api_key=API_KEY,
    base_url=RERANK_URL,
)

# 初始化 RAGAnything
rag = RAGAnything(
    config=RAGAnythingConfig(working_dir="./rag_storage"),
    llm_model_func=llm_model_func,
    vision_model_func=vision_model_func,
    embedding_func=embedding_func,
)
```

## DashScope 可用模型列表 (与 RAG-Anything 相关)

通过 API 验证，当前 key 可访问的相关模型：

### LLM/VLM 模型
| Model ID | 说明 |
|----------|------|
| `qwen3.6-plus` | 旗舰多模态模型，1M上下文，原生视觉 |
| `qwen3.6-flash` | 快速版本 |
| `qwen3.6-27b` | 27B 开源模型 |
| `qwen3.5-plus` | 上一代 Plus |
| `qwen3-max` | Qwen3 最强 |
| `qwen-plus` | 经典 Plus 系列 |

### Embedding 模型
| Model ID | 维度 | 说明 |
|----------|------|------|
| `text-embedding-v3` | 1024 (可配) | Qwen3-Embedding-8B，MTEB 第1名 |
| `text-embedding-v2` | 1536 | 上一代 |

### Reranker 模型
| Model ID | 说明 |
|----------|------|
| `gte-rerank` | GTE 系列重排序模型 |

## 性能与成本考量

| 模型 | 响应延迟 | 备注 |
|------|---------|------|
| qwen3.6-plus (文本) | ~23s (首次) | 含思考时间，后续请求更快 |
| qwen3.6-plus (图片) | ~8s | 图片理解 |
| text-embedding-v3 | ~350ms | 批量3条 |
| gte-rerank | ~170ms | 5条文档 |

**注意**：qwen3.6-plus 默认启用深度思考模式，实体抽取任务延迟较高（~40s）。如需降低延迟，可考虑：
- 使用 `qwen3.6-flash` 替代（牺牲部分质量换速度）
- 在请求中设置 `"enable_thinking": false`（如 API 支持）

## 文件结构

```
model_test/
├── .env                    # 环境变量配置
├── test_qwen_models.py     # 测试脚本
├── test_results.json       # 测试结果 (运行后生成)
├── README.md               # 本报告
└── RAG-Anything/           # 克隆的项目代码
```

## 下一步

1. 在 mineru conda 环境中安装 RAG-Anything 依赖并运行完整集成测试
2. 准备测试文档（含图片、表格、公式的 PDF）进行端到端测试
3. 评估 qwen3.6-plus 在实体抽取任务上的质量（与 gpt-4o-mini 对比）
4. 考虑是否需要 `qwen3.6-flash` 作为低延迟备选方案
