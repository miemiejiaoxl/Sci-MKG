# MinerU 处理架构分析报告

## 概述

MinerU 是一个外部 GPU 加速的文档解析服务（基于 FastAPI，版本 3.1.11），负责将 PDF、DOCX、PPTX 等格式转换为 Markdown + 结构化内容。系统使用一个 **Router（路由器）** 在 8 个 GPU 后端之间进行负载均衡，每个 GPU 支持 3 个并发请求（总计 24 并发容量）。

## 架构图

```
┌─────────────┐     ┌──────────┐     ┌─────────────────┐     ┌──────────────────┐
│  前端 Web   │────▶│ FastAPI  │────▶│   RabbitMQ      │────▶│     Worker       │
│  上传文件   │     │  Routes  │     │  sci_mkg_tasks  │     │  process_batch() │
└─────────────┘     └──────────┘     └─────────────────┘     └────────┬─────────┘
                                                                       │
                         ┌─────────────────────────────────────────────┘
                         ▼
              ┌─────────────────────┐
              │   MinerU Router     │
              │  (单一入口端点)      │
              └──────────┬──────────┘
                         │ 负载均衡
          ┌──────────────┼──────────────┐
          ▼              ▼              ▼
    ┌──────────┐   ┌──────────┐   ┌──────────┐
    │  GPU-0   │   │  GPU-1   │   │ GPU-2~7  │
    │ (3并发)  │   │ (3并发)  │   │ (3并发)  │
    └──────────┘   └──────────┘   └──────────┘
```

## 核心组件

### 1. 配置 (`backend/config.yaml`)

```yaml
mineru:
  router_url: "${MINERU_ROUTER_URL}"   # 如 http://your-gpu-server:9502
  timeout: 600                          # 单任务超时 600 秒
  poll_interval: 3                      # 轮询间隔 3 秒
```

支持 `router_url`（单字符串）和 `router_urls`（列表），当前仅使用第一个条目。

### 2. MineruService (`backend/app/services/mineru_service.py`)

异步 HTTP 客户端，封装 MinerU Router REST API。

#### 健康检查

| 方法 | 说明 |
|------|------|
| `health_check()` | `GET /health`，返回各 GPU 状态 |
| `get_healthy_count()` | 返回 `(healthy, total)` GPU 数量 |
| `get_max_concurrent()` | 读取最大并发数（默认 24） |
| `wait_until_ready(timeout=120)` | 每 5s 轮询直到所有 GPU 就绪 |

#### 任务生命周期

| 方法 | 说明 |
|------|------|
| `submit_task(file_path)` | `POST /tasks` 上传文件，请求返回 md/images/content_list（ZIP 格式） |
| `poll_until_done(task_id)` | 每 3s 轮询 `GET /tasks/{task_id}` 直到完成或失败 |
| `download_result_zip(task_id)` | `GET /tasks/{task_id}/result` 下载 ZIP 结果 |
| `extract_zip(zip_bytes, raw_dir)` | 解压并展平 `hybrid_auto/` 子目录层级 |

### 3. Worker (`backend/app/worker.py`)

从 RabbitMQ 消费任务，执行 `process_batch()` 流水线。

## 处理流程

### 文档提交

```
1. 客户端上传文件 → POST /api/batches
2. 文件保存到 data/batches/{batch_id}/original/
3. 创建 Batch 记录（PostgreSQL），status="queued"
4. 发布消息到 RabbitMQ 队列 sci_mkg_tasks（支持优先级 0-3）
```

### Worker 处理流水线

```
1. 收集文件 — 从 original/ 目录或服务器路径
2. 去重 — SHA-256 哈希校验，重复文件标记为 "skipped"
3. 等待 GPU 就绪 — wait_until_ready(timeout=180)
4. 并发设置 — 硬编码 num_workers=8
5. 慢启动 — 分阶段启动: 2 → 4 → 8 workers（间隔 30s、60s）
6. 健康监控 — 后台每 15s 检查 GPU 健康状态
7. Worker 循环:
   ├─ 获取 submit_semaphore（限制 8 并发提交）
   ├─ submit_task() → 获得 task_id
   ├─ 释放 semaphore
   ├─ poll_until_done()（不占用信号量槽位）
   ├─ download_result_zip()
   └─ 放入 results_queue
8. 后处理（max 4 并发）:
   ├─ 解压 ZIP 到 data/batches/{id}/raw/
   ├─ 模糊匹配目录名与源文件名
   ├─ 上传原始文件到 MinIO
   ├─ 创建 LiteratureMetadata 记录
   ├─ 处理图片和 content_list
   └─ 创建 BatchFile 记录，status="processed"
9. 批次完成 — 统计结果，设置 completed/partial/failed 状态
```

### 并发控制模型

```
┌─────────────────────────────────────────────────┐
│           submit_semaphore (8 slots)             │
│  控制同时向 MinerU 提交的文件数                    │
├─────────────────────────────────────────────────┤
│           post_semaphore (4 slots)              │
│  控制同时进行后处理的文件数                        │
└─────────────────────────────────────────────────┘
```

设计要点：`submit_semaphore` 仅覆盖上传阶段，轮询和下载在信号量外进行，因此 8 个文件可同时在 MinerU 处理中，而更早的结果已在后处理。

## 错误处理与重试

| 层级 | 机制 |
|------|------|
| 提交 (502/503) | 10 次重试，线性退避 15s × 次数 |
| 提交 (超时/连接错误) | 同上 10 次重试 |
| 轮询 (502/503) | 容忍最多 20 次瞬态错误 |
| 轮询超时 | 600s 后返回 `failed` |
| GPU 健康降级 | 健康监控暂停所有新提交，恢复后继续 |
| 后处理异常 | 捕获异常，BatchFile.status="failed" |
| 批次级失败 | 部分成功 → `partial`，全部失败 → `failed` |
| 启动恢复 | 中断的 `processing` 批次在 Worker 重启时自动恢复 |

## 系统集成

| 组件 | 作用 |
|------|------|
| **RabbitMQ** | 解耦 HTTP 请求与处理，支持优先级队列，Worker 自动重连 |
| **MinIO** | 存储原始文件和解析输出（Markdown、content_list），对象名为 UUID |
| **PostgreSQL** | Batch、BatchFile、LiteratureMetadata 模型跟踪状态 |
| **WebSocket** | 广播 `file_status`、`chunk_progress`、`batch_completed` 事件 |
| **ImageService** | 处理 MinerU 输出中的图片提取和上传 |

## Router 架构

MinerU Router 是一个**单一入口端点**，内部负载均衡到 8 个 GPU 后端（`local-gpu-0` 到 `local-gpu-7`）。客户端只需与一个 URL 交互。

`GET /health` 响应暴露每个 GPU 的 `servers` 数组，Worker 用此信息：
- 统计健康/总计 GPU 数量
- GPU 异常时暂停提交
- GPU 恢复时继续处理

配置支持 `router_urls` 列表（多路由器联邦），但当前未启用。

## 关键设计决策

1. **ZIP 响应格式** — 图片作为实际文件返回而非 base64，避免大文档的内存膨胀
2. **信号量分离** — 提交和后处理独立控制并发，最大化吞吐量
3. **慢启动机制** — 避免瞬间打满 GPU，分阶段 2→4→8 启动
4. **模糊目录匹配** — 处理 MinerU 输出目录名与输入文件名不完全一致的情况
5. **去重机制** — SHA-256 哈希避免重复处理相同文件
6. **优雅降级** — GPU 故障时暂停而非失败，恢复后自动继续
