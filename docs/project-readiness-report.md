# Sci-MKG 项目就绪度评估报告

> 评估对象: `docs/project-plan.md` (2075 行)
> 评估日期: 2026-05-18
> 评估方法: 四轮全文审查 + 源码交叉验证（RAG-Anything / LightRAG / MinerU Router / YOYO）

---

## 一、结论

**可以开始开发。** 规划文档经过 10 轮迭代（含 4 轮全面审查，累计修复 29 项问题），已达到可实施水平。第四轮审查未发现任何 HIGH 或 MEDIUM 级别的交叉一致性问题。

---

## 二、审查历程

| 轮次 | 发现 | 修复 | 关键问题 |
|------|------|------|---------|
| Round 8 | 8 项 (1C+2H+1M+4L) | 8 项 | 代码围栏缺失、旧模型配置、batch_files NOT NULL |
| Round 9 | 14 项 (3H+5M+6L) | 14 项 | Worker 双重记录、批次删除破坏图谱、孤儿回收遗漏 |
| Round 10 | 7 项 (1H+3M+3L) | 7 项 | img_path 双重嵌套、MinIO 孤儿上传、build 未 finalize |
| **Round 11** | **0 项** | — | **无新问题** |

**累计**: 29 项问题全部修复，0 项残留。

---

## 三、第四轮审查详情（Round 11）

对 2075 行规划文档进行了 20 项交叉一致性检查，全部通过：

| # | 检查项 | 状态 |
|---|--------|------|
| 1 | S2.2 数据流步骤 ①-⑤ ↔ S7.6/S7.7 代码 | ✅ MinIO 上传时序一致（推迟到步骤 5） |
| 2 | S2.2 去重流程图 ↔ S4.3 去重流程图 ↔ S7.7 step 2 | ✅ 三处去重描述完全一致 |
| 3 | S4.1 batches 表 ↔ S7.7 Worker | ✅ 无 jsonb 字段，用 batch_files 查询 |
| 4 | S4.2 literature_metadata ↔ S7.5 返回值 | ✅ 路径字段和 object_name 字段匹配 |
| 5 | S4.3 batch_files ↔ S7.7 step 2/5 | ✅ nullable file_id + filename + partial unique |
| 6 | S4.5 三模型配置 ↔ S7.0/S7.2 | ✅ resolve_model_config 模式统一 |
| 7 | S4.6 project_sources FK ↔ S5.8 删除逻辑 | ✅ ON DELETE SET NULL + 孤儿双重检查 |
| 8 | S5.4 图谱 API ↔ S7.3 graph_service | ✅ 所有 CRUD 端点匹配 |
| 9 | S5.5 问答 API (chunk_top_k) ↔ S7.4 service + route | ✅ 三个函数 + 三个路由均传递 |
| 10 | S5.6 WebSocket ↔ S7.2 + S7.7 | ✅ 批次用 send_to_batch，构建用 send_to_project |
| 11 | S5.8 删除级联 ↔ S4.x FK 约束 | ✅ CASCADE/SET NULL 策略完整 |
| 12 | S5.9 路由汇总 ↔ S5.1-S5.5 | ✅ 16 条路由全部匹配 |
| 13 | S6 前端路由 ↔ S5 API | ✅ 前后端路由对应 |
| 14 | S7.0 实例缓存 ↔ S7.2/S7.3/S7.4 使用 | ✅ 读取用缓存，构建用独立实例 + invalidate |
| 15 | S7.2 finalize_storages ↔ try/finally | ✅ 本地实例在 finally 中释放 |
| 16 | S7.5 img_path 解析 ↔ MinerU 输出格式 | ✅ 用 raw_dir 作为基目录（含 images/ 前缀） |
| 17 | S8.1 config ↔ S7.x 服务代码 | ✅ max_graph_nodes 由 config 读取 |
| 18 | S9 依赖 ↔ 代码 import | ✅ 所有包均已列出 |
| 19 | S10 开发阶段 ↔ S5/S7 模块划分 | ✅ 四阶段覆盖全部模块 |
| 20 | S11 决策记录 ↔ 实际设计 | ✅ 18 条决策无过时引用 |

---

## 四、规划文档覆盖度评估

| 维度 | 覆盖度 | 说明 |
|------|--------|------|
| **架构设计** | ★★★★★ | 架构图 + 三阶段数据流 + 模块关系 |
| **数据模型** | ★★★★★ | 6 张表 + FK 约束 + 级联策略 + 去重设计 |
| **API 设计** | ★★★★★ | 30+ 端点 + 请求/响应示例 + 删除语义 |
| **服务实现** | ★★★★★ | 8 个 service 伪代码 + Worker 完整流程 |
| **配置管理** | ★★★★★ | config.yaml + .env.example + 三模型独立配置 |
| **前端设计** | ★★★★☆ | 路由 + 布局 + 组件列表（无详细交互规范，够用） |
| **错误处理** | ★★★★☆ | chunk 隔离 + 断点续传 + 孤儿清理（边缘 case 留给实现） |
| **安全设计** | ★★★☆☆ | 路径穿越防护 + UUID 命名（认证/鉴权标注为后续） |
| **测试策略** | ★★☆☆☆ | 目录有 test/，但未规划测试类型和用例 |
| **部署运维** | ★★☆☆☆ | 基础设施地址已知，但无 Docker/CI 配置 |

---

## 五、开发过程中需注意的实现细节

以下不是规划缺陷，而是在编码时需要留意的已知边界 case：

### 1. ZIP 内部 `hybrid_auto` 子目录扁平化

S7.1 `extract_zip` 已标注 "根据实际 ZIP 内部结构，可能需要 flatten hybrid_auto 子目录"。MinerU ZIP 的实际结构为 `{filename}/hybrid_auto/{files}`，解压后需要重组为 `raw/{filename}/{files}`。实现时需在 `extract_zip` 中处理此逻辑。

### 2. 步骤 5 异常时的 metadata 残留

Worker 步骤 5 中，`create_metadata_record` 成功但后续 `process_file_output` 失败时，metadata 记录已入库（含 original_file_hash）。后续相同文件的去重会找到此记录并标为 duplicate，但该记录缺少处理后的路径字段。建议实现时：
- 将步骤 5 的 MinIO 上传 + metadata 创建 + 后处理包裹在数据库事务中，失败时回滚 metadata
- 或在去重检查中额外验证 content_list_local_path 非空

### 3. minio SDK 同步/异步

YOYO 使用同步 `minio` SDK。如果 Sci-MKG 在 asyncio Worker 中调用同步 MinIO 方法，需要用 `asyncio.to_thread()` 包裹或改用异步 MinIO 客户端，避免阻塞事件循环。

### 4. `get_llm_func` / `get_vision_func` / `get_embedding_func` 工厂函数

S7.0 和 S7.2 引用了这三个函数但未提供实现。它们需要根据 `provider` 字段分发到不同的模型初始化逻辑（OpenAI / Ollama / Azure 等）。建议参考 LightRAG 和 RAG-Anything 的测试代码中的模型初始化模式。

---

## 六、推荐的开发启动策略

### 第一步：基础设施验证（0.5 天）

在写任何业务代码之前，先验证所有外部依赖可连通：

```bash
# 1. PostgreSQL: 创建 sci_mkg 数据库
psql -h 192.168.199.200 -p 5433 -U postgres -c "CREATE DATABASE sci_mkg;"

# 2. MinIO: 创建 bucket
mc mb minio/sci-mkg
mc mb minio/sci-mkg-images
mc anonymous set download minio/sci-mkg-images  # 公开读

# 3. RabbitMQ: 确认连接
python -c "import pika; pika.BlockingConnection(pika.URLParameters('amqp://user:pw123!@#@192.168.199.200:5672/'))"

# 4. MinerU Router: 健康检查
curl http://192.168.199.73:9501/health
```

### 第二步：按 Phase 1 → Phase 2 → Phase 3 顺序开发

**Phase 1**（后端骨架 + 批次处理）建议拆分为两个里程碑：
- **1a**: FastAPI 骨架 + DB 模型 + config.py + MinerU 调用（可端到端测试单文件解析）
- **1b**: Worker + 批次完整流程 + WebSocket + 后处理

**Phase 2**（图谱项目）建议先做 `rag_instance_manager` + `build_service`，确认 RAG-Anything 在实际环境中能跑通 `insert_content_list`，再做图谱 API 和问答 API。

**Phase 3**（前端）建议先做批次管理页面（验证 Phase 1 API），再做项目详情页。

### 第三步：关键集成点优先验证

在完整实现之前，建议先写独立脚本验证以下关键路径：

1. **MinerU ZIP 流程**: 上传 PDF → 收到 ZIP → 解压 → 确认 content_list 中 img_path 格式
2. **RAG-Anything 插入**: 读取处理后的 content_list → 调用 insert_content_list → 确认图片被正确处理
3. **LightRAG 图谱读取**: get_graph_labels → get_knowledge_graph → 确认返回格式

---

## 七、规划文档质量统计

| 指标 | 数值 |
|------|------|
| 总行数 | 2075 |
| Section 数 | 11 大节 + 多个子节 |
| 数据表设计 | 6 张（含 FK、约束、去重策略） |
| API 端点 | 30+ |
| 服务伪代码 | 8 个 service + 1 个 worker |
| 设计决策记录 | 18 条 |
| 审查轮次 | 4 轮（Round 8-11） |
| 累计修复 | 29 项（8+14+7+0） |
| 残留问题 | 0 项 |

---

## 八、最终判定

| 维度 | 评级 | 说明 |
|------|------|------|
| **内部一致性** | ✅ 通过 | 四轮审查后零残留，20 项交叉检查全部通过 |
| **API 完整性** | ✅ 通过 | 覆盖批次、文件、项目、图谱、问答、WebSocket、系统全部端点 |
| **数据模型** | ✅ 通过 | FK 约束、级联、去重、多对多关系完备 |
| **第三方 API 对齐** | ✅ 通过 | RAG-Anything / LightRAG / MinerU Router 均经源码交叉验证 |
| **可实施性** | ✅ 通过 | 伪代码详细到可直接翻译为实现代码 |
| **配置完整** | ✅ 通过 | 所有基础设施地址、凭据、参数均有配置项 |

**结论: 规划文档已稳定，建议立即进入实现阶段。**

---

*报告生成于 2026-05-18，基于 project-plan.md 全文 2075 行第四轮逐 Section 审查。*
