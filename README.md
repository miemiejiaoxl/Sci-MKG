# Sci-MKG

科学文献多模态知识图谱平台 — 批量解析科学 PDF，构建知识图谱，提供图谱可视化与智能问答。

## 架构

```
┌─────────────┐      ┌──────────────┐      ┌──────────────┐
│   Frontend  │─────▶│   Backend    │─────▶│ MinerU Router│
│  React+Vite │      │   FastAPI    │      │  (GPU Server)│
└─────────────┘      └──────────────┘      └──────────────┘
                            │
              ┌─────────────┼─────────────┐
              ▼             ▼             ▼
         PostgreSQL     RabbitMQ       MinIO
                            │
                            ▼
                    ┌──────────────┐
                    │    Worker    │
                    │ RAGAnything  │
                    │  + LightRAG  │
                    └──────────────┘
```

## 功能

- **批次管理** — 上传 PDF 或指定服务器路径，MinerU 自动解析为 Markdown + 图片 + 结构化内容
- **知识图谱构建** — 基于 RAGAnything + LightRAG，支持多模态（图片/表格/公式）实体抽取
- **图谱可视化** — sigma.js + ForceAtlas2 力导向布局，节点点击查看详情和子图
- **智能问答** — 5 种检索模式（local/global/hybrid/naive/mix），SSE 流式响应
- **增量构建** — 仅处理新增数据源，支持断点续传
- **SHA-256 去重** — 相同文件不重复处理

## 快速开始

### 前置条件

- Python 3.12+
- Node.js 20+
- PostgreSQL 16+
- RabbitMQ 3+
- MinIO
- MinerU Router v3.1+（需 GPU 服务器）

### 安装

```bash
# 后端
cd backend
pip install -r requirements.txt
cp .env.example .env   # 编辑填入实际配置

# 数据库初始化
alembic upgrade head

# 启动后端（含 Worker）
python run_server.py

# 前端
cd web
npm install
npm run dev
```

访问 http://localhost:5173

### 配置

所有配置通过环境变量（`.env`）和 `backend/config.yaml` 管理。

`.env.example` 包含完整的配置模板，支持：
- 阿里云 DashScope（默认）
- OpenAI 兼容接口
- 本地 Ollama / vLLM / GPUStack 部署

## 项目结构

```
backend/
├── app/
│   ├── main.py              # FastAPI 入口，lifespan 启动 Worker
│   ├── worker.py            # RabbitMQ 消费者，PDF 解析调度
│   ├── models.py            # SQLAlchemy ORM 模型
│   ├── config.py            # 配置加载（YAML + env）
│   ├── database.py          # 异步数据库引擎
│   ├── routes/              # API 路由
│   │   ├── batches.py       # 批次管理
│   │   ├── projects.py      # 项目 + 图谱 + 问答
│   │   ├── files.py         # 文件预览/下载
│   │   └── library.py       # 文献库
│   └── services/            # 业务逻辑
│       ├── build_service.py       # 图谱构建编排
│       ├── rag_instance_manager.py # RAG 实例管理（LRU 缓存）
│       ├── graph_service.py       # 图谱 CRUD
│       ├── query_service.py       # RAG 问答
│       ├── mineru_service.py      # MinerU Router 客户端
│       └── image_service.py       # 图片提取 + MinIO 上传
├── config.yaml              # 模型/基础设施配置
├── alembic/                 # 数据库迁移
└── data/                    # 本地数据（.gitignore）
    ├── batches/{id}/        # 解析结果
    └── graphs/{id}/         # 图谱数据

web/
├── src/
│   ├── pages/               # 页面组件
│   ├── components/project/  # 项目详情标签页
│   └── api/client.ts        # Axios 实例
└── vite.config.ts
```

## API 概览

35 个端点（33 HTTP + 2 WebSocket）：

| 模块 | 说明 |
|------|------|
| `GET /api/health` | 健康检查 |
| `GET/POST /api/batches` | 批次列表/创建/上传 |
| `GET /api/files` | 文件列表/详情/预览 |
| `GET/POST /api/projects/{id}/...` | 项目 CRUD + 数据源 + 构建 + 图谱 + 问答 |
| `WS /ws/batches/{id}` | 批次处理进度 |
| `WS /ws/projects/{id}/build` | 图谱构建进度 |

## 技术栈

| 层 | 技术 |
|----|------|
| 前端 | React 19, Vite, Tailwind CSS v4, sigma.js, react-markdown |
| 后端 | FastAPI, SQLAlchemy 2.0 (async), asyncpg, aio-pika |
| 图谱 | RAGAnything 1.3, LightRAG 1.4, NetworkX |
| 基础设施 | PostgreSQL 16, RabbitMQ 3, MinIO, MinerU Router |
| AI 模型 | LLM + Embedding + Vision（OpenAI 兼容接口） |

## License

MIT
