# Sci-MKG 项目规划

> 科学文献多模态知识图谱平台

## 1. 项目定位

一个独立的全栈平台，提供两大核心功能：
1. **文献批次处理** — 用户上传 PDF 批次，调用 MinerU Router 解析为 Markdown + 图片 + content_list，独立可用
2. **知识图谱项目** — 用户创建图谱项目，选择已处理批次或上传新文件，构建多模态知识图谱，支持图谱可视化和多模态问答

## 2. 技术架构

```
┌─────────────────────────────────────────────────────────────┐
│                    前端 (React + Tailwind)                    │
│  Vite + TypeScript + Sigma.js(图谱) + React Router          │
├─────────────────────────────────────────────────────────────┤
│                    后端 (FastAPI)                             │
│                                                              │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐      │
│  │  批次处理模块  │  │ 图谱项目模块  │  │  问答模块     │      │
│  │              │  │              │  │              │      │
│  │ MinerU 解析  │  │ RAG-Anything │  │ RAG-Anything │      │
│  │ 文件管理     │  │ 图谱构建     │  │ 多模态问答   │      │
│  │ 元数据管理   │  │ LightRAG CRUD│  │              │      │
│  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘      │
│         │  数据源关联  │      共享 RAG 实例  │              │
│         └──────────────┘──────────────────────┘              │
├─────────────────────────────────────────────────────────────┤
│  基础设施                                                    │
│  PostgreSQL │ MinIO │ RabbitMQ │ MinerU Router(9501)         │
└─────────────────────────────────────────────────────────────┘
```

### 2.1 依赖关系

| 组件 | 使用方式 | 说明 |
|------|----------|------|
| LightRAG (`lightrag-hku`) | pip 包，Python API 直接调用 | 图谱数据读取（`get_knowledge_graph`、`get_graph_labels`）、实体/关系 CRUD（`create_entity`、`edit_entity`、`merge_entities`、`create_relation`、`edit_relation`） |
| RAG-Anything (`raganything`) | pip 包，Python API 直接调用 | 图谱构建（`insert_content_list`）、多模态问答（`aquery` / `aquery_with_multimodal`） |
| MinerU Router v3.1 | HTTP API (192.168.199.73:9501) | PDF 解析服务，支持异步 `/tasks` + 同步 `/file_parse`，负载均衡到 2×GPU 后端，最大 6 并发 |
| PostgreSQL | **新建数据库 `sci_mkg`** (192.168.199.200:5433) | 元数据、批次、项目管理 |
| MinIO | 沿用已有对象存储 (hydroenvmech.cn:5122) | 原始文件、Markdown、图片、content_list 存储 |
| RabbitMQ | 沿用已有消息队列 (192.168.199.200:5672) | 异步批次处理调度 |

### 2.2 数据流

#### 阶段一：批次处理（MinerU 解析）

> **设计原则**: 统一使用异步 `/tasks` + ZIP 返回格式。不设单文件模式，单文件就是批量的特例。
> 并发数不硬编码，通过 `GET /health` 动态获取 GPU 后端可用容量。

```
用户上传 PDF / 指定服务器路径
       │
       ▼
  ① 创建批次记录 + 发布任务（API 层，batch_service.py）
     ├─ 创建 batches 记录 (status='queued')
     ├─ 保存上传文件到 data/batches/{batch_id}/original/（upload 模式）
     └─ 发布 RabbitMQ 消息 {"batch_id": N, priority: P}
       │
       ▼
  ② Worker 接收任务 → 去重 + 分块（worker.py）
     ├─ 遍历文件 → 计算每个文件 SHA-256 哈希
     ├─ 全局去重检查（跨批次、跨桶）
     │   ├─ 新文件 → 加入待处理列表（MinIO 上传推迟到步骤 ⑤ 成功后）
     │   └─ 重复文件 → 创建 batch_files(status='duplicate')，跳过处理
     ├─ GET /health → 获取 max_concurrent_requests（当前 = GPU数 × 单GPU并发）
     └─ 待处理文件按 chunk_size = max_concurrent_requests 分块
       │
       ▼
  ③ 分块提交 MinerU Router（异步模式 + ZIP 格式）
     每个 chunk:
     ├─ POST /tasks (files=chunk, response_format_zip="true",
     │              return_md="true", return_images="true", return_content_list="true")
     │   → 返回 task_id
     │
     ├─ 轮询 GET /tasks/{task_id}（间隔 3-5 秒）
     │   → 等待 status="completed"
     │
     ├─ GET /tasks/{task_id}/result → 下载 ZIP 包
     │
     └─ WebSocket 推送 chunk 级进度: "正在处理第 2/4 批 (文件 7-12 / 共 20)"
       │
       ▼
  ④ ZIP 解压（每个 chunk 完成后立即解压，**不修改原始文件**）
     ZIP 解压到 data/batches/{batch_id}/raw/{filename}/
     ├─ {filename}.md                    ← 原始 Markdown（图片路径为相对路径，不动）
     ├─ {filename}_content_list.json     ← 原始结构化内容（路径为相对路径，不动）
     └─ images/                          ← 图片文件（已是实际文件，非 base64）
         ├─ abc123.jpg
         └─ def456.jpg
     │
     │  **原则: raw/ 目录下的一切文件不做任何修改，保持 MinerU 原始产出**
       │
       ▼
  ⑤ 后处理 + 数据库写入（逐文件处理，产出写到独立目录）
     │
     ├─ 产出 A: 处理后的 Markdown（本地 + MinIO）
     │   读取 raw/{filename}/{filename}.md
     │   → 替换 ![](images/xxx.jpg) 为 MinIO 公开 URL
     │   → 写入 data/batches/{batch_id}/markdown/{filename}.md（本地副本）
     │   → 上传到 MinIO 用户桶 → 记录 text_md_object_name
     │
     ├─ 产出 B: 处理后的 content_list（本地 + MinIO）
     │   读取 raw/{filename}/{filename}_content_list.json
     │   → img_path / table_img_path / equation_img_path 更新为绝对路径
     │   → MinerU 2.0 字段名兼容
     │   → 写入 data/batches/{batch_id}/content_list/{filename}_content_list.json
     │   → 上传到 MinIO 用户桶 → 记录 content_list_object_name
     │   → literature_metadata.content_list_local_path 指向此文件
     │
     ├─ 产出 C: 图片（MinIO 公开桶，本地已在 raw/ 中）
     │   遍历 raw/{filename}/images/ → 逐张上传到 MinIO 公开桶（UUID 命名）
     │   → 创建 images 记录 (image_object_name + local_path 指向 raw/ 中的原始图片)
     │
     └─ 上传原始文件到 MinIO（UUID 命名）+ 创建 literature_metadata 记录
        创建 batch_files 关联记录 (status='processed')
        创建 images 表记录
        WebSocket 推送文件级进度
```

**关键设计决策:**

| # | 问题 | 决策 | 理由 |
|---|------|------|------|
| 1 | 同步 vs 异步 | 异步 `POST /tasks` | 非阻塞，适合批量；Router 内部排队，不占 Worker 连接 |
| 2 | JSON vs ZIP | `response_format_zip=true` | ZIP 直接解压得到文件结构，无需 base64 解码；图片即文件，content_list 即 JSON 文件；解压后几乎就是 RAG-Anything 可用目录 |
| 3 | 并发数 | 动态: `GET /health → max_concurrent_requests` | GPU 数量/状态可能变化，不应硬编码 |
| 4 | 提交策略 | 按 chunk_size 分块提交 | 每块 = GPU 并发能力；块完成即处理结果，不等整批；支持块级进度推送和局部失败隔离 |
| 5 | 数据库存储 | 存 MinIO 对象 key，非完整 URL | MinIO 签名 URL 有过期时间；按需生成签名 URL |
| 6 | 单文件 vs 批量 | 不区分，单文件 = chunk_size=1 的批量 | 统一代码路径，减少维护成本 |
| 7 | 本地存储 | raw/(只读) + markdown/ + content_list/ 分离 | 不修改原始产出，方便排查问题和重新处理；RAG-Anything 读 content_list/ 中的处理后文件，图片路径指向 raw/ |
| 8 | 跨桶去重 | 全局去重 + batch_files 记录关联 | 见下方"跨桶去重策略" |

**跨桶去重策略（通过 batch_files 多对多关联）:**

```
文件上传 → 计算 SHA-256
    │
    ├─ SELECT * FROM literature_metadata WHERE original_file_hash = ?
    │
    ├─ 未找到 → 新文件
    │   ├─ 提交 MinerU 解析
    │   ├─ 解析成功后: 上传原始文件到 MinIO → 创建 literature_metadata（全局唯一）
    │   └─ 创建 batch_files (batch_id=当前, file_id=新, status='processed')
    │
    └─ 找到 (file_id=42) → 重复文件
        ├─ 创建 batch_files (batch_id=当前, file_id=42, status='duplicate')
        ├─ 不创建新 literature_metadata（文件全局唯一）
        ├─ 不重新上传、不重新解析
        └─ batch.skipped_files += 1
        
前端: 批次详情通过 batch_files JOIN literature_metadata 展示
     status='duplicate' 显示 "已存在，点击查看原始批次"
     无论 processed 还是 duplicate，用户都能访问文件的完整产出
```

#### 阶段二：图谱构建（RAG-Anything）

**支持增量插入**：同一个 `working_dir` 可多次调用 `insert_content_list()`，新文档的实体/关系会追加到已有图谱中。

增量去重机制（LightRAG 内置）：
- `doc_id` 基于内容哈希生成，`doc_status.filter_keys()` 自动识别已存在文档
- 重复文档标记为 `DUPLICATE` 并跳过，不产生重复节点/边
- 不同文档中的同名实体在图谱中自动合并

典型场景：先用批次 A 构建初始图谱 → 后续添加批次 B → 重复文件自动跳过，新文件增量入图。

```
用户选择已处理批次 → 创建图谱项目（首次构建）
                    或 选择已有项目 → 追加新数据源（增量构建）
       │
       ▼
  遍历项目数据源（仅 insert_status=pending 的），加载 content_list.json
       │
       ▼
  RAGAnything(
      llm_model_func=..., vision_model_func=..., embedding_func=...,
      lightrag_kwargs={"working_dir": "data/graphs/{project_id}", ...}
  )
       │
       ▼
  await rag.insert_content_list(
      content_list=content_list,        # 已处理的列表（img_path 为绝对路径）
      file_path="论文名称",              # 用于引用标识
      doc_id=file_hash,                 # 用文件哈希作为去重 ID
  )
  注意: 无 images_dir 参数！图片路径必须在 content_list 的 img_path 字段中
  注意: LightRAG 层自动去重 — 相同 doc_id 的文档不会重复处理
       │
       ▼
  RAG-Anything 内部:
  ├─ 调用 LLM 抽取实体/关系（增量追加到已有图谱）
  ├─ 通过 vision_model_func 处理图片（读取 img_path 绝对路径）
  ├─ 处理表格（table_body）和公式（latex）
  ├─ 同名实体自动合并，新关系追加
  └─ 写入 working_dir（LightRAG 标准格式，增量更新）
```

#### 阶段三：图谱展示 + 问答

```
图谱展示: LightRAG Python API
  ├─ await rag.get_graph_labels()
  │   → list[str] 所有实体名称
  └─ await rag.get_knowledge_graph(node_label="实体名", max_depth=3, max_nodes=1000)
      → KnowledgeGraph(nodes, edges, is_truncated)

问答: RAG-Anything Python API
  ├─ await rag.aquery(query="问题", mode="mix")
  │   → str 文本回答（自动启用 VLM 增强，如果配置了 vision_model_func）
  └─ await rag.aquery_with_multimodal(query="问题", multimodal_content=[...], mode="mix")
      → str 多模态回答
```

## 3. 目录结构

```
f:\Sci-MKG\
├── backend/                          # FastAPI 后端
│   ├── app/
│   │   ├── main.py                   # FastAPI 入口 + lifespan
│   │   ├── config.py                 # 配置加载 (config.yaml + .env)
│   │   ├── database.py               # SQLAlchemy async engine
│   │   ├── models.py                 # ORM 模型
│   │   │
│   │   ├── routes/                   # API 路由
│   │   │   ├── batches.py            # 批次管理 API
│   │   │   ├── files.py              # 文件浏览/详情 API
│   │   │   ├── projects.py           # 图谱项目 CRUD + 数据源 + 构建
│   │   │   ├── graph.py              # 项目图谱 API（标签/子图/实体关系 CRUD，镜像 LightRAG）
│   │   │   ├── query.py              # 项目问答 API（同步/流式/纯数据检索）
│   │   │   ├── health.py             # 健康检查
│   │   │   └── settings.py           # 系统配置
│   │   │
│   │   ├── services/                 # 业务逻辑层
│   │   │   ├── mineru_service.py     # MinerU Router HTTP 调用（异步 + ZIP）
│   │   │   ├── batch_service.py      # 批次处理编排
│   │   │   ├── minio_service.py      # MinIO 对象存储（上传/签名 URL/公开 URL）
│   │   │   ├── image_service.py      # 图片后处理（ZIP 解压图片 → MinIO + Markdown 替换）
│   │   │   ├── project_service.py    # 图谱项目管理
│   │   │   ├── graph_service.py      # LightRAG 图谱读取 + 实体/关系 CRUD
│   │   │   ├── query_service.py      # RAG-Anything 问答
│   │   │   ├── build_service.py      # RAG-Anything 图谱构建
│   │   │   ├── rag_instance_manager.py # RAGAnything/LightRAG 实例 LRU 缓存
│   │   │   ├── hash_service.py       # SHA-256 文件去重
│   │   │   ├── queue_service.py      # RabbitMQ 消息发布
│   │   │   └── ws_manager.py         # WebSocket 连接管理
│   │   │
│   │   └── worker.py                 # RabbitMQ 消费者（异步任务执行）
│   │
│   ├── config.yaml                   # 默认配置
│   ├── requirements.txt              # Python 依赖
│   └── .env.example                  # 环境变量模板
│
├── web/                              # React 前端
│   ├── src/
│   │   ├── api/                      # API 客户端
│   │   │   └── client.ts             # axios 封装
│   │   ├── components/
│   │   │   ├── Layout.tsx            # 侧边栏布局
│   │   │   └── graph/                # 图谱可视化组件（借鉴 LightRAG WebUI）
│   │   │       ├── GraphViewer.tsx    # 图谱主容器
│   │   │       ├── GraphControl.tsx   # 布局/交互控制
│   │   │       ├── GraphSearch.tsx    # 节点搜索
│   │   │       ├── PropertiesView.tsx # 属性面板
│   │   │       └── Legend.tsx         # 图例
│   │   ├── pages/
│   │   │   ├── BatchesPage.tsx       # 批次列表
│   │   │   ├── BatchDetailPage.tsx   # 批次详情/文件列表
│   │   │   ├── FileDetailPage.tsx    # 文件详情（Markdown 预览）
│   │   │   ├── ProjectsPage.tsx      # 图谱项目列表
│   │   │   ├── ProjectDetailPage.tsx # 项目详情（图谱 + 问答）
│   │   │   └── SettingsPage.tsx      # 系统设置
│   │   ├── stores/                   # Zustand 状态管理
│   │   │   └── graph.ts              # 图谱数据 store
│   │   ├── App.tsx                   # 路由配置
│   │   └── main.tsx                  # 入口
│   ├── package.json
│   ├── vite.config.ts
│   ├── tailwind.config.js
│   └── tsconfig.json
│
├── data/                             # 数据目录
│   ├── batches/                      # 批次处理产出
│   │   └── {batch_id}/
│   │       ├── original/             # 原始上传文件（仅 upload 模式）
│   │       │   ├── paper1.pdf
│   │       │   └── paper2.pdf
│   │       ├── raw/                  # MinerU ZIP 解压原始产出（**只读，不修改**）
│   │       │   ├── paper1/
│   │       │   │   ├── paper1.md                    # 原始 Markdown（图片为相对路径）
│   │       │   │   ├── paper1_content_list.json     # 原始 content_list（路径为相对路径）
│   │       │   │   └── images/                      # 图片文件（非 base64，真实文件）
│   │       │   │       ├── abc123.jpg
│   │       │   │       └── def456.jpg
│   │       │   └── paper2/
│   │       │       └── ...
│   │       ├── markdown/             # 处理后的 Markdown（图片路径替换为 MinIO 公开 URL）
│   │       │   ├── paper1.md
│   │       │   └── paper2.md
│   │       └── content_list/         # 处理后的 content_list（img_path 为绝对路径，供 RAG-Anything 使用）
│   │           ├── paper1_content_list.json
│   │           └── paper2_content_list.json
│   │           ↑ MinerU 输出的 img_path/table_img_path/equation_img_path 是相对路径
│   │             insert_content_list 不经过 MineruParser，不会自动转换
│   │             必须由 image_service 后处理 + MinerU 2.0 字段名兼容
│   │             处理后的文件写到此目录，不修改 raw/ 中的原始文件
│   └── graphs/                       # 图谱项目数据
│       └── {project_id}/             # 每个项目一个 working_dir（LightRAG 格式）
│           ├── graph_chunk_entity_relation.graphml
│           ├── vdb_entities.json
│           ├── vdb_relationships.json
│           ├── kv_store_*.json
│           └── ...                   # LightRAG 标准文件结构
│
├── docs/                             # 文档
│   └── project-plan.md               # 本文件
│
├── project/                          # 参考项目（只读）
│   ├── YOYO/
│   ├── LightRAG/
│   └── RAG-Anything/
│
└── test/                             # 测试
    └── mineru_router/                # MinerU Router 测试
```

## 4. 数据模型

> **数据库**: 新建 `sci_mkg`（`postgresql+asyncpg://postgres:root@192.168.199.200:5433/sci_mkg`）
> 不沿用 YOYO 的 `all_doc_metadata` 数据库，避免表冲突和数据混淆。

### 4.1 batches 表（批次）

基于 YOYO 的 `jobs` 表演化，重命名为 `batches` 并增加 MinerU Router 相关字段。

| 字段 | 类型 | 说明 |
|------|------|------|
| id | serial PK | 自增主键 |
| name | varchar(255) | 批次名称（用户输入） |
| status | varchar(20) | `queued` / `processing` / `paused` / `completed` / `failed` |
| priority | smallint | 1=低 2=中 3=高，仅影响队列排序，不抢占正在执行的批次 |
| source_type | varchar(20) | `upload`（前端上传）/ `server_path`（服务器路径） |
| source_path | varchar(500) | 服务器路径（仅 server_path 模式） |
| file_bucket | varchar(100) | MinIO 存储桶名称 |
| total_files | int | 总文件数 |
| processed_files | int default 0 | 已处理数 |
| skipped_files | int default 0 | 跳过数（SHA-256 去重命中） |
| failed_files | int default 0 | 失败数 |
| last_processed_chunk | int default 0 | 断点续传: 已完成的 chunk 序号（0=未开始） |
| created_by | varchar(50) | 创建者 |
| created_at | timestamp | server_default=now() |
| updated_at | timestamp | 自动更新 |

**失败/跳过详情**: 不在 batches 表存 jsonb 列表，改为查询 `batch_files` 表获取:
- 失败文件: `SELECT filename, error_message FROM batch_files WHERE batch_id=? AND status='failed'`
- 跳过文件: `SELECT bf.filename, lm.file_bucket FROM batch_files bf JOIN literature_metadata lm ON bf.file_id=lm.id WHERE bf.batch_id=? AND bf.status='duplicate'`

**与 YOYO `jobs` 表的区别:**
- 重命名 `jobs` → `batches`（语义更清晰）
- 移除 `job_type` 字段（Sci-MKG 只有批次处理，无单文件模式在 jobs 层面）
- 移除 `output_path`（由 `data/batches/{batch_id}/` 约定，不需要存储）
- 移除 `literature_type`, `sensitivity_level`, `importance_tag`（这些属于文件级别，不是批次级别）
- 移除 `failed_file_list`, `skipped_file_list` jsonb（改由 `batch_files` 表存储明细，避免双写冗余）
- **新增** `last_processed_chunk` — 支持断点续传

**优先级模型（不抢占）:**
- `priority` 仅影响 RabbitMQ 队列中的排序（高优先级消息先被消费）
- Worker 正在处理的批次**不会被中断**，无论队列中是否有更高优先级任务
- 一旦开始处理某个批次，必须完成所有 chunk 后才处理下一个批次
- `prefetch_count=1` 确保同时只有一个批次在执行

**断点续传设计:**
```
Worker 启动 / RabbitMQ 重连时:
    │
    ├─ 查询 SELECT * FROM batches WHERE status = 'processing'
    │
    ├─ 找到未完成批次 → 恢复处理
    │   ├─ 从 last_processed_chunk 之后的 chunk 开始
    │   ├─ 已有 batch_files 记录的文件跳过（已处理）
    │   └─ 继续提交剩余 chunk 到 MinerU
    │
    └─ 未找到 → 正常消费队列

每个 chunk 处理完成后:
    batch.last_processed_chunk = chunk_idx  # 持久化进度
    
异常中断（进程崩溃/服务器重启）:
    批次保持 status='processing'
    重启后自动检测并恢复
    已完成的文件不会重复处理（batch_files 记录 + 文件哈希双重保障）
```

### 4.2 literature_metadata 表（文献元数据）

每条记录代表一个**唯一文件**（按 SHA-256 去重）。通过 `batch_files` 表与批次建立多对多关系。

| 字段 | 类型 | 说明 |
|------|------|------|
| id | bigserial PK | 自增主键 |
| name | varchar(255) | 原始文件名 |
| original_file_format | varchar(50) | 文件格式（pdf, docx 等） |
| original_file_hash | varchar(128) UNIQUE | SHA-256，全局唯一，跨批次去重依据 |
| file_bucket | varchar(100) | 首次上传时的 MinIO 存储桶 |
| original_file_object_name | varchar(500) | MinIO 原始文件对象名（UUID 格式，如 `a1b2c3d4-5678-90ab-cdef-1234567890ab.pdf`） |
| text_md_object_name | varchar(500) | MinIO Markdown 对象名（UUID 格式，如 `e2f3a4b5-6789-01cd-ef23-4567890abcde.md`） |
| content_list_object_name | varchar(500) | MinIO content_list 对象名（UUID 格式，如 `f3a4b5c6-7890-12de-f345-67890abcdef1.json`） |
| content_list_local_path | varchar(500) | 本地 content_list 绝对路径，指向 `content_list/{filename}_content_list.json`（已后处理，img_path 为绝对路径，供 RAG-Anything 使用） |
| images_dir_local_path | varchar(500) | 本地图片目录绝对路径，指向 `raw/{filename}/images/`（原始 MinerU 产出，只读，供 RAG-Anything 读取） |
| literature_type | varchar(200) | 文献类型: book/conference_proceeding/journal_article/patent/thesis/other |
| identifier_doi | varchar(100) | DOI |
| identifier_isbn | varchar(20) | ISBN |
| sensitivity_level | smallint default 0 | 敏感级别 |
| importance_tag | smallint default 0 | 重要性标签 |
| access_count | int default 0 | 访问计数 |
| created_at | timestamp | server_default=now() |
| updated_at | timestamp | 自动更新 |

**字段命名**: `*_object_name` 对应 MinIO 中的对象名称（UUID 格式 + 扩展名），不存储完整 URL 或签名 URL。前端需要访问时，后端按需生成签名 URL（`minio_service.get_signed_url(bucket, object_name)`）或拼接公开 URL。

**对象命名规则**: 所有 MinIO 对象名统一使用 `uuid4 + 原始扩展名`（如 `a1b2c3d4-...-1234567890ab.pdf`）。不使用原始文件名，避免中文/特殊字符/路径分隔符导致的编码错误。原始文件名仅保存在 `literature_metadata.name` 字段中。

### 4.3 batch_files 表（批次-文件 多对多关联）**新增**

解决跨桶去重问题：一个文件可以出现在多个批次中，去重时不丢失关联关系。

| 字段 | 类型 | 说明 |
|------|------|------|
| id | serial PK | |
| batch_id | int FK → batches.id | 关联批次，ON DELETE CASCADE |
| file_id | bigint FK → literature_metadata.id **nullable** | 关联文件（`processed`/`duplicate` 时必填；`failed` 时可能为 NULL — 文件在创建 metadata 之前就失败了） |
| filename | varchar(255) | 原始文件名（冗余存储，用于 failed 记录的展示和排查，因为此时可能尚无 literature_metadata） |
| status | varchar(20) | `processed`（本批次首次处理）/ `duplicate`（去重关联）/ `failed` |
| error_message | text | 失败原因（仅 status=failed 时） |
| created_at | timestamp | server_default=now() |

**UNIQUE 约束**: `(batch_id, file_id) WHERE file_id IS NOT NULL` — 同一文件在同一批次中只出现一次（partial unique index，排除 file_id 为 NULL 的 failed 记录）。

**跨桶去重流程（更新版）:**
```
文件上传 → 计算 SHA-256
    │
    ├─ SELECT * FROM literature_metadata WHERE original_file_hash = ?
    │
    ├─ 未找到 → 新文件
    │   ├─ 提交 MinerU 处理
    │   ├─ 成功后: 上传原始文件到 MinIO → 创建 literature_metadata 记录
    │   └─ 创建 batch_files 记录 (status='processed')
    │
    └─ 找到 (file_id=42, 已在 bucket_a) → 重复文件
        ├─ 不创建新 literature_metadata（文件唯一）
        ├─ 创建 batch_files 记录 (batch_id=当前批次, file_id=42, status='duplicate')
        ├─ 不重新上传、不重新解析
        └─ batch.skipped_files += 1
        
前端展示: 批次详情页通过 batch_files JOIN literature_metadata 展示所有文件
         status='duplicate' 的文件显示 "已在批次 X 中处理，点击查看"
```

### 4.4 images 表（图片）

| 字段 | 类型 | 说明 |
|------|------|------|
| id | serial PK | |
| file_id | bigint FK → literature_metadata.id | 关联文献 |
| image_name | varchar(255) | MinerU 生成的图片文件名（如 `abc123.jpg`） |
| image_object_name | varchar(512) | MinIO 公开桶中的对象名称（UUID 格式，如 `b2c3d4e5-...-abcdef123456.jpg`；拼接 `{endpoint}/{images_bucket}/{object_name}` 即公开 URL） |
| local_path | varchar(500) | 本地绝对路径（RAG-Anything 读取用） |
| created_at | timestamp | server_default=now() |

**关键设计**: 图片同时存储在 MinIO 公开桶（`image_object_name` 拼接为公开 URL，用于前端 Markdown 渲染）和本地文件系统（`raw/{filename}/images/` 目录中的原始文件，`local_path` 为绝对路径，用于 RAG-Anything `insert_content_list` 中 `img_path` 引用）。

### 4.5 graph_projects 表（图谱项目）

| 字段 | 类型 | 说明 |
|------|------|------|
| id | serial PK | |
| name | varchar(255) | 项目名称 |
| description | text | 项目描述 |
| working_dir | varchar(500) | LightRAG working_dir 绝对路径 |
| status | varchar(20) | `created` / `building` / `ready` / `error`。增量构建时从 `ready` → `building` → `ready` |
| **llm_config** | **jsonb** | LLM 配置（项目级覆盖，NULL 时用全局默认） |
| **embedding_config** | **jsonb** | Embedding 配置（项目级覆盖，NULL 时用全局默认） |
| **vision_config** | **jsonb** | Vision/VL 配置（项目级覆盖，NULL 时用全局默认） |
| entity_types | jsonb | 自定义实体类型列表，传给 LightRAG `addon_params.entity_types`。NULL 时用全局默认 |
| language | varchar(50) default 'Chinese' | 摘要语言，传给 LightRAG `addon_params.language` |
| node_count | int default 0 | 节点数 |
| edge_count | int default 0 | 边数 |
| build_progress | jsonb | 构建进度 `{total, completed, failed, current_file}` |
| error_message | text | 最近一次错误信息 |
| created_by | varchar(50) | |
| created_at | timestamp | server_default=now() |
| updated_at | timestamp | 自动更新 |

**模型配置设计 — 三模型独立 URL + 项目级覆盖:**

每个模型（LLM / Embedding / Vision）可以是不同的 provider、不同的 URL、不同的 API Key。
项目表中存 jsonb 配置，NULL 字段回退到全局默认（config.yaml）。

```json
// llm_config / embedding_config / vision_config 的统一结构:
{
  "provider": "openai",           // "openai" / "ollama" / "azure" / ...
  "model": "gpt-4o-mini",
  "base_url": "https://api.openai.com/v1",  // 每个模型可以不同的 URL
  "api_key": "sk-xxx"             // 每个模型可以不同的 key（加密存储）
}
// embedding_config 额外字段:
{
  "provider": "openai",
  "model": "text-embedding-3-small",
  "base_url": "https://api.openai.com/v1",
  "api_key": "sk-xxx",
  "dimensions": 1536              // embedding 维度
}
```

**配置合并优先级:** `项目级 jsonb > config.yaml 全局默认 > .env 环境变量`

```python
def resolve_model_config(project_config: dict | None, global_config: dict) -> dict:
    """项目级覆盖全局默认，逐字段合并"""
    if not project_config:
        return global_config
    return {**global_config, **{k: v for k, v in project_config.items() if v is not None}}
```

> **重要**: Embedding 模型一旦选定不可更改（LightRAG 限制：切换 embedding 模型需要清空向量存储重建）。
> 创建项目时锁定 embedding_config，后续只允许修改 llm_config 和 vision_config。

### 4.6 project_sources 表（项目数据源）

**关键设计: 文件级存储，`file_id` 始终填充。**

添加数据源时：
- `source_type=batch` → 展开为该批次下所有 `batch_files.status='processed'` 的文件，每个文件一条记录（`file_id` 填充，`batch_id` 保留做溯源）
- `source_type=file` → 直接创建一条记录（`file_id` 填充，`batch_id` 为 NULL）
- 展开时检查 `UNIQUE(project_id, file_id)` 避免重复添加（同一文件可能出现在多个批次中）

这样 `build_service` 始终按文件遍历，通过 `file_id JOIN literature_metadata` 获取 `content_list_local_path`。

| 字段 | 类型 | 说明 |
|------|------|------|
| id | serial PK | |
| project_id | int FK → graph_projects.id | 关联项目，ON DELETE CASCADE |
| source_type | varchar(20) | `batch` / `file`，标识添加来源（溯源用） |
| batch_id | int FK → batches.id nullable, ON DELETE SET NULL | 来源批次（source_type=batch 时填充；批次删除后置 NULL，数据源记录保留） |
| file_id | bigint FK → literature_metadata.id **NOT NULL** | 关联文件（**始终填充**，batch 类型展开后每条记录都有） |
| insert_status | varchar(20) | `pending` / `processing` / `completed` / `failed` |
| error_message | text | 插入失败的错误信息 |
| created_at | timestamp | server_default=now() |

**UNIQUE 约束**: `(project_id, file_id)` — 同一项目中同一文件只出现一次（即使从不同批次添加）。

```
POST /api/projects/{id}/sources  body: {"source_type": "batch", "batch_id": 5}

→ 后端展开:
  SELECT bf.file_id FROM batch_files bf WHERE bf.batch_id = 5 AND bf.status = 'processed'
  → 对每个 file_id:
    INSERT INTO project_sources (project_id, source_type, batch_id, file_id, insert_status)
    VALUES ({id}, 'batch', 5, {file_id}, 'pending')
    ON CONFLICT (project_id, file_id) DO NOTHING  -- 跳过已存在的文件
  → 返回: {added: 12, skipped: 3(already in project)}
```

## 5. 后端 API 设计

### 5.1 批次管理

| Method | Path | 说明 |
|--------|------|------|
| POST | `/api/batches` | 创建批次（上传文件或指定服务器路径） |
| GET | `/api/batches` | 批次列表（分页、筛选） |
| GET | `/api/batches/{id}` | 批次详情 |
| DELETE | `/api/batches/{id}` | 删除批次 |

### 5.2 文件管理

| Method | Path | 说明 |
|--------|------|------|
| GET | `/api/files` | 文件列表（分页、搜索、筛选） |
| GET | `/api/files/{id}` | 文件元数据 |
| GET | `/api/files/{id}/preview` | Markdown 预览（从 MinIO 读取 `text_md_object_name`，生成签名 URL 或直接返回内容） |
| GET | `/api/files/{id}/download` | 下载原始文件（签名 URL） |

### 5.3 图谱项目

| Method | Path | 说明 |
|--------|------|------|
| POST | `/api/projects` | 创建项目 |
| GET | `/api/projects` | 项目列表 |
| GET | `/api/projects/{id}` | 项目详情 |
| PUT | `/api/projects/{id}` | 更新项目配置 |
| DELETE | `/api/projects/{id}` | 删除项目 |
| POST | `/api/projects/{id}/sources` | 添加数据源。batch 类型自动展开为逐文件记录；重复文件（已在项目中）自动跳过 |
| DELETE | `/api/projects/{id}/sources/{source_id}` | 移除数据源 |
| POST | `/api/projects/{id}/build` | 触发图谱构建（首次或增量均使用此接口，仅处理 pending 状态的数据源） |
| GET | `/api/projects/{id}/build/status` | 构建进度 |

### 5.4 图谱数据（完整镜像 LightRAG Graph API）

每个项目等同于一个独立的 LightRAG 实例，图谱 API 完整镜像 LightRAG 的路由结构。

#### 5.4.1 标签查询

| Method | Path | 说明 |
|--------|------|------|
| GET | `/api/projects/{id}/graph/labels` | 所有实体标签列表 |
| GET | `/api/projects/{id}/graph/labels/popular?limit=300` | 按节点度排序的热门标签（连接最多的实体） |
| GET | `/api/projects/{id}/graph/labels/search?q=关键词&limit=50` | 模糊搜索标签 |

#### 5.4.2 子图检索

| Method | Path | 说明 |
|--------|------|------|
| GET | `/api/projects/{id}/graph?label=X&max_depth=3&max_nodes=1000` | 以指定节点为起点的连通子图 |

返回格式与 LightRAG 一致：
```json
{
  "nodes": [{"id": "...", "labels": [...], "properties": {...}}],
  "edges": [{"id": "...", "source": "...", "target": "...", "type": "...", "properties": {...}}],
  "is_truncated": false
}
```

#### 5.4.3 实体操作

| Method | Path | 说明 |
|--------|------|------|
| GET | `/api/projects/{id}/graph/entity/exists?name=X` | 检查实体是否存在 |
| POST | `/api/projects/{id}/graph/entity/create` | 创建实体 |
| POST | `/api/projects/{id}/graph/entity/edit` | 编辑实体属性（支持重命名、合并） |
| POST | `/api/projects/{id}/graph/entities/merge` | 合并多个实体为一个 |

请求体示例：
```json
// entity/create
{"entity_name": "GraphRAG", "entity_data": {"description": "...", "entity_type": "method"}}

// entity/edit
{"entity_name": "GraphRAG", "updated_data": {"description": "..."}, "allow_rename": false, "allow_merge": false}

// entities/merge
{"entities_to_change": ["Graph RAG", "graphrag"], "entity_to_change_into": "GraphRAG"}
```

#### 5.4.4 关系操作

| Method | Path | 说明 |
|--------|------|------|
| POST | `/api/projects/{id}/graph/relation/create` | 创建关系 |
| POST | `/api/projects/{id}/graph/relation/edit` | 编辑关系属性 |

请求体示例：
```json
// relation/create
{"source_entity": "GraphRAG", "target_entity": "LightRAG", "relation_data": {"relationship": "implements", "weight": 1.0}}

// relation/edit
{"source_id": "GraphRAG", "target_id": "LightRAG", "updated_data": {"relationship": "extends"}}
```

### 5.5 问答（完整镜像 LightRAG Query API）

三个端点分别对应：同步问答、流式问答、纯数据检索（不经过 LLM 生成）。

| Method | Path | 说明 |
|--------|------|------|
| POST | `/api/projects/{id}/query` | 同步问答（非流式，完整返回） |
| POST | `/api/projects/{id}/query/stream` | 流式问答（SSE / NDJSON） |
| POST | `/api/projects/{id}/query/data` | 纯数据检索（返回实体/关系/chunk，不调用 LLM） |

三个端点共用同一个请求体：

```json
{
  "query": "这篇论文的核心贡献是什么？",
  "mode": "mix",
  "multimodal_content": [],
  "top_k": 60,
  "conversation_history": [],
  "include_references": true
}
```

| 字段 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| query | string | **必填** | 查询文本 |
| mode | string | `"mix"` | 检索模式: `local` / `global` / `hybrid` / `naive` / `mix` |
| multimodal_content | array | `[]` | 附加的多模态内容（仅 `/query` 端点支持，流式不支持） |
| top_k | int | `60` | 检索的实体/关系数量 |
| chunk_top_k | int | `20` | 检索的文本 chunk 数量 |
| conversation_history | array | `[]` | 多轮对话历史 `[{"role": "user", "content": "..."}, ...]` |
| include_references | bool | `true` | 是否返回引用来源 |
| user_prompt | string | `null` | 附加给 LLM 的额外指令 |

**`/query` 响应:**
```json
{"answer": "...", "references": [...]}
```

**`/query/stream` 响应（SSE）:**
```
data: {"content": "这篇"}
data: {"content": "论文的"}
data: {"content": "核心贡献"}
data: [DONE]
```

**`/query/data` 响应（纯数据，无 LLM 调用）:**
```json
{
  "entities": [{"name": "...", "type": "...", "description": "..."}],
  "relations": [{"source": "...", "target": "...", "relationship": "..."}],
  "chunks": [{"content": "...", "file_path": "...", "score": 0.85}]
}
```

### 5.6 WebSocket

| Path | 说明 |
|------|------|
| `WS /ws/batches/{batch_id}` | 批次处理实时进度 |
| `WS /ws/projects/{project_id}/build` | 图谱构建实时进度 |

### 5.7 系统

| Method | Path | 说明 |
|--------|------|------|
| GET | `/api/health` | 健康检查 |
| GET | `/api/settings` | 获取配置 |
| PUT | `/api/settings` | 更新配置 |

### 5.8 删除行为与级联清理

**`DELETE /api/batches/{id}`：**
```
1. 前置检查: 查询该批次的文件是否被图谱项目引用
   SELECT DISTINCT ps.project_id, gp.name
   FROM batch_files bf
   JOIN project_sources ps ON ps.file_id = bf.file_id
   JOIN graph_projects gp ON gp.id = ps.project_id
   WHERE bf.batch_id = {id} AND bf.file_id IS NOT NULL
   → 如果有引用 → 返回 409 Conflict:
     "该批次的文件正在被以下图谱项目使用: [项目名列表]。
      请先从这些项目中移除相关数据源，或删除这些项目后再删除批次。"
   → 如果无引用 → 继续删除

2. DB 级联: batch_files 记录自动删除（ON DELETE CASCADE）

3. 孤儿检查: batch_files 删除后，检查是否有 literature_metadata 不再被任何 batch_files 引用
   且不再被任何 project_sources 引用（双重检查）
   SELECT lm.id FROM literature_metadata lm
   WHERE lm.id IN (原 batch_files 中的 file_id 列表)
     AND NOT EXISTS (SELECT 1 FROM batch_files bf2 WHERE bf2.file_id = lm.id)
     AND NOT EXISTS (SELECT 1 FROM project_sources ps WHERE ps.file_id = lm.id)
   → 孤儿文件:
     a. MinIO 用户桶: 删除 original_file_object_name + text_md_object_name + content_list_object_name
     b. MinIO 公开桶: 删除关联 images 表中的 image_object_name
     c. DB: 删除 images 表记录 + literature_metadata 记录
   → 非孤儿: 保留（其他批次或项目仍在使用）

4. 本地文件: 删除 data/batches/{batch_id}/ 整个目录（original/ + raw/ + markdown/ + content_list/）
   注意: 步骤 1 已确保无图谱项目引用此批次的文件，raw/ 中的图片不会被 content_list 引用
```

**`DELETE /api/projects/{id}`：**
```
1. DB 级联: project_sources 记录自动删除（ON DELETE CASCADE）
2. 本地文件: 删除 data/graphs/{project_id}/ 整个 working_dir（LightRAG 文件）
3. 实例缓存: rag_manager.invalidate(project_id)
4. 不影响: literature_metadata / batches / MinIO 中的文件（这些是共享数据）
```

**`DELETE /api/projects/{id}/sources/{source_id}`：**
```
1. 仅删除 project_sources 记录
2. 不删除图谱中已插入的数据（LightRAG 不支持单文档删除）
3. 提示: "数据源已移除，但已构建的图谱内容不会回退。如需重建，请删除项目后重新创建。"
```

### 5.9 项目级独立 API 访问（外部集成）

每个图谱项目等同于一个独立的 LightRAG 实例，支持外部系统通过 API 直接访问。
前端和外部消费者使用同一套 `/api/projects/{id}/...` 端点。

**设计原则:**
- 不单独开端口或子域名 — 所有请求通过同一 FastAPI 实例，靠 `{id}` 路由隔离
- 每个项目的图谱数据、模型配置、entity_types 互不干扰
- 流式和非流式问答均可通过 HTTP 调用（SSE 兼容所有主流 HTTP 客户端）
- 后续可按需加入 API Key 认证（per-project `api_key` 字段）

**完整的项目级路由汇总:**

```
/api/projects/{id}                          项目详情（配置、统计）
/api/projects/{id}/sources                  数据源管理
/api/projects/{id}/build                    构建/增量构建

/api/projects/{id}/query                    同步问答
/api/projects/{id}/query/stream             流式问答（SSE）
/api/projects/{id}/query/data               纯数据检索

/api/projects/{id}/graph                    子图检索
/api/projects/{id}/graph/labels             全部标签
/api/projects/{id}/graph/labels/popular     热门标签
/api/projects/{id}/graph/labels/search      搜索标签
/api/projects/{id}/graph/entity/exists      实体存在检查
/api/projects/{id}/graph/entity/create      创建实体
/api/projects/{id}/graph/entity/edit        编辑实体
/api/projects/{id}/graph/relation/create    创建关系
/api/projects/{id}/graph/relation/edit      编辑关系
/api/projects/{id}/graph/entities/merge     合并实体
```

**外部集成示例（Python）:**
```python
import httpx

PROJECT_ID = 3
BASE = f"http://localhost:8000/api/projects/{PROJECT_ID}"

# 同步问答
resp = httpx.post(f"{BASE}/query", json={"query": "GraphRAG 的核心思想？", "mode": "mix"})
print(resp.json()["answer"])

# 流式问答
with httpx.stream("POST", f"{BASE}/query/stream", json={"query": "GraphRAG 的核心思想？"}) as r:
    for line in r.iter_lines():
        if line.startswith("data: ") and line != "data: [DONE]":
            print(json.loads(line[6:])["content"], end="", flush=True)

# 图谱检索
labels = httpx.get(f"{BASE}/graph/labels/popular?limit=10").json()
subgraph = httpx.get(f"{BASE}/graph", params={"label": labels[0], "max_depth": 2}).json()
```

## 6. 前端页面设计

> **核心理念**: 每个项目的详情页就是一个完整的 LightRAG WebUI，包含图谱可视化、问答、数据源管理三个面板。
> 平台级页面（批次管理、项目列表、设置）是 Sci-MKG 自有的。

### 6.1 路由结构

```
/                           → 重定向到 /projects
/batches                    → 批次列表页
/batches/:id                → 批次详情页（文件列表 + 处理进度）
/files/:id                  → 文件详情页（Markdown 预览 + 元数据）
/projects                   → 图谱项目列表页
/projects/:id               → 项目详情页 —— 即 "LightRAG WebUI"
/projects/:id/graph         → 图谱可视化 Tab（默认 Tab）
/projects/:id/query         → 问答 Tab（聊天式）
/projects/:id/sources       → 数据源管理 Tab
/projects/:id/settings      → 项目配置 Tab（模型/schema/参数）
/settings                   → 全局系统设置页
```

### 6.2 项目详情页（LightRAG WebUI 风格）

项目详情页是平台的核心页面，布局参考 LightRAG WebUI：

```
┌──────────────────────────────────────────────────────┐
│  Sci-MKG  │  项目: 水文论文图谱  │ [构建] [设置]     │
├───────────┼──────────────────────────────────────────┤
│           │                                          │
│  侧边栏    │              主内容区                     │
│           │                                          │
│  📊 图谱   │  ┌──────────────────────────────────┐   │
│  💬 问答   │  │                                  │   │
│  📁 数据源  │  │     图谱可视化 (Sigma.js)         │   │
│  ⚙ 设置   │  │     - ForceAtlas2 布局             │   │
│           │  │     - 节点搜索栏                    │   │
│  项目统计   │  │     - 点击节点展开属性面板           │   │
│  节点: 1.2k│  │                                  │   │
│  边: 3.4k  │  │                                  │   │
│  文件: 45  │  └──────────────────────────────────┘   │
│           │                                          │
│  快捷操作   │  ┌──────────────────────────────────┐   │
│  [增量构建] │  │  属性面板（选中节点/边时展开）       │   │
│  [添加数据] │  │  名称 | 类型 | 描述 | 关联节点      │   │
│           │  │  [编辑] [合并] [删除]              │   │
│           │  └──────────────────────────────────┘   │
└───────────┴──────────────────────────────────────────┘
```

**Tab 切换:**

| Tab | 对应路由 | 功能 |
|-----|---------|------|
| 图谱 | `/projects/:id/graph` | Sigma.js 可视化 + 搜索 + 属性面板 + 实体/关系 CRUD |
| 问答 | `/projects/:id/query` | 聊天界面 + 模式选择 + 多模态输入 + 流式响应 |
| 数据源 | `/projects/:id/sources` | 已添加文件列表 + 添加批次/文件 + 构建状态 |
| 设置 | `/projects/:id/settings` | 模型配置 + entity_types 编辑 + 语言设置 |

### 6.3 图谱可视化

借鉴 LightRAG WebUI 的技术方案：

| 技术 | 用途 |
|------|------|
| Sigma.js 3 + @react-sigma | 图谱渲染引擎 |
| graphology | 图数据结构 |
| ForceAtlas2 | 默认布局算法 |
| MiniSearch | 节点搜索（本地模糊匹配 + 后端 `/labels/search` API） |
| Zustand | 图谱状态管理 |

关键组件（从 LightRAG WebUI 借鉴结构，重写实现）：
- `GraphViewer` — 主容器（画布 + 控制条）
- `GraphControl` — 布局/缩放/过滤控制
- `GraphSearch` — 节点搜索（输入框 + 热门标签）
- `PropertiesView` — 选中节点/边的属性面板（支持编辑）
- `EntityEditor` — 实体创建/编辑/合并表单
- `RelationEditor` — 关系创建/编辑表单
- `Legend` — 实体类型图例（按 entity_types 着色）

**数据格式完全兼容 LightRAG**，因为后端直接调用 `LightRAG.get_knowledge_graph()` 返回 `KnowledgeGraph` 对象。

### 6.4 问答界面

```
┌──────────────────────────────────────┐
│  检索模式: [local] [global] [hybrid] │
│           [naive] [mix✓]             │
├──────────────────────────────────────┤
│                                      │
│  🤖 基于已有文献，GraphRAG 的核心    │
│     贡献包括：                       │
│     1. 图结构化的上下文检索...        │
│     2. 社区摘要增强全局查询...        │
│                                      │
│     📎 引用来源:                     │
│     - paper1.pdf (chunk 3)           │
│     - paper2.pdf (chunk 7)           │
│                                      │
│  👤 那它和 LightRAG 有什么区别？      │
│                                      │
│  🤖 LightRAG 在 GraphRAG 基础上...   │  ← 流式打字效果
│     ▌                                │
│                                      │
├──────────────────────────────────────┤
│  [📷 附加图片] [输入问题...]    [发送]│
└──────────────────────────────────────┘
```

- 流式响应：SSE 逐 token 渲染，打字机效果
- 多轮对话：自动维护 `conversation_history` 发送给后端
- 多模态输入：可附加图片，通过 `multimodal_content` 传递
- 引用展示：`include_references=true` 时展示来源文件和片段
- 模式切换：实时切换检索模式（mix 推荐用于有 reranker 的场景）

## 7. 核心服务实现要点

### 7.0 RAG 实例缓存 (`rag_instance_manager.py`)

图谱读取（`graph_service`）和问答（`query_service`）会频繁创建 LightRAG / RAGAnything 实例。
每次 `initialize_storages()` 涉及磁盘 I/O（加载 graphml、JSON KV store 等），不可接受每个请求都重新初始化。

```python
from collections import OrderedDict
import asyncio

class RAGInstanceManager:
    """LRU 缓存 RAGAnything/LightRAG 实例，按 project_id 索引"""
    
    def __init__(self, max_size: int = 10):
        self._cache: OrderedDict[int, RAGAnything] = OrderedDict()
        self._locks: dict[int, asyncio.Lock] = {}
        self._max_size = max_size
    
    async def get_rag(self, project_id: int) -> RAGAnything:
        """获取或创建 RAGAnything 实例（线程安全、LRU 淘汰）"""
        if project_id in self._cache:
            self._cache.move_to_end(project_id)
            return self._cache[project_id]
        
        # 避免同一 project_id 并发创建
        if project_id not in self._locks:
            self._locks[project_id] = asyncio.Lock()
        async with self._locks[project_id]:
            if project_id in self._cache:
                return self._cache[project_id]
            
            project = await get_project(project_id)
            
            # 三模型独立配置: 项目级覆盖 > 全局默认
            llm_cfg = resolve_model_config(project.llm_config, global_config["llm"])
            emb_cfg = resolve_model_config(project.embedding_config, global_config["embedding"])
            vis_cfg = resolve_model_config(project.vision_config, global_config["vision"])
            
            rag = RAGAnything(
                config=RAGAnythingConfig(working_dir=project.working_dir),
                llm_model_func=get_llm_func(llm_cfg),         # provider/model/base_url/api_key
                vision_model_func=get_vision_func(vis_cfg),    # 可以是完全不同的服务
                embedding_func=get_embedding_func(emb_cfg),    # 独立的 URL 和 key
                lightrag_kwargs={
                    "addon_params": {
                        "entity_types": project.entity_types or default_entity_types,
                        "language": project.language or "Chinese",
                    },
                },
            )
            
            # 淘汰最旧实例
            if len(self._cache) >= self._max_size:
                _, old_rag = self._cache.popitem(last=False)
                if old_rag.lightrag:
                    await old_rag.lightrag.finalize_storages()
            
            self._cache[project_id] = rag
            return rag
    
    async def invalidate(self, project_id: int):
        """项目配置变更或删除时清除缓存"""
        if project_id in self._cache:
            old_rag = self._cache.pop(project_id)
            if old_rag.lightrag:
                await old_rag.lightrag.finalize_storages()

# 全局单例，在 FastAPI lifespan 中初始化
rag_manager = RAGInstanceManager(max_size=10)
```

**使用方式:**
- `graph_service.py`: `rag = await rag_manager.get_rag(project_id)` → 直接用 `rag.lightrag.get_knowledge_graph(...)`
- `query_service.py`: `rag = await rag_manager.get_rag(project_id)` → 用 `rag.aquery(...)` 或 `rag.aquery_with_multimodal(...)`
- `build_service.py`: 构建完成后调用 `rag_manager.invalidate(project_id)` 刷新缓存（图谱数据已变更）
- 项目删除 / 配置修改时也需 `invalidate`

### 7.1 MinerU 调用 (`mineru_service.py`)

基于 MinerU Router v3.1 HTTP API。统一使用异步 `/tasks` + ZIP 返回格式，不设单文件模式。

```python
import httpx
import zipfile
import io
from pathlib import Path

class MineruService:
    def __init__(self, router_url: str, timeout: float = 600.0):
        self.router_url = router_url.rstrip("/")
        self.timeout = timeout

    async def health_check(self) -> dict:
        """GET /health — 获取服务状态和可用并发数
        
        返回中关键字段:
        - max_concurrent_requests: 当前可用最大并发（GPU数 × 单GPU并发）
        - servers: 各 GPU 后端状态
        """
        async with httpx.AsyncClient() as client:
            resp = await client.get(f"{self.router_url}/health")
            resp.raise_for_status()
            return resp.json()

    async def get_chunk_size(self) -> int:
        """根据 GPU 健康状态动态计算每次提交的文件数"""
        health = await self.health_check()
        return health["max_concurrent_requests"]  # 当前: 2 GPU × 3 = 6

    async def submit_chunk(self, file_paths: list[Path]) -> str:
        """POST /tasks — 提交一批文件，返回 task_id
        
        使用 response_format_zip=true，结果以 ZIP 包返回
        """
        files = []
        file_handles = []
        for p in file_paths:
            fh = open(p, "rb")
            file_handles.append(fh)
            files.append(("files", (p.name, fh, "application/octet-stream")))
        
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(
                    f"{self.router_url}/tasks",
                    files=files,
                    data={
                        "return_md": "true",
                        "return_images": "true",
                        "return_content_list": "true",
                        "response_format_zip": "true",
                    },
                )
                resp.raise_for_status()
                return resp.json()["task_id"]
        finally:
            for fh in file_handles:
                fh.close()

    async def poll_until_done(self, task_id: str, interval: float = 3.0) -> dict:
        """轮询直到任务完成或失败
        
        返回: {"status": "completed"|"failed", "error": str|None, ...}
        """
        async with httpx.AsyncClient() as client:
            while True:
                resp = await client.get(f"{self.router_url}/tasks/{task_id}")
                resp.raise_for_status()
                status = resp.json()
                if status["status"] in ("completed", "failed"):
                    return status
                await asyncio.sleep(interval)

    async def download_result_zip(self, task_id: str) -> bytes:
        """GET /tasks/{task_id}/result — 下载 ZIP 结果包"""
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.get(f"{self.router_url}/tasks/{task_id}/result")
            resp.raise_for_status()
            return resp.content  # ZIP 二进制数据

    @staticmethod
    def extract_zip(zip_bytes: bytes, raw_dir: Path):
        """解压 ZIP 到 raw/ 目录（只读，不修改解压后的文件）
        
        ZIP 内部结构:
        {filename}/hybrid_auto/
          {filename}.md
          {filename}_content_list.json
          images/
            abc123.jpg
        
        解压后重组为:
        raw_dir/{filename}/
          {filename}.md
          {filename}_content_list.json
          images/
            abc123.jpg
        
        raw_dir 通常为 data/batches/{batch_id}/raw/
        """
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            zf.extractall(raw_dir)
        # 根据实际 ZIP 内部结构，可能需要 flatten hybrid_auto 子目录
```

**设计要点:**
- 不提供 `parse_file_sync` 方法 — 单文件是 `submit_chunk([single_file])` 的特例
- `get_chunk_size()` 动态获取并发能力，不硬编码
- ZIP 格式避免了 JSON 中 base64 编码的开销，图片直接是文件
- 轮询间隔 3 秒，避免对 Router 造成压力

### 7.2 图谱构建 (`build_service.py`)

```python
from raganything import RAGAnything, RAGAnythingConfig

async def build_graph(project_id):
    """构建/增量更新图谱。支持首次构建和追加新数据源两种场景。"""
    project = get_project(project_id)
    
    # 初始化 RAG-Anything（推荐方式：不手动创建 LightRAG）
    # 同一个 working_dir 可多次初始化，LightRAG 会加载已有数据
    # 三模型独立配置: 项目级覆盖 > 全局默认（与 rag_instance_manager 相同模式）
    llm_cfg = resolve_model_config(project.llm_config, global_config["llm"])
    emb_cfg = resolve_model_config(project.embedding_config, global_config["embedding"])
    vis_cfg = resolve_model_config(project.vision_config, global_config["vision"])
    
    config = RAGAnythingConfig(
        working_dir=project.working_dir,
        enable_image_processing=True,
        enable_table_processing=True,
        enable_equation_processing=True,
    )
    rag = RAGAnything(
        config=config,
        llm_model_func=get_llm_func(llm_cfg),         # provider/model/base_url/api_key
        vision_model_func=get_vision_func(vis_cfg),    # 可以是完全不同的服务
        embedding_func=get_embedding_func(emb_cfg),    # 独立的 URL 和 key
        lightrag_kwargs={
            "addon_params": {
                "entity_types": project.entity_types or default_entity_types,
                "language": project.language or "Chinese",
            },
            "chunk_token_size": 1200,
            "chunk_overlap_token_size": 100,
        },
    )
    # 注意: 不需要手动调用 initialize_storages()
    # RAGAnything 会在首次 API 调用时通过 _ensure_lightrag_initialized() 自动初始化
    
    # 仅处理 pending 状态的数据源（支持增量构建）
    # project_sources 始终是文件级记录（batch 类型在添加时已展开）
    # 通过 JOIN literature_metadata 获取 content_list_local_path 等字段
    pending_sources = await get_pending_sources_with_metadata(project_id)
    # → list of {source_id, file_id, file_name, content_list_local_path, original_file_hash}
    #   SQL: SELECT ps.id, ps.file_id, lm.name, lm.content_list_local_path, lm.original_file_hash
    #        FROM project_sources ps
    #        JOIN literature_metadata lm ON ps.file_id = lm.id
    #        WHERE ps.project_id = ? AND ps.insert_status = 'pending'
    
    if not pending_sources:
        return
    
    update_project_status(project_id, "building")
    completed = 0
    
    try:
        for src in pending_sources:
            await update_source_status(src.source_id, "processing")
            update_build_progress(project_id, total=len(pending_sources), completed=completed, current_file=src.file_name)
            await ws_manager.send_to_project(project_id, {
                "type": "build_progress", "total": len(pending_sources),
                "completed": completed, "current_file": src.file_name,
            })
            
            try:
                content_list = load_content_list_local(src.content_list_local_path)
                
                await rag.insert_content_list(
                    content_list=content_list,
                    file_path=src.file_name,           # 引用标识（论文名）
                    doc_id=src.original_file_hash,      # 文件哈希去重
                )
                # LightRAG 层自动去重: 相同 doc_id 的文档会被识别为 DUPLICATE 并跳过
                # 不同文档中的同名实体在图谱中自动合并
                
                await update_source_status(src.source_id, "completed")
                completed += 1
            except Exception as e:
                await update_source_status(src.source_id, "failed", error_message=str(e))
        
        update_build_progress(project_id, total=len(pending_sources), completed=completed)
        await update_graph_stats(project_id, rag)  # 更新 node_count, edge_count
        await rag_manager.invalidate(project_id)  # 刷新缓存（图谱数据已变更）
        update_project_status(project_id, "ready")
    finally:
        if rag.lightrag:
            await rag.lightrag.finalize_storages()  # 释放本地实例持有的文件句柄和连接


async def update_graph_stats(project_id: int, rag: RAGAnything):
    """从 LightRAG 底层图存储获取节点/边数量
    
    默认 graph_storage = NetworkX，底层是 nx.Graph:
    - chunk_entity_relation_graph._graph.number_of_nodes()
    - chunk_entity_relation_graph._graph.number_of_edges()
    """
    lightrag = rag.lightrag
    graph_storage = lightrag.chunk_entity_relation_graph
    
    # NetworkXStorage 的 _graph 属性是 nx.Graph 实例
    if hasattr(graph_storage, '_graph') and graph_storage._graph is not None:
        node_count = graph_storage._graph.number_of_nodes()
        edge_count = graph_storage._graph.number_of_edges()
    else:
        # fallback: 通过 get_all_labels 计数（仅节点数，边数需其他方式）
        labels = await graph_storage.get_all_labels()
        node_count = len(labels)
        edge_count = 0
    
    await db_update_project(project_id, node_count=node_count, edge_count=edge_count)
```

### 7.3 图谱服务 (`graph_service.py`)

完整镜像 LightRAG Graph API，支持标签查询、子图检索、实体/关系 CRUD、合并。
所有方法通过 `rag_manager` 获取缓存实例，无需手动 finalize。

```python
from lightrag.types import KnowledgeGraph

async def _get_lightrag(project_id):
    rag = await rag_manager.get_rag(project_id)
    return rag.lightrag

# ── 标签查询 ──

async def get_labels(project_id) -> list[str]:
    lightrag = await _get_lightrag(project_id)
    return await lightrag.get_graph_labels()

async def get_popular_labels(project_id, limit: int = 300) -> list[str]:
    """按节点度排序（连接数最多的实体优先）"""
    lightrag = await _get_lightrag(project_id)
    graph = lightrag.chunk_entity_relation_graph
    if hasattr(graph, '_graph') and graph._graph is not None:
        degree_sorted = sorted(graph._graph.degree(), key=lambda x: x[1], reverse=True)
        return [name for name, _ in degree_sorted[:limit]]
    return (await lightrag.get_graph_labels())[:limit]

async def search_labels(project_id, query: str, limit: int = 50) -> list[str]:
    """模糊搜索标签"""
    all_labels = await get_labels(project_id)
    q = query.lower()
    return [l for l in all_labels if q in l.lower()][:limit]

# ── 子图检索 ──

async def get_graph_data(project_id, node_label: str, max_depth: int = 3,
                        max_nodes: int = config.lightrag.max_graph_nodes):  # 从 config.yaml 读取默认值
    lightrag = await _get_lightrag(project_id)
    kg: KnowledgeGraph = await lightrag.get_knowledge_graph(
        node_label=node_label,
        max_depth=max_depth,
        max_nodes=max_nodes,
    )
    return kg

# ── 实体 CRUD ──

async def entity_exists(project_id, name: str) -> bool:
    lightrag = await _get_lightrag(project_id)
    return await lightrag.get_entity(name) is not None

async def create_entity(project_id, entity_name: str, entity_data: dict) -> dict:
    lightrag = await _get_lightrag(project_id)
    return await lightrag.create_entity(entity_name, entity_data)

async def edit_entity(project_id, entity_name: str, updated_data: dict,
                      allow_rename: bool = False, allow_merge: bool = False) -> dict:
    lightrag = await _get_lightrag(project_id)
    return await lightrag.edit_entity(entity_name, updated_data,
                                      allow_rename=allow_rename, allow_merge=allow_merge)

async def merge_entities(project_id, entities_to_change: list[str], entity_to_change_into: str) -> dict:
    lightrag = await _get_lightrag(project_id)
    return await lightrag.merge_entities(entities_to_change, entity_to_change_into)

# ── 关系 CRUD ──

async def create_relation(project_id, source_entity: str, target_entity: str, relation_data: dict) -> dict:
    lightrag = await _get_lightrag(project_id)
    return await lightrag.create_relation(source_entity, target_entity, relation_data)

async def edit_relation(project_id, source_id: str, target_id: str, updated_data: dict) -> dict:
    lightrag = await _get_lightrag(project_id)
    return await lightrag.edit_relation(source_id, target_id, updated_data)
```

### 7.4 问答服务 (`query_service.py`)

三个端点：同步问答、流式问答、纯数据检索。

```python
from lightrag import QueryParam

def _build_query_param(mode: str = "mix", top_k: int = 60, chunk_top_k: int = 20,
                       conversation_history: list = None,
                       include_references: bool = True,
                       user_prompt: str = None, **overrides) -> QueryParam:
    """统一构建 QueryParam，所有端点共用"""
    return QueryParam(
        mode=mode,
        top_k=top_k,
        chunk_top_k=chunk_top_k,
        conversation_history=conversation_history or [],
        include_references=include_references,
        user_prompt=user_prompt,
        **overrides,
    )


async def query(project_id, query_text: str, mode: str = "mix", multimodal_content: list = None,
                top_k: int = 60, chunk_top_k: int = 20, conversation_history: list = None,
                include_references: bool = True, user_prompt: str = None):
    """同步问答 — 完整返回答案文本"""
    rag = await rag_manager.get_rag(project_id)
    param = _build_query_param(mode=mode, top_k=top_k, chunk_top_k=chunk_top_k,
                               conversation_history=conversation_history,
                               include_references=include_references,
                               user_prompt=user_prompt)
    
    if multimodal_content:
        result = await rag.aquery_with_multimodal(
            query=query_text,
            multimodal_content=multimodal_content,
            param=param,
        )
    else:
        result = await rag.aquery(query=query_text, param=param)
    
    return result


async def query_stream(project_id, query_text: str, mode: str = "mix",
                       top_k: int = 60, chunk_top_k: int = 20,
                       conversation_history: list = None, user_prompt: str = None):
    """流式问答 — 返回 AsyncIterator[str]
    
    注意: 流式模式不支持 multimodal_content（VLM 增强需完整上下文）
    """
    rag = await rag_manager.get_rag(project_id)
    param = _build_query_param(mode=mode, top_k=top_k, chunk_top_k=chunk_top_k,
                               conversation_history=conversation_history,
                               user_prompt=user_prompt, stream=True)
    
    result = await rag.aquery(query=query_text, param=param)
    return result  # AsyncIterator[str]


async def query_data(project_id, query_text: str, mode: str = "mix",
                     top_k: int = 60, chunk_top_k: int = 20):
    """纯数据检索 — 返回结构化的实体/关系/chunk，不调用 LLM 生成
    
    LightRAG 的 only_need_context=True 模式：执行检索流程但跳过 LLM 生成，
    直接返回检索到的上下文数据（实体、关系、文本 chunk）。
    """
    rag = await rag_manager.get_rag(project_id)
    param = _build_query_param(mode=mode, top_k=top_k, chunk_top_k=chunk_top_k, only_need_context=True)
    
    result = await rag.aquery(query=query_text, param=param)
    return result  # 结构化的检索上下文
```

**路由实现:**
```python
from fastapi import APIRouter
from fastapi.responses import StreamingResponse
import json

router = APIRouter(prefix="/api/projects/{project_id}")

@router.post("/query")
async def query_endpoint(project_id: int, body: QueryRequest):
    result = await query_service.query(
        project_id, body.query, body.mode, body.multimodal_content,
        body.top_k, body.chunk_top_k, body.conversation_history, body.include_references, body.user_prompt)
    return {"answer": result}

@router.post("/query/stream")
async def query_stream_endpoint(project_id: int, body: QueryRequest):
    async def event_generator():
        async for chunk in await query_service.query_stream(
                project_id, body.query, body.mode,
                body.top_k, body.chunk_top_k, body.conversation_history, body.user_prompt):
            yield f"data: {json.dumps({'content': chunk})}\n\n"
        yield "data: [DONE]\n\n"
    return StreamingResponse(event_generator(), media_type="text/event-stream")

@router.post("/query/data")
async def query_data_endpoint(project_id: int, body: QueryRequest):
    result = await query_service.query_data(project_id, body.query, body.mode, body.top_k, body.chunk_top_k)
    return {"data": result}
```

### 7.5 后处理 (`image_service.py`)

从 `raw/` 读取原始文件，处理后写入独立目录（`markdown/`、`content_list/`），**不修改 raw/ 中的任何文件**。

content_list 后处理逻辑与 RAG-Anything `parser.py` `_load_content_list_from_output()` 对齐：
- **字段名兼容**: MinerU 2.0 将 `img_caption` → `image_caption`、`img_footnote` → `image_footnote`，双向同步确保新旧版本均可用
- **三个路径字段**: `img_path`、`table_img_path`、`equation_img_path` 全部从相对路径转为绝对路径（指向 `raw/` 中的原始图片）
- **安全检查**: `is_relative_to()` 防止路径穿越攻击

> 为什么需要我们处理：`insert_content_list()` 直接接收 content_list，不经过 MineruParser，因此不会触发 RAG-Anything 内部的路径转换（仅 `parse_document` 流程才会执行）。

```python
import json
import uuid
from pathlib import Path

async def process_file_output(
    file_id: int,
    raw_dir: Path,              # data/batches/{batch_id}/raw/{filename}/ （只读，不修改）
    batch_dir: Path,            # data/batches/{batch_id}/
    file_bucket: str,
    minio_service: MinioService,
    db_session,
) -> dict:
    """处理单个文件的 MinerU 原始产出
    
    输入: raw_dir 包含 {filename}.md, {filename}_content_list.json, images/（只读）
    输出: 处理后的文件写入 batch_dir/markdown/ 和 batch_dir/content_list/
    
    处理:
    1. 图片: 从 raw/images/ 逐张上传到 MinIO 公开桶 → 创建 images 表记录
    2. Markdown: 替换图片相对路径为 MinIO 公开 URL → 写入 markdown/ + 上传到用户桶
    3. content_list: 更新 img_path 为绝对路径 → 写入 content_list/ + 上传到用户桶
    
    返回: {text_md_object_name, content_list_object_name, content_list_local_path, images_dir_local_path}
    """
    filename = raw_dir.name
    images_dir = raw_dir / "images"
    raw_md_file = raw_dir / f"{filename}.md"
    raw_cl_file = raw_dir / f"{filename}_content_list.json"
    
    # 创建输出目录
    md_out_dir = batch_dir / "markdown"
    cl_out_dir = batch_dir / "content_list"
    md_out_dir.mkdir(parents=True, exist_ok=True)
    cl_out_dir.mkdir(parents=True, exist_ok=True)
    
    # ── 1. 图片处理（从 raw/ 读取，上传到 MinIO，不修改原文件）──
    md_content = raw_md_file.read_text(encoding="utf-8") if raw_md_file.exists() else ""
    image_records = []
    
    if images_dir.exists():
        for img_path in images_dir.iterdir():
            if not img_path.is_file():
                continue
            # 上传到 MinIO 公开桶（UUID 命名）
            object_name = f"{uuid.uuid4()}{img_path.suffix}"
            minio_service.upload_file_to_public(object_name, img_path)
            public_url = minio_service.get_public_url(object_name)
            
            # 替换 Markdown 中的相对路径
            md_content = md_content.replace(f"images/{img_path.name}", public_url)
            md_content = md_content.replace(f"./images/{img_path.name}", public_url)
            
            image_records.append({
                "image_name": img_path.name,
                "image_object_name": object_name,
                "local_path": str(img_path.absolute()),  # 指向 raw/ 中的原始图片
            })
    
    for rec in image_records:
        await create_image_record(db_session, file_id, **rec)
    
    # ── 2. 处理后的 Markdown → markdown/ 目录 + MinIO ──
    processed_md_file = md_out_dir / f"{filename}.md"
    processed_md_file.write_text(md_content, encoding="utf-8")
    
    md_object_name = f"{uuid.uuid4()}.md"
    minio_service.upload_text(file_bucket, md_object_name, md_content)
    
    # ── 3. content_list 后处理 → content_list/ 目录 + MinIO ──
    content_list = json.loads(raw_cl_file.read_text(encoding="utf-8")) if raw_cl_file.exists() else []
    
    _FIELD_ALIASES = {"img_caption": "image_caption", "img_footnote": "image_footnote"}
    images_resolved = images_dir.resolve()  # 安全检查: 解析后路径必须落在 images/ 目录内
    
    for item in content_list:
        if not isinstance(item, dict):
            continue
        # 3a. 字段名双向同步
        for old_name, new_name in _FIELD_ALIASES.items():
            if old_name in item and new_name not in item:
                item[new_name] = item[old_name]
            elif new_name in item and old_name not in item:
                item[old_name] = item[new_name]
        # 3b. 路径转绝对（指向 raw/ 中的原始图片文件）
        # MinerU 的 img_path 含 images/ 前缀（如 "images/abc123.jpg"），相对于文档输出根目录
        # 因此解析基目录用 raw_dir（文档根），而非 images_dir
        for field in ("img_path", "table_img_path", "equation_img_path"):
            if field in item and item[field]:
                abs_path = (raw_dir / item[field]).resolve()
                if not abs_path.is_relative_to(images_resolved):
                    item[field] = ""   # 路径穿越或不在 images/ 目录内，清除
                    continue
                item[field] = str(abs_path)
    
    # 写入 content_list/ 目录（不修改 raw/ 中的原始文件）
    processed_cl_file = cl_out_dir / f"{filename}_content_list.json"
    processed_cl_file.write_text(json.dumps(content_list, ensure_ascii=False, indent=2), encoding="utf-8")
    
    cl_object_name = f"{uuid.uuid4()}.json"
    minio_service.upload_text(file_bucket, cl_object_name, json.dumps(content_list, ensure_ascii=False))
    
    return {
        "text_md_object_name": md_object_name,
        "content_list_object_name": cl_object_name,
        "content_list_local_path": str(processed_cl_file.absolute()),       # 指向 content_list/ 中的处理后文件
        "images_dir_local_path": str(images_dir.absolute()) if images_dir.exists() else None,  # 指向 raw/ 中的原始图片
    }
```

### 7.6 批次创建编排 (`batch_service.py`)

处理 `POST /api/batches` 的 API 层逻辑：文件接收、去重预检、入库、发 MQ 消息。

```python
from pathlib import Path

async def create_batch(
    name: str,
    source_type: str,           # "upload" | "server_path"
    file_bucket: str,
    files: list = None,         # source_type=upload 时的上传文件列表
    source_path: str = None,    # source_type=server_path 时的目录
    priority: int = 2,
    created_by: str = "lfl",
) -> dict:
    """创建批次 — API 层入口
    
    流程:
    1. 收集文件列表（上传 or 扫描目录）
    2. 创建 batches 记录
    3. 保存上传文件到 data/batches/{batch_id}/original/
    4. 发布 RabbitMQ 消息 → Worker 异步处理
    返回: batch 基本信息（id, name, status, total_files）
    """
    # 1. 收集文件
    if source_type == "upload":
        file_list = files  # FastAPI UploadFile 列表
    else:
        server_dir = Path(source_path)
        if not server_dir.is_dir():
            raise ValueError(f"Server path not found: {source_path}")
        file_list = [f for f in server_dir.iterdir()
                     if f.is_file() and f.suffix.lower() in (".pdf", ".docx", ".doc")]
    
    if not file_list:
        raise ValueError("No files to process")
    
    # 2. 创建批次记录
    batch = await create_batch_record(
        name=name, status="queued", priority=priority,
        source_type=source_type, source_path=source_path,
        file_bucket=file_bucket, total_files=len(file_list),
        created_by=created_by,
    )
    
    # 3. 保存上传文件到本地
    original_dir = Path(f"data/batches/{batch.id}/original")
    original_dir.mkdir(parents=True, exist_ok=True)
    
    if source_type == "upload":
        for upload_file in file_list:
            dest = original_dir / upload_file.filename
            with open(dest, "wb") as f:
                content = await upload_file.read()
                f.write(content)
    # server_path 模式: Worker 直接从 source_path 读取，不拷贝
    
    # 4. 发布消息到 RabbitMQ
    await queue_service.publish(
        queue="sci_mkg_tasks",
        body={"batch_id": batch.id},
        priority=priority,
    )
    
    return {"id": batch.id, "name": name, "status": "queued", "total_files": len(file_list)}
```

### 7.7 批次 Worker (`worker.py`)

Worker 作为 asyncio.Task 在 FastAPI lifespan 中启动（与 YOYO 相同模式）。
核心变化：按 chunk 提交异步任务到 MinerU Router，chunk 大小由 `/health` 动态决定。

```python
import asyncio
import json
import uuid
from pathlib import Path

async def start_consumer():
    """RabbitMQ 消费者主循环（启动时恢复中断任务 + 断线自动重连）"""
    # ── 启动恢复: 检查是否有中断的批次 ──
    interrupted = await find_batches_by_status("processing")
    for batch in interrupted:
        logger.info(f"恢复中断的批次 {batch.id} (从 chunk {batch.last_processed_chunk} 继续)")
        await process_batch(batch.id, resume=True)
    
    # ── 正常消费队列 ──
    while True:
        try:
            connection = await aio_pika.connect(rabbitmq_url)
            channel = await connection.channel()
            await channel.set_qos(prefetch_count=1)  # 不抢占: 处理完当前批次才取下一个
            queue = await channel.declare_queue(
                "sci_mkg_tasks", durable=True, arguments={"x-max-priority": 3}
            )
            async for message in queue:
                async with message.process():
                    data = json.loads(message.body)
                    await process_batch(data["batch_id"], resume=False)
        except Exception as e:
            logger.error(f"RabbitMQ 连接断开: {e}")
            await asyncio.sleep(5)


async def process_batch(batch_id: int, resume: bool = False):
    """处理一个批次 — 支持断点续传
    
    resume=True: 从 last_processed_chunk 之后恢复
    resume=False: 从头开始（新任务）
    """
    batch = await get_batch(batch_id)
    await update_batch_status(batch_id, "processing")
    
    # ── 1. 收集待处理文件 ──
    if batch.source_type == "upload":
        all_files = list_uploaded_files(batch_id)
    else:
        all_files = scan_server_path(batch.source_path)
    
    # ── 2. 去重（MinIO 上传推迟到步骤 5，避免 chunk 失败时产生孤儿对象）──
    to_process = []
    for fp in all_files:
        file_hash = compute_file_hash(fp)
        existing = await find_by_hash(file_hash)
        if existing:
            # 重复文件: 创建 batch_files(status='duplicate') 关联，不重新处理
            await create_batch_file(batch_id, existing.id, status="duplicate", filename=fp.name)
            await increment_counter(batch_id, "skipped_files")
            continue
        
        to_process.append((fp, file_hash))
    
    await update_batch_total(batch_id, len(all_files))
    
    if not to_process:
        await update_batch_status(batch_id, "completed")
        return
    
    # ── 3. 动态分块 ──
    chunk_size = await mineru_service.get_chunk_size()
    chunks = [to_process[i:i+chunk_size] for i in range(0, len(to_process), chunk_size)]
    
    # ── 4. 断点续传: 跳过已完成的 chunk ──
    start_chunk = batch.last_processed_chunk if resume else 0
    
    batch_dir = Path(f"data/batches/{batch_id}")
    raw_base = batch_dir / "raw"          # ZIP 解压目标（只读，不修改）
    raw_base.mkdir(parents=True, exist_ok=True)
    
    for chunk_idx in range(start_chunk, len(chunks)):
        chunk = chunks[chunk_idx]
        file_paths = [item[0] for item in chunk]
        
        # 跳过已处理的文件（断点续传时同一 chunk 内可能部分完成）
        if resume:
            chunk = [(fp, fh) for fp, fh in chunk
                     if not await has_batch_file(batch_id, file_hash=fh)]
            if not chunk:
                continue
            file_paths = [item[0] for item in chunk]
        
        await ws_manager.send_to_batch(batch_id, {
            "type": "chunk_progress",
            "chunk": chunk_idx + 1,
            "total_chunks": len(chunks),
            "files_in_chunk": len(file_paths),
        })
        
        try:
            # 提交到 MinerU Router（异步 + ZIP）
            task_id = await mineru_service.submit_chunk(file_paths)
            status = await mineru_service.poll_until_done(task_id)
            
            if status["status"] == "failed":
                for fp, fh in chunk:
                    await create_batch_file(batch_id, None, status="failed", 
                                           error=status.get("error"), filename=fp.name)
                    await increment_counter(batch_id, "failed_files")
                # chunk 失败不中断整个批次，继续下一个 chunk
                # 此时尚未上传 MinIO，不产生孤儿对象
                await update_last_chunk(batch_id, chunk_idx + 1)
                continue
            
            # 下载 ZIP 并解压到 raw/（只读目录，后续不修改）
            zip_bytes = await mineru_service.download_result_zip(task_id)
            mineru_service.extract_zip(zip_bytes, raw_base)
            
        except Exception as e:
            for fp, fh in chunk:
                await create_batch_file(batch_id, None, status="failed",
                                       error=str(e), filename=fp.name)
                await increment_counter(batch_id, "failed_files")
            await update_last_chunk(batch_id, chunk_idx + 1)
            continue
        
        # ── 5. 逐文件后处理（从 raw/ 读取，写入 markdown/ + content_list/）──
        for fp, file_hash in chunk:
            file_raw_dir = raw_base / fp.stem    # raw/{filename}/（只读）
            if not file_raw_dir.exists():
                await create_batch_file(batch_id, None, status="failed",
                                       error="Output not found in ZIP", filename=fp.name)
                await increment_counter(batch_id, "failed_files")
                continue
            
            try:
                # 上传原始文件到 MinIO（推迟到 MinerU 成功后，避免 chunk 失败时产生孤儿对象）
                original_obj_name = f"{uuid.uuid4()}{fp.suffix}"
                minio_service.upload_file(batch.file_bucket, original_obj_name, fp)
                
                # 创建 literature_metadata（唯一文件记录）
                file_id = await create_metadata_record(
                    name=fp.name,
                    original_file_format=fp.suffix.lstrip("."),
                    original_file_hash=file_hash,
                    file_bucket=batch.file_bucket,
                    original_file_object_name=original_obj_name,
                )
                
                # 后处理: 读 raw/ → 图片上传 MinIO → Markdown 写 markdown/ → content_list 写 content_list/
                result = await image_service.process_file_output(
                    file_id=file_id,
                    raw_dir=file_raw_dir,       # 只读
                    batch_dir=batch_dir,         # markdown/ + content_list/ 写入此目录下
                    file_bucket=batch.file_bucket,
                    minio_service=minio_service,
                    db_session=db_session,
                )
                await update_metadata_paths(file_id, **result)
                
                # batch_files 在后处理完成后才创建，避免异常时产生双重记录
                await create_batch_file(batch_id, file_id, status="processed", filename=fp.name)
                await increment_counter(batch_id, "processed_files")
                
            except Exception as e:
                await create_batch_file(batch_id, None, status="failed",
                                       error=str(e), filename=fp.name)
                await increment_counter(batch_id, "failed_files")
            
            await ws_manager.send_to_batch(batch_id, {
                "type": "file_status",
                "filename": fp.name,
                "batch_progress": await get_batch_progress(batch_id),
            })
        
        # ── chunk 完成，持久化进度（断点续传关键） ──
        await update_last_chunk(batch_id, chunk_idx + 1)
    
    # ── 6. 批次完成 ──
    await update_batch_status(batch_id, "completed")
    await ws_manager.send_to_batch(batch_id, {"type": "batch_completed"})
```

**Worker 设计要点:**
- 与 YOYO 相同模式: 作为 asyncio.Task 在 FastAPI lifespan 中启动，非独立进程
- **不抢占**: `prefetch_count=1`，正在处理的批次必须完成所有 chunk 后才取下一个
- **断点续传**: `last_processed_chunk` 记录进度，启动时恢复 `status='processing'` 的中断批次
- **batch_files 多对多**: 后处理完成后创建 `status='processed'`（避免异常时双重记录），重复文件创建 `status='duplicate'`
- 不区分单文件/批量: 单文件 = chunk 中 1 个文件的批量
- 分块提交: chunk_size 从 `GET /health` 动态获取，当前 2×GPU×3=6
- ZIP 解压到 `raw/`（只读），后处理产出写入 `markdown/` + `content_list/`（不修改原始文件）
- 去重前置: 在提交 MinerU 之前过滤重复文件，避免浪费 GPU 资源
- chunk 失败不中断批次: 记录失败后继续处理下一个 chunk
- 进度推送: chunk 级 + 文件级 WebSocket 通知

## 8. 配置文件

### 8.1 config.yaml

```yaml
# ===== 基础设施 =====

postgresql:
  url: "postgresql+asyncpg://postgres:root@192.168.199.200:5433/sci_mkg"
  pool_size: 10
  max_overflow: 20
  pool_recycle: 300

minio:
  endpoint: "hydroenvmech.cn:5122"
  access_key: "admin"
  secret_key: "adminpw123"
  secure: false                     # HTTP, 非 HTTPS
  default_bucket: "sci-mkg"        # 原始文件、Markdown、content_list
  images_bucket: "sci-mkg-images"  # 图片（公开读）
  sign_expiry_days: 7

rabbitmq:
  url: "amqp://user:pw123!@#@192.168.199.200:5672/"
  queue_name: "sci_mkg_tasks"
  max_priority: 3

# ===== MinerU Router v3.1 =====

mineru:
  router_url: "http://192.168.199.73:9501"
  timeout: 600                      # 异步任务轮询总超时（秒）
  poll_interval: 3                  # 轮询间隔（秒）
  # chunk_size 不在此配置 — 由 GET /health → max_concurrent_requests 动态决定

# ===== AI 模型（三模型独立配置，可用不同 provider/URL/key）=====

llm:
  provider: "openai"                # openai / ollama / azure
  model: "gpt-4o-mini"
  base_url: "${LLM_BASE_URL}"      # 每个模型独立 URL
  api_key: "${LLM_API_KEY}"

embedding:
  provider: "openai"
  model: "text-embedding-3-small"
  base_url: "${EMBEDDING_BASE_URL}"
  api_key: "${EMBEDDING_API_KEY}"
  dimensions: 1536                  # embedding 维度

vision:
  provider: "openai"
  model: "gpt-4o"
  base_url: "${VISION_BASE_URL}"    # VL 模型可以是完全不同的服务
  api_key: "${VISION_API_KEY}"

# ===== LightRAG 默认参数 =====

lightrag:
  # 自定义 Schema（全局默认，项目级可覆盖）
  entity_types:                     # 实体类型（传给 addon_params.entity_types）
    - person
    - organization
    - location
    - event
    - concept
    - method
    - material
    - equation
    - dataset
  # relation_types: []              # 关系类型（可选，见下方说明）
  language: "Chinese"
  max_graph_nodes: 1000
  chunk_token_size: 1200
  chunk_overlap_token_size: 100

# ===== 存储路径 =====

storage:
  data_dir: "data"                  # 数据根目录
  batches_dir: "data/batches"       # 批次产出 (本地文件系统)
  graphs_dir: "data/graphs"         # 图谱 working_dir (本地文件系统)

# ===== 应用 =====

app:
  default_user: "lfl"
  cors_origins: ["http://localhost:5173", "http://localhost:3000"]
```

### 8.2 .env.example

```env
# 三模型独立配置（可以是不同的 provider / URL / key）

# LLM（文本生成）
LLM_API_KEY=sk-xxx
LLM_BASE_URL=https://api.openai.com/v1

# Embedding（词嵌入）
EMBEDDING_API_KEY=sk-xxx
EMBEDDING_BASE_URL=https://api.openai.com/v1

# Vision/VL（多模态视觉）
VISION_API_KEY=sk-xxx
VISION_BASE_URL=https://api.openai.com/v1

# 如果三个模型共用同一个 key/url，可以只设一组：
# LLM_API_KEY=sk-xxx
# LLM_BASE_URL=https://api.openai.com/v1
# EMBEDDING_API_KEY=${LLM_API_KEY}
# EMBEDDING_BASE_URL=${LLM_BASE_URL}
# VISION_API_KEY=${LLM_API_KEY}
# VISION_BASE_URL=${LLM_BASE_URL}

# Ollama 示例（本地部署，无需 key）:
# LLM_BASE_URL=http://localhost:11434
# LLM_API_KEY=ollama
# EMBEDDING_BASE_URL=http://localhost:11434
# EMBEDDING_API_KEY=ollama
```

## 9. 依赖清单

### 9.1 后端 (requirements.txt)

```
# Web 框架
fastapi>=0.115.0
uvicorn[standard]>=0.30.0

# 数据库
sqlalchemy[asyncio]>=2.0.35
asyncpg>=0.30.0

# 对象存储
minio>=7.2.9

# 消息队列
aio-pika>=9.4.0

# HTTP 客户端
httpx>=0.27.0

# 核心依赖 — 知识图谱
lightrag-hku
raganything

# 配置
pyyaml>=6.0.2
python-dotenv>=1.0.1

# 其他
python-multipart>=0.0.12
websockets>=13.1
```

### 9.2 前端 (package.json 核心依赖)

```
react, react-dom, react-router-dom     # 框架
@react-sigma/core, sigma, graphology   # 图谱可视化
@react-sigma/layout-forceatlas2        # 布局算法
tailwindcss, @headlessui/react         # UI
axios                                  # HTTP 客户端
zustand                                # 状态管理
react-markdown, rehype-raw, remark-math, katex  # Markdown 渲染
minisearch                             # 图谱节点搜索
```

## 10. 开发阶段

### Phase 1: 后端骨架 + 批次处理（核心可用）

1. 项目初始化（目录、配置、依赖）
2. 数据库模型 + 迁移（batches, literature_metadata, images）
3. MinerU 调用服务
4. 批次处理流程（提交 → 解析 → 存储 → 元数据）
5. 文件浏览/预览 API
6. RabbitMQ worker
7. WebSocket 进度推送

**产出**: 可以通过 API 提交批次、处理 PDF、浏览结果

### Phase 2: 图谱项目管理 + 构建 + 问答

1. graph_projects / project_sources 表
2. 项目 CRUD API + 数据源管理
3. RAG 实例缓存（`rag_instance_manager.py`）
4. 图谱构建服务（增量 + 状态追踪）
5. 图谱 API（标签/子图/实体关系 CRUD — 镜像 LightRAG）
6. 问答 API（同步/流式/纯数据检索）
7. 异步构建 + WebSocket 进度推送

**产出**: 完整的项目级 API，每个项目等同独立 LightRAG 实例，支持外部系统集成

### Phase 3: 前端

1. Vite + React + Tailwind 项目初始化
2. 布局 + 侧边栏导航 + 路由
3. 批次管理页面（列表、创建、详情、进度）
4. 文件浏览/预览页面
5. 项目列表页面
6. **项目详情页（LightRAG WebUI 风格）**
   - 图谱 Tab: Sigma.js 可视化 + 搜索 + 属性面板 + 实体/关系编辑
   - 问答 Tab: 聊天界面 + 流式响应 + 多模态输入 + 引用展示
   - 数据源 Tab: 文件列表 + 添加批次 + 构建状态
   - 设置 Tab: 模型配置 + entity_types 编辑
7. 全局设置页面

**产出**: 完整的前端 UI，每个项目页面即一个完整的知识图谱交互界面

### Phase 4: 打磨

1. 错误处理完善
2. 批量操作优化
3. API Key 认证（可选，per-project）
4. 文档

## 11. 关键设计决策记录

| 决策 | 选择 | 理由 |
|------|------|------|
| LightRAG 集成方式 | Python 包直接调用 | 避免多服务通信开销，可直接用 `get_knowledge_graph()` |
| MinerU 调用方式 | HTTP API (Router) | 已有 GPU 服务在运行，无需本地安装 |
| 图谱可视化 | Sigma.js（与 LightRAG 同技术栈） | 数据格式完全兼容，可借鉴组件结构 |
| 问答统一用 RAG-Anything | 而非 LightRAG | RAG-Anything 支持多模态问答，是 LightRAG 的超集 |
| 文件存储 | PostgreSQL + MinIO | 沿用已有基础设施，不重复建设 |
| 图谱存储 | 文件系统（LightRAG 默认） | 先用默认方案快速跑通，后续可切换 |
| 前端框架 | React + Tailwind CSS | 与 LightRAG WebUI 技术栈一致 |
| 用户体系 | 暂不需要 | created_by 字段区分即可 |
| 自定义实体类型 | LightRAG `addon_params.entity_types` | 项目级 jsonb 覆盖全局默认；关系类型由 LLM 自由抽取，不支持约束 |
| content_list 保存 | MinerU 解析时必须请求 | 这是图谱构建的输入，必须在批次处理阶段保存 |
| 三模型独立 URL | llm/embedding/vision 各自 provider+url+key | 实际部署中三者往往是不同服务（如 Ollama+OpenAI+本地 VL） |
| Embedding 锁定 | 项目创建后不可更换 embedding 模型 | LightRAG 要求同一 working_dir 内 embedding 维度一致；切换需清空重建 |
| 增量图谱构建 | LightRAG `doc_status.filter_keys()` 内置去重 | 相同 doc_id 跳过，同名实体自动合并；无需外部去重逻辑 |
| RAG 实例缓存 | LRU cache + asyncio.Lock | 每次请求重建实例成本太高（磁盘 I/O）；invalidate 在构建完成/配置变更时触发 |
| 项目级 API | `/api/projects/{id}/...` 镜像 LightRAG 路由 | 每个项目等同独立 LightRAG 实例；外部系统可直接集成；同一 FastAPI 实例路由隔离 |
| 流式/非流式分离 | `/query` + `/query/stream` 两个端点 | 避免单端点内判断 stream 参数导致返回类型不一致；SSE 兼容性好 |
| 纯数据检索 | `/query/data` 用 `only_need_context=True` | 前端可直接获取检索到的实体/关系/chunk，用于自定义展示或调试 |
| 图谱 CRUD | 镜像 LightRAG entity/relation create/edit/merge | 用户可在前端手动修正 LLM 抽取错误，提升图谱质量 |
| MinIO 对象名 | 统一 UUID + 扩展名 | 原始文件名含中文/空格/特殊字符会导致 MinIO 报错；原始文件名仅存 DB `name` 字段 |
| 本地目录分离 | raw/(只读) + markdown/ + content_list/ | 不修改 MinerU 原始产出，方便排查/重跑；RAG-Anything 读处理后文件，图片路径指向 raw/ |
| 批次-文件多对多 | `batch_files` 关联表 | 跨桶去重；同一文件可出现在多个批次中而不重复解析 |
| 项目数据源展开 | batch 类型添加时展开为逐文件记录 | `build_service` 统一按文件遍历；`UNIQUE(project_id, file_id)` 去重 |
