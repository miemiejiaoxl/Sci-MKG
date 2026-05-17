# Progress Log

## Session: 2026-05-17
### Phase 1: Review & Identify Issues — complete
### Phase 2 (first pass): MinerU pipeline + DB redesign — complete

## Session: 2026-05-18

### Phase 2 (round 2): 8 design issues — complete
- Async + ZIP, dynamic concurrency, no single-file mode, object keys, cross-bucket dedup

### Phase 2 (round 3): 5 more design issues — complete

| # | Issue | Resolution |
|---|-------|-----------|
| 1 | content_list img_path is relative in MinerU output | Confirmed: RAG-Anything does NOT auto-resolve. Our post-processing is required. Added explicit notes in directory structure and code. |
| 2 | Need batch_files many-to-many table | Added Section 4.3 `batch_files` table (batch_id, file_id, status: processed/duplicate/failed). Updated dedup strategy and worker code. Removed `batch_id` FK from literature_metadata. |
| 3 | Use object_name not URL/key | Renamed all `*_object_key` → `*_object_name` throughout plan. Clarified: store MinIO object name, generate URLs on-demand. |
| 4 | Priority: no preemption | Added: prefetch_count=1, no interruption mid-batch, priority only affects queue ordering. Documented in batches table section. |
| 5 | Task resumption | Added `last_processed_chunk` field, `paused` status, startup recovery logic in worker. Worker checks for interrupted batches on startup. |

- Files modified:
  - docs/project-plan.md: Sections 2.2, 3, 4.2-4.4, 7.5, 7.6

### Phase 2 (round 6): 全面审查 — 10 项问题修复 — complete

| # | Issue | Resolution |
|---|-------|-----------|
| A1 | project_sources batch 展开逻辑缺失 | file_id 始终填充；batch 类型添加时展开为逐文件记录；build_service JOIN literature_metadata |
| A2 | graph/query service 每请求重建实例 | 新增 Section 7.0 `rag_instance_manager.py` LRU 缓存；graph/query service 通过 rag_manager 获取 |
| A3 | 公开桶图片命名冲突 | object_name 加 `file_hash[:12]/` 前缀 |
| A4 | md_object_name 用了 file_id 而非 batch_id | 改为 `files/{file_hash[:12]}/{filename}.*` 按文件哈希组织 |
| A5 | QueryParam 未透传 | API 请求体新增 top_k + conversation_history；query_service 透传 kwargs |
| B6 | update_graph_stats 实现不明 | 从 NetworkX `_graph.number_of_nodes/edges()` 获取 |
| B7 | 批次删除级联未描述 | Section 5.8 详述 DB/MinIO/本地文件/孤儿检查 |
| B8 | 项目删除清理未描述 | Section 5.8 详述 working_dir 删除 + rag_manager.invalidate |
| B9 | 流式问答未设计 | query_stream() + SSE StreamingResponse，基于 LightRAG QueryParam(stream=True) |
| B10 | batch_service.py 缺失 | 新增 Section 7.6 batch_service：文件接收/入库/发 MQ |

- Files modified: docs/project-plan.md (Sections 4.6, 5.3, 5.5, 5.8新增, 7.0新增, 7.2, 7.3, 7.4, 7.6新增, 目录结构)

### Phase 2 (round 5): 增量插入设计 — complete

- 确认 LightRAG 内置去重机制：`doc_status.filter_keys()` 自动识别已处理文档，标记为 DUPLICATE 跳过
- 确认同名实体跨文档自动合并
- 更新 Section 2.2 阶段二：增量构建流程 + 去重机制说明
- 更新 Section 4.5 `graph_projects`：status 支持 ready→building→ready 循环
- 重构 Section 7.2 `build_service.py`：仅处理 pending 数据源 + 逐文件状态追踪 + 错误隔离
- 更新 Section 5.3 API：增加 DELETE sources 端点，build 端点说明增量语义
- Files modified: docs/project-plan.md (Sections 2.2, 4.5, 5.3, 7.2)

### Phase 2 (round 4): RAG-Anything 路径处理对齐 — complete

- 研究了 RAG-Anything `parser.py` `_load_content_list_from_output()` 的内部路径处理逻辑
- 发现三个路径字段需处理：`img_path`、`table_img_path`、`equation_img_path`
- 发现 MinerU 2.0 字段名变更：`img_caption` → `image_caption`、`img_footnote` → `image_footnote`
- 更新 Section 7.5 `image_service.py` 后处理代码，与 RAG-Anything 内部逻辑完全对齐
- 更新 Section 3 目录结构注释

### Phase 2 (round 7): 用户三大必需要求 — complete

**R1: 三模型独立 URL（LLM / Embedding / Vision）— complete**
**R2: 自定义 Schema — complete**
**R3: 项目级 API 端点（LightRAG 风格）— complete**

### Phase 2 (round 8): 全面审查修复 — 8 项 — complete
### Phase 2 (round 9): 第二轮全面审查 — 14 项 — complete
### Phase 2 (round 10): 第三轮全面审查 — 7 项 — complete
### Phase 2 (round 11): 第四轮全面审查 — 0 项 — complete

**规划文档定稿**: 29 项累计修复，0 残留，20 项交叉检查全部通过。
- 产出: `docs/project-readiness-report.md` — 结论: 可以开始开发

---

## Session: 2026-05-18 (Implementation Session)

### Phase 0: Pre-Preparation — in_progress

**技能扫描 (12 skills)**:
| Skill | Relevance | Usage |
|-------|-----------|-------|
| planning-with-files | ✅ Active | 全程使用 |
| code-review-skill | ✅ Relevant | 每个里程碑后审查 |
| code-simplifier | ✅ Relevant | 代码精简 |
| webapp-uat | ✅ Relevant | Phase 3 前端测试 |
| mineru-ai | ❌ | CLI工具，非Router API |
| fastmcp-builder | ❌ | MCP服务器，非本项目 |
| paper-finder / doi-finder | ❌ | 论文搜索，非本项目 |
| pptx / openfoam / cdem | ❌ | 完全无关 |

**决策: 使用 Claude 直接实现，技能辅助审查。** RAG实现、FastAPI骨架、Worker流程等核心编码不适合任何现有技能，由 Claude 直接编写。

**环境检测结果**:
- OS: Windows 10 (MINGW64), hostname FMJ-LMFS-100
- Python: 3.12.6 (D:\python\python.exe)
- Node.js: v20.15.0, npm 10.8.3, pnpm 9.5.0
- uv: 0.9.18
- Conda: 25.11.1 (C:\Users\86150\miniconda3)
- Git: 2.45.2

**基础设施连通性**:
| Component | Status | Notes |
|-----------|--------|-------|
| PostgreSQL | ✅ OK | localhost:5433, PG 16.3, pw=root |
| MinIO | ✅ OK | hydroenvmech.cn:5122, admin/adminpw123 |
| RabbitMQ | ✅ OK | localhost:5672, user/root |
| MinerU Router | ✅ OK | 192.168.199.73:9501, v3.1.11, 2 GPU, 6 max concurrent |

**⚠️ 配置修正**: RabbitMQ 密码实际为 `root`（非计划中的 `pw123!@#`），需更新 project-plan.md Section 8.1

**Conda 环境创建**: `sci-mkg` (Python 3.12)
- 18 个核心依赖包全部安装成功
- raganything 1.3.0 + lightrag-hku 1.4.16 + torch 2.12.0 (CPU)
- fastapi 0.136.1 + sqlalchemy 2.0.49 + asyncpg 0.31.0

**YOYO 参考代码**: f:/YOYO/backend/app/
- models.py, config.py, database.py, main.py, worker.py
- services/: hash, image, metadata, mineru, minio, queue, ws_manager
- routes/: files, images, jobs, settings, ws

**待完成**:
- [ ] 初始化 git 仓库
- [ ] 创建项目目录结构
- [ ] 创建 config.yaml + .env
- [ ] 创建 sci_mkg 数据库
- [ ] 创建 MinIO buckets

## 5-Question Reboot Check
| Question | Answer |
|----------|--------|
| Where am I? | Phase 0 预准备 — 环境检测完成，conda 环境已创建 |
| Where am I going? | 完成 Phase 0 剩余项（git/目录/配置/数据库/桶），然后进入 Phase 1a |
| What's the goal? | 实现 Sci-MKG 平台：批次PDF处理 + 多模态知识图谱 |
| What have I learned? | PG/RMQ 在本机运行；RMQ 密码是 root 非 pw123!@#；psycopg2 有 Windows 编码 bug 用 asyncpg 代替 |
| What have I done? | 扫描技能、检测环境、测试基础设施、创建 conda 环境并安装 18 个依赖 |
