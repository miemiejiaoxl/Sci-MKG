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

## 本地 GPU 部署测试 (GPUStack + vLLM)

### 环境

- 日期：2026-05-26
- 服务器：配置见 .env（GPUStack + vLLM 0.17）
- API 端点：`${LLM_BASE_URL}` (OpenAI 兼容)

### 部署的模型

| 模型名称 | 用途 |
|---------|------|
| `qwen3-embedding-8b-local` | 文本向量化 |
| `qwen3-reranker-8b` | 文档重排序 |
| `scithinker-30b` | LLM |
| `scijudge-30b` | LLM |
| `foamqwen3-8b-merged` | LLM |

### 问题：vLLM 不识别 Qwen3-Embedding-8B 的 MRL 支持

**现象**：请求中带 `dimensions` 参数时返回 400 错误：

```
Model "qwen3-embedding-8b-local" does not support matryoshka representation,
changing output dimensions will lead to poor results.
```

**原因**：vLLM（截至 0.17 版本）未自动检测 Qwen3-Embedding-8B 的 Matryoshka Representation Learning (MRL) 能力。这是一个[已知 bug (vllm#20899)](https://github.com/vllm-project/vllm/issues/20899)。

**解决方案**：在 GPUStack 模型部署的 **高级 → 后端参数** 中添加：

```
--hf-overrides '{"is_matryoshka": true}'
```

### 修复后测试结果

```
dimensions=1536  => SUCCESS, actual=1536
dimensions=1024  => SUCCESS, actual=1024
dimensions=512   => SUCCESS, actual=512
dimensions=None  => SUCCESS, actual=4096 (原始维度)
```

所有自定义维度均正常工作。

### 本地部署 vs 云端 API 对比

| 项目 | 本地 GPUStack | DashScope 云端 |
|------|-------------|---------------|
| Embedding 模型 | `qwen3-embedding-8b-local` | `text-embedding-v3` |
| 默认维度 | 4096 | 取决于 dimensions 参数 |
| 自定义维度 | 需加 `--hf-overrides` | 原生支持 |
| 延迟 | 更低（内网） | ~350ms |
| 成本 | GPU 电费 | 按 token 计费 |
| Reranker | `qwen3-reranker-8b`（本地） | `gte-rerank`（云端原生 API） |

### 本地部署配置 (.env)

```env
# 使用本地 GPUStack 部署的模型
LLM_BINDING=openai
LLM_MODEL=qwen3.6-plus
LLM_BINDING_HOST=https://dashscope.aliyuncs.com/compatible-mode/v1
LLM_BINDING_API_KEY=<dashscope-api-key>

# Embedding - 本地 GPU
EMBEDDING_BINDING=openai
EMBEDDING_MODEL=qwen3-embedding-8b-local
EMBEDDING_DIM=1536
EMBEDDING_BINDING_HOST=http://your-gpu-server/v1
EMBEDDING_BINDING_API_KEY=<your-gpustack-api-key>

# Reranker - 本地 GPU (需确认 API 格式兼容性)
ENABLE_RERANK=True
RERANK_MODEL=qwen3-reranker-8b
RERANK_BINDING_HOST=http://your-gpu-server/v1
RERANK_BINDING_API_KEY=<your-gpustack-api-key>
```

## 单卡极限压力测试 (2026-05-26)

### 测试环境

- 服务器：配置见 .env（GPUStack + vLLM 0.17）
- 平台：GPUStack + vLLM 0.17
- 测试脚本：`test_stress_limit.py`

### Qwen3-VL-8B-Instruct 并发极限

| 并发 | 成功率 | 总耗时 | 平均延迟 | 最大延迟 | 吞吐量 | Token速度 |
|------|--------|--------|----------|----------|--------|-----------|
| 1 | 1/1 | 2.9s | 2.9s | 2.9s | 0.35 r/s | 52 t/s |
| 4 | 4/4 | 3.5s | 3.4s | 3.5s | 1.16 r/s | 173 t/s |
| 8 | 8/8 | 4.1s | 3.9s | 4.1s | 1.95 r/s | 293 t/s |
| 16 | 16/16 | 5.4s | 4.9s | 5.4s | 2.97 r/s | 443 t/s |
| 32 | 32/32 | 7.3s | 6.4s | 7.3s | 4.37 r/s | 653 t/s |
| 64 | 64/64 | 12.3s | 9.4s | 12.3s | 5.20 r/s | 778 t/s |
| 96 | 70/96 | 20.8s | 11.8s | 20.7s | 3.37 r/s | 503 t/s |
| 128 | 47/128 | 20.0s | 9.2s | 20.0s | 2.35 r/s | 351 t/s |

**结论**：单卡 RTX 4090 上 Qwen3-VL-8B-Instruct 的最佳并发为 **64**（吞吐峰值 5.20 r/s, 778 tok/s），96 并发开始出现超时失败。推荐生产环境并发上限设为 **32-64**。

### Qwen3-Embedding-8B 并发极限 (dim=1536)

#### 单条文本并发 (batch_size=1)

| 并发 | 成功率 | 总耗时 | 平均延迟 | 最大延迟 | 文本速度 | Token速度 |
|------|--------|--------|----------|----------|----------|-----------|
| 1 | 1/1 | 1.2s | 1.16s | 1.16s | 0.9 t/s | 15 t/s |
| 4 | 4/4 | 0.1s | 0.05s | 0.05s | 62.3 t/s | 919 t/s |
| 8 | 8/8 | 0.1s | 0.07s | 0.08s | 82.8 t/s | 1087 t/s |
| 16 | 16/16 | 0.1s | 0.10s | 0.11s | 114.4 t/s | 1530 t/s |
| 32 | 32/32 | 0.2s | 0.15s | 0.18s | 137.4 t/s | 1837 t/s |
| 64 | 64/64 | 0.5s | 0.32s | 0.40s | 126.9 t/s | 1697 t/s |
| 128 | 128/128 | 0.8s | 0.54s | 0.66s | 158.1 t/s | 2115 t/s |
| 256 | 256/256 | 2.2s | 1.56s | 2.05s | 119.1 t/s | 1592 t/s |
| 512 | 512/512 | 13.7s | 12.64s | 13.00s | 37.5 t/s | 502 t/s |

#### 批量文本并发 (batch_size=8)

| 并发 | 成功率 | 总耗时 | 平均延迟 | 最大延迟 | 文本速度 | Token速度 |
|------|--------|--------|----------|----------|----------|-----------|
| 1 | 1/1 | 0.1s | 0.06s | 0.06s | 74.5 t/s | 978 t/s |
| 4 | 4/4 | 0.2s | 0.13s | 0.13s | 131.9 t/s | 1764 t/s |
| 8 | 8/8 | 0.3s | 0.15s | 0.15s | 200.1 t/s | 2676 t/s |
| 16 | 16/16 | 0.5s | 0.20s | 0.25s | 281.6 t/s | 3767 t/s |
| 32 | 32/32 | 0.8s | 0.35s | 0.47s | 309.4 t/s | 4138 t/s |
| 64 | 64/64 | 1.4s | 0.59s | 0.84s | 375.2 t/s | 5018 t/s |
| 128 | 128/128 | 2.3s | 0.97s | 1.51s | 440.2 t/s | 5888 t/s |

#### 批量文本并发 (batch_size=16)

| 并发 | 成功率 | 总耗时 | 平均延迟 | 最大延迟 | 文本速度 | Token速度 |
|------|--------|--------|----------|----------|----------|-----------|
| 1 | 1/1 | 0.2s | 0.07s | 0.07s | 98.4 t/s | 1316 t/s |
| 4 | 4/4 | 0.4s | 0.16s | 0.16s | 179.7 t/s | 2403 t/s |
| 8 | 8/8 | 0.5s | 0.20s | 0.24s | 257.3 t/s | 3441 t/s |
| 16 | 16/16 | 0.9s | 0.34s | 0.41s | 290.4 t/s | 3884 t/s |
| 32 | 32/32 | 1.3s | 0.51s | 0.76s | 395.6 t/s | 5291 t/s |
| 64 | 64/64 | 2.3s | 0.93s | 1.47s | 447.6 t/s | 5986 t/s |

**结论**：Embedding 模型在单卡上极其强悍，512 并发仍然 100% 成功。最佳吞吐配置为 **batch_size=16, 并发=64**（447.6 text/s, 5986 tok/s）或 **batch_size=8, 并发=128**（440.2 text/s, 5888 tok/s）。推荐生产环境使用 batch_size=8~16，并发 32~128。

### 生产环境推荐配置

| 模型 | 推荐并发 | 推荐 batch_size | 预期吞吐 |
|------|----------|-----------------|----------|
| Qwen3-VL-8B-Instruct | 32~64 | N/A | 4~5 r/s, 650~780 tok/s |
| Qwen3-Embedding-8B (dim=1536) | 32~128 | 8~16 | 300~450 text/s, 4000~6000 tok/s |
| Qwen3.5-27B (图谱抽取) | 32~96 | N/A | 0.33~0.64 r/s, 510~962 output tok/s |

### Qwen3.5-27B 图谱抽取并发极限

测试条件：输入 ~1200 tokens 科学文本，实体关系抽取任务（JSON输出，max_tokens=2000），关闭思考模式。
测试脚本：`test_kg_concurrency_limit.py`

| 并发 | 成功率 | 总耗时 | 平均延迟 | 最大延迟 | 吞吐量 | 输出tok/s | 输入tok/s |
|------|--------|--------|----------|----------|--------|-----------|-----------|
| 1 | 1/1 | 141.7s | 141.7s | 141.7s | 0.01 r/s | 14 | 2 |
| 2 | 2/2 | 64.9s | 58.2s | 64.9s | 0.03 r/s | 55 | 11 |
| 4 | 4/4 | 67.6s | 54.5s | 67.6s | 0.06 r/s | 95 | 20 |
| 8 | 8/8 | 74.5s | 59.5s | 74.5s | 0.11 r/s | 169 | 37 |
| 12 | 12/12 | 78.4s | 60.9s | 78.4s | 0.15 r/s | 234 | 53 |
| 16 | 16/16 | 81.5s | 64.8s | 81.5s | 0.20 r/s | 309 | 68 |
| 24 | 24/24 | 88.4s | 68.4s | 88.4s | 0.27 r/s | 408 | 93 |
| 32 | 32/32 | 96.8s | 77.2s | 96.8s | 0.33 r/s | 510 | 114 |
| 48 | 48/48 | 109.8s | 86.6s | 109.8s | 0.44 r/s | 662 | 150 |
| 64 | 64/64 | 124.6s | 99.7s | 124.6s | 0.51 r/s | 785 | 176 |
| 96 | 96/96 | 151.1s | 121.9s | 151.1s | 0.64 r/s | 962 | 218 |
| 128 | 128/128 | 178.4s | 145.4s | 178.4s | **0.72 r/s** | **1085** | 246 |
| 192 | 179/192 | 300.6s | 206.5s | 296.6s | 0.60 r/s | 883 | 204 |
| 256 | 159/256 | 301.0s | 206.6s | 300.8s | 0.53 r/s | 759 | 181 |

**结论**：Qwen3.5-27B 在本地单卡部署下，图谱抽取任务的吞吐峰值在 **128 并发**（0.72 req/s, 1085 output tok/s），192 并发开始出现超时失败（7%失败率），256 并发失败率达 38%。单请求延迟较高（单并发 141.7s），因为输出 token 数多（~2000 tokens/请求）。推荐生产环境并发设为 **32~96**，在延迟可接受（<2min）的前提下最大化吞吐。

## 知识图谱实体抽取质量对比 (2026-05-26)

### 测试目的

对比 Qwen3.5 系列不同规模模型在知识图谱实体/关系抽取任务上的质量差距，评估是否可以用开源小模型替代官方 Plus 模型。

### 测试条件

- 关闭思考模式 (`enable_thinking=false`)
- 4 个科学文本样本（材料科学、深度学习、生物医学、天体物理）
- 模拟 LightRAG 实体抽取 prompt，要求输出 JSON 格式的实体和关系
- 评分维度：实体数量、关系数量、类型正确性、描述完整性
- 测试脚本：`test_kg_extraction_compare.py`

### 对比模型

| 模型 | 参数量 | 类型 | DashScope Model ID |
|------|--------|------|-------------------|
| Qwen3.5-27B | 27B (dense) | 开源可本地部署 | `qwen3.5-27b` |
| Qwen3.5-397B-A17B | 397B总/17B激活 (MoE) | 开源可本地部署 | `qwen3.5-397b-a17b` |
| Qwen3.5-Plus | 未公开 | 官方闭源 | `qwen3.5-plus` |

### 测试结果

| 模型 | 平均延迟 | 平均实体数 | 平均关系数 | JSON成功率 | 总得分 |
|------|----------|-----------|-----------|-----------|--------|
| **Qwen3.5-27B** | **57.6s** | 13.2 | 12.8 | 100% | **274.0** |
| Qwen3.5-397B-A17B | 103.0s | **14.0** | **14.2** | 100% | **278.5** |
| Qwen3.5-Plus (官方) | 95.6s | 12.8 | 12.8 | 100% | 270.0 |

### 各样本详细得分

| 样本 | Qwen3.5-27B | Qwen3.5-397B-A17B | Qwen3.5-Plus |
|------|-------------|-------------------|--------------|
| 材料科学 | 72.5 (59s) | 72.5 (112s) | 72.5 (108s) |
| 深度学习 | 66.5 (56s) | 66.0 (102s) | 65.5 (84s) |
| 生物医学 | 67.5 (58s) | 68.5 (90s) | 65.5 (91s) |
| 天体物理 | 67.5 (57s) | 71.5 (107s) | 66.5 (100s) |

### 结论

1. **三个模型质量几乎无差距**：总得分 270~278.5，差异仅 3%，在实体抽取任务上表现一致
2. **Qwen3.5-27B 速度最快**：平均 57.6s，比 Plus 快 40%，比 397B 快 44%
3. **Qwen3.5-397B-A17B 略优**：在复杂样本（天体物理）上多抽取了几个实体/关系
4. **Qwen3.5-Plus 并无明显优势**：官方闭源模型在此任务上未展现出超越开源模型的能力

**推荐**：对于知识图谱实体抽取任务，**Qwen3.5-27B 是最佳性价比选择**——质量与 Plus 持平，速度快近一倍，且可本地部署（单卡 RTX 4090 可运行）。如追求极致质量可选 397B-A17B（需多卡）。

## 下一步

1. 在 mineru conda 环境中安装 RAG-Anything 依赖并运行完整集成测试
2. 准备测试文档（含图片、表格、公式的 PDF）进行端到端测试
3. 评估 qwen3.6-plus 在实体抽取任务上的质量（与 gpt-4o-mini 对比）
4. 测试本地 `qwen3-reranker-8b` 的 API 格式兼容性（vLLM score API vs Cohere 格式）
5. 考虑是否需要 `qwen3.6-flash` 作为低延迟备选方案
