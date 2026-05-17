# Sci-MKG 规划文档审查报告

> 审查对象: `docs/project-plan.md` (2037 行)
> 审查日期: 2026-05-18
> 审查范围: 全文交叉一致性、逻辑正确性、遗漏检查

---

## 一、总体评价

文档结构清晰，覆盖了从技术架构到具体实现代码的完整设计。经过 8 轮迭代修复后，大多数 Section 之间的一致性已对齐。以下是本轮审查发现的剩余问题。

**统计:**
- HIGH（影响正确性/数据完整性）: 3 项
- MEDIUM（不一致/缺失，影响实现）: 5 项
- LOW（表述/冗余/可选改进）: 6 项

---

## 二、HIGH — 影响正确性

### H1. Worker 后处理异常导致 batch_files 双重记录

**位置:** Section 7.7 `worker.py` 第 5 步（逐文件后处理）

**问题:** 代码先创建 `batch_files(status='processed')` (line ~1748)，再调用 `process_file_output()`。如果后处理抛异常，except 块又创建 `batch_files(file_id=None, status='failed')` (line ~1762)。结果：

- 同一文件产生两条 batch_files 记录（一条 processed + 一条 failed）
- `processed` 记录残留但 metadata 路径未更新
- 计数器只增 `failed_files`，不减 `processed_files`，总数不对

**建议修复:**

```python
# 方案 A: 将 create_batch_file 移到后处理完成之后
try:
    file_id = await create_metadata_record(...)
    result = await image_service.process_file_output(...)
    await update_metadata_paths(file_id, **result)
    await create_batch_file(batch_id, file_id, status="processed", filename=fp.name)
    await increment_counter(batch_id, "processed_files")
except Exception as e:
    await create_batch_file(batch_id, None, status="failed", ...)
    await increment_counter(batch_id, "failed_files")
```

---

### H2. 删除批次会破坏图谱项目的图片引用

**位置:** Section 5.8 `DELETE /api/batches/{id}` vs Section 7.5 `image_service.py`

**问题:** 

- 批次删除时清除 `data/batches/{batch_id}/` 整个目录（包括 `raw/`）
- 但 `literature_metadata.images_dir_local_path` 指向 `raw/{filename}/images/`
- `content_list_local_path` 中的 `img_path` 也指向 `raw/` 下的绝对路径
- 如果该文件已被添加到图谱项目的 `project_sources`，删除批次后 RAG-Anything 再次构建时将无法读取图片

**影响:** 已在图谱项目中使用的文件，其图片路径变成死链。

**建议修复（择一）:**

- A: 删除批次前检查是否有 `project_sources` 引用其文件，如有则拒绝删除或提示用户
- B: 改用 MinIO URL 作为 content_list 中的 img_path（不依赖本地文件），但需确认 RAG-Anything 支持 HTTP URL
- C: 批次删除时只删除 `original/` + `markdown/`，保留 `raw/` 和 `content_list/`，直到 literature_metadata 被孤儿回收

---

### H3. 删除孤儿 literature_metadata 时未检查 project_sources

**位置:** Section 5.8 `DELETE /api/batches/{id}` 第 5 步

**问题:** 孤儿检查仅看 `batch_files` 是否还有引用。但 `project_sources.file_id` 也 FK 到 `literature_metadata.id`。如果只看 batch_files 无引用就删除 literature_metadata，project_sources 中的 FK 会变成悬挂引用。

**建议修复:**

```
孤儿检查条件：
  无 batch_files 引用 AND 无 project_sources 引用
  → 两个条件都满足才删除 literature_metadata
```

---

## 三、MEDIUM — 不一致/缺失

### M1. 数据流图与代码的去重时序不一致

**位置:** Section 2.2 阶段一步骤 ① vs Section 7.6 `batch_service.py` vs Section 7.7 `worker.py`

**问题:**

- S2.2 步骤 ① 描述：创建批次 → SHA-256 去重 → 上传到 MinIO → 发 RabbitMQ 消息（去重在 API 层）
- S7.6 `batch_service.py`：仅创建记录 + 保存本地 + 发 MQ（**无去重**）
- S7.7 `worker.py`：步骤 2 才做去重 + MinIO 上传

实际上去重和 MinIO 上传都发生在 Worker 中，不在 API 层。数据流图给人的印象是去重在接收请求时完成。

**建议:** 更新 S2.2 步骤 ① 的描述，明确去重发生在 Worker 内，或把去重逻辑提到 `batch_service.py` 中（前者更简单）。

---

### M2. `batches` 表的 `failed_file_list` / `skipped_file_list` 与 `batch_files` 冗余

**位置:** Section 4.1 batches 表 vs Section 4.3 batch_files 表

**问题:**

- `batches.failed_file_list` jsonb `[{filename, error}]` — 与 `batch_files WHERE status='failed'` 的 `(filename, error_message)` 完全重复
- `batches.skipped_file_list` jsonb `[{filename, reason, existing_file_id, ...}]` — 与 `batch_files WHERE status='duplicate'` 部分重复

Worker 代码中只更新 `batch_files` 和计数器（`failed_files`/`skipped_files`），但未维护 jsonb 列表。

**建议（择一）:**

- A: 删除 `failed_file_list` / `skipped_file_list` 两个 jsonb 字段，改为查询 `batch_files` 获取（规范化）
- B: 保留 jsonb 作为冗余快照（但 Worker 代码需补充写入逻辑）

---

### M3. query_service 三个函数调用模式不一致

**位置:** Section 7.4 `query_service.py`

**问题:**

| 函数 | 调用方式 | 备注 |
|------|----------|------|
| `query()` | `rag.aquery(query=..., mode=..., **kwargs)` | RAGAnything 级别，kwargs 散传 |
| `query_stream()` | `rag.aquery(query=..., mode=..., **kwargs)` | 传 `stream=True` 作为 kwarg |
| `query_data()` | `lightrag.aquery(query=..., param=QueryParam(...))` | LightRAG 级别，用 QueryParam |

`query()` 和 `query_stream()` 将 `top_k`、`conversation_history`、`stream` 等直接作为 kwargs 传给 RAGAnything.aquery()，但未确认 RAGAnything 是否转发这些参数。`query_data()` 则正确使用 `QueryParam` 对象但绕过了 RAGAnything 直接调用 LightRAG。

**建议:** 统一为 QueryParam 模式，或确认 RAGAnything.aquery 签名确实支持这些 kwargs。

---

### M4. `project_sources.batch_id` FK 缺少级联策略

**位置:** Section 4.6 project_sources 表

**问题:** `batch_id int FK → batches.id nullable` 未指定 ON DELETE 行为。如果批次被删除：

- 没有 `ON DELETE SET NULL` → FK 约束违反，删除失败
- 没有 `ON DELETE CASCADE` → project_sources 残留（batch_id 指向已删除的 batches 记录）

**建议:** 添加 `ON DELETE SET NULL`（batch 已删除，但数据源记录保留，file_id 仍有效）。

---

### M5. Worker 调用 `process_file_output` 缺少 `db_session` 参数

**位置:** Section 7.7 worker.py vs Section 7.5 image_service.py

**问题:** `process_file_output` 函数签名要求 `db_session` 参数，但 Worker 调用时未传递：

```python
# S7.5 签名:
async def process_file_output(file_id, raw_dir, batch_dir, file_bucket, minio_service, db_session) -> dict:

# S7.7 调用:
result = await image_service.process_file_output(
    file_id=file_id, raw_dir=file_raw_dir, batch_dir=batch_dir,
    file_bucket=batch.file_bucket, minio_service=minio_service,
)  # ← 缺少 db_session
```

**建议:** Worker 调用补充 `db_session` 参数，或 `process_file_output` 内部自行获取 session。

---

## 四、LOW — 表述/冗余/可选改进

### L1. `processing_stage` 位图无 Sci-MKG 字段映射

**位置:** Section 4.2 literature_metadata

描述为 "YOYO 风格位图：19字符，每位 '9'(有值)/'0'(空)"，但 Sci-MKG 的字段与 YOYO 不同。如果保留此设计，需定义 Sci-MKG 自己的 19 位含义；如果不需要，建议移除。

### L2. `data_hash` 字段无对应实现

**位置:** Section 4.2 literature_metadata

描述为 "记录完整性校验 SHA-256"，但无任何 service 代码计算或校验它。如果不用，建议移除以简化表结构。

### L3. 架构图描述未反映 CRUD 能力

**位置:** Section 2 架构图 + Section 2.1 + Section 3

- 架构图中 "LightRAG读取" → 应为 "LightRAG 读取+CRUD"
- S3 目录结构注释 `graph_service.py # LightRAG 图谱读取` → 应为 "图谱读取 + 实体/关系 CRUD"

### L4. 批次删除未明确提及删除原始 PDF 的 MinIO 对象

**位置:** Section 5.8 `DELETE /api/batches/{id}`

步骤 3 说 "删除用户桶中该批次的 Markdown 和 content_list 对象"，但未提及 `original_file_object_name`。孤儿回收时应同时删除原始 PDF 对象。

### L5. 无 `text_md_local_path` 字段

**位置:** Section 4.2 literature_metadata

有 `content_list_local_path` 和 `images_dir_local_path`，但没有处理后 Markdown 的本地路径。`GET /api/files/{id}/preview` 要么从 MinIO 读取（用 `text_md_object_name`），要么需要从 batch_id + filename 重构路径。如果用 MinIO 方案则无需此字段，但建议在 S5.2 中明确 preview 的数据来源。

### L6. `batches.skipped_file_list` 中的 `existing_bucket` 信息不在 batch_files 中

**位置:** Section 4.1 vs 4.3

如果采用 M2 方案 A（删除 jsonb 字段），`batch_files` 表中 `status='duplicate'` 的记录没有 `existing_bucket` 信息。需要通过 `file_id JOIN literature_metadata.file_bucket` 获取，但语义略有不同（literature_metadata.file_bucket 是"首次上传时的桶"，不一定是用户想看的"该文件在哪个桶"）。

---

## 五、已修复问题确认（Round 8）

以下 8 项在上一轮审查中已修复，本轮确认无回归：

| # | 问题 | 状态 |
|---|------|------|
| 1 | S5.4.4 代码围栏缺失 | ✅ 已修复 |
| 2 | build_service 旧模型配置 | ✅ 已修复 — 三模型 resolve_model_config 模式 |
| 3 | batch_files.file_id NOT NULL | ✅ 已修复 — nullable + filename 列 + partial unique |
| 4 | max_nodes 500 vs 1000 | ✅ 已修复 — 统一 1000 |
| 5 | S2.1 LightRAG 缺 CRUD | ✅ 已修复 |
| 6 | S4.4 images 目录引用 | ✅ 已修复 |
| 7 | S4.2 路径字段描述 | ✅ 已修复 |
| 8 | S7.1 extract_zip 语义 | ✅ 已修复 |

---

## 六、按优先级排序的修复建议

| 优先级 | 问题 | 建议操作 |
|--------|------|----------|
| 🔴 H1 | Worker batch_files 双重记录 | 移动 `create_batch_file(processed)` 到后处理完成之后 |
| 🔴 H2 | 批次删除破坏图谱图片引用 | 删除前检查 project_sources 引用，或保留 raw/ 目录 |
| 🔴 H3 | 孤儿回收未检查 project_sources | 孤儿条件加上 `AND NOT EXISTS (SELECT 1 FROM project_sources ...)` |
| 🟡 M1 | 数据流图去重时序 | 更新 S2.2 步骤 ① 描述，去重发生在 Worker 中 |
| 🟡 M2 | jsonb 与 batch_files 冗余 | 删除 jsonb 字段或补充 Worker 写入逻辑 |
| 🟡 M3 | query_service 调用模式不一致 | 统一为 QueryParam 或确认 RAGAnything API |
| 🟡 M4 | project_sources.batch_id FK | 添加 `ON DELETE SET NULL` |
| 🟡 M5 | Worker 缺 db_session | 补充参数传递 |
| 🟢 L1-L6 | 表述/冗余问题 | 按需处理 |

---

*报告生成于 2026-05-18，基于 project-plan.md 全文 2037 行逐 Section 审查。*
