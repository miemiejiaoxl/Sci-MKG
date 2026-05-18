# Sci-MKG — 科学文献多模态知识图谱平台

批量解析科学文献（PDF/DOC/PPT），构建多模态知识图谱，支持图谱可视化与智能问答。

## 架构

```
┌─────────┐     ┌──────────┐     ┌────────────┐
│ Frontend │────▶│ Backend  │────▶│ MinerU     │
│ React    │     │ FastAPI  │     │ Router     │
└─────────┘     └──────────┘     └────────────┘
                     │
          ┌──────────┼──────────┐
          ▼          ▼          ▼
     PostgreSQL   RabbitMQ    MinIO
                     │
                     ▼
              ┌────────────┐
              │   Worker   │
              │ RAGAnything│
              │ + LightRAG │
              └────────────┘
```

## 快速开始

### 前置条件

- Python 3.12+ (推荐 conda)
- Node.js 20+
- PostgreSQL 16+
- RabbitMQ 3+
- MinIO
- MinerU Router v3.1+ (GPU 服务器)

### 本地开发

```bash
# 1. 创建 conda 环境
conda create -n sci-mkg python=3.12 -y
conda activate sci-mkg

# 2. 安装后端依赖
cd backend
pip install -r requirements.txt

# 3. 配置环境变量
cp .env.example .env
# 编辑 .env 填入 API Key

# 4. 数据库迁移
alembic upgrade head

# 5. 启动后端
uvicorn app.main:app --reload --port 8000

# 6. 启动前端（新终端）
cd web
npm install
npm run dev
```

访问 http://localhost:5173

### Docker 部署

```bash
# 1. 配置环境变量
cp backend/.env.example backend/.env.docker
# 编辑 .env.docker 填入 API Key

# 2. 启动所有服务
docker compose up -d

# 3. 数据库迁移
docker compose exec backend alembic upgrade head
```

访问 http://localhost

## 配置

### 环境变量 (.env)

| 变量 | 说明 | 示例 |
|------|------|------|
| LLM_API_KEY | LLM 模型 API Key | sk-xxx |
| LLM_BASE_URL | LLM 模型 Base URL | https://dashscope.aliyuncs.com/compatible-mode/v1 |
| EMBEDDING_API_KEY | Embedding 模型 API Key | sk-xxx |
| EMBEDDING_BASE_URL | Embedding 模型 Base URL | 同上 |
| VISION_API_KEY | Vision 模型 API Key | sk-xxx |
| VISION_BASE_URL | Vision 模型 Base URL | 同上 |

### config.yaml

基础设施连接、模型名称、LightRAG 参数等在 `backend/config.yaml` 中配置。

## 功能

### 批次管理
- 上传 PDF/DOC/PPT 文件或指定服务器路径
- MinerU Router 自动解析为 Markdown + 图片 + content_list
- SHA-256 文件去重
- WebSocket 实时进度推送

### 知识图谱
- 基于 RAG-Anything + LightRAG 构建多模态知识图谱
- 支持增量构建（仅处理新增数据源）
- 实体/关系 CRUD 操作
- 子图查询与可视化

### 智能问答
- 5 种检索模式：local / global / hybrid / naive / mix
- 支持多模态问答（图片理解）
- SSE 流式响应
- 对话历史上下文

## API

后端提供 35 个端点（33 HTTP + 2 WebSocket）：

| 模块 | 端点数 | 说明 |
|------|--------|------|
| /api/health, /api/settings | 2 | 系统健康检查与配置 |
| /api/batches | 4 | 批次 CRUD |
| /api/files | 4 | 文件列表/详情/预览/下载 |
| /api/projects | 23 | 项目 CRUD + 数据源 + 构建 + 图谱 + 问答 |
| /ws/batches/{id} | 1 | 批次处理进度 |
| /ws/projects/{id}/build | 1 | 图谱构建进度 |

## 技术栈

**后端**: FastAPI, SQLAlchemy 2.0 (async), asyncpg, aio-pika, RAGAnything, LightRAG, MinIO SDK

**前端**: React 18, Vite 6, Tailwind CSS v4, react-router-dom, axios, react-markdown

**基础设施**: PostgreSQL 16, RabbitMQ 3, MinIO, MinerU Router v3.1
