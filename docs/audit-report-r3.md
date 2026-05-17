# Sci-MKG 规划文档第三轮审查报告

> 审查对象: `docs/project-plan.md` (2061 行)
> 审查日期: 2026-05-18
> 审查范围: 全文交叉一致性、逻辑正确性、遗漏检查（第二轮审查修复后的增量审查）

---

## 一、总体评价

经过 Round 8（8 项修复）和 Round 9（14 项修复）两轮系统修复后，文档质量显著提升。大多数跨 Section 一致性已对齐。本轮发现 7 项问题，严重度整体下降。

**统计:**
- HIGH（影响正确性/数据完整性）: 1 项
- MEDIUM（不一致/缺失，影响实现）: 3 项
- LOW（表述/冗余/可选改进）: 3 项

---

## 二、HIGH — 影响正确性

### H1. img_path 路径解析基目录错误

**位置:** Section 7.5 `image_service.py` content_list 后处理 (line ~1530)

**问题:** 代码使用 `images_dir`（= `raw/{filename}/images/`）作为路径解析基目录：

```python
images_dir = raw_dir / "images"
resolved_base = images_dir.resolve()
...
abs_path = (images_dir / item[field]).resolve()
```

但 MinerU content_list 中的 `img_path` 值**包含 `images/` 前缀**（如 `"images/abc123.jpg"`），是相对于文档输出根目录的路径。

**证据（三处交叉确认）：**

1. **MinerU Router README**: Markdown 中引用格式为 `![](images/abc123.jpg)`，`images` dict 的 key 是文件名，img_path 含 `images/` 前缀
2. **RAG-Anything `parser.py` `_read_output_files()`**: 使用 `images_base_dir / img_path` 解析，其中 `images_base_dir` 是方法子目录（如 `hybrid_auto/`），而非 `images/` 目录
3. **YOYO `image_service.py`**: 注释明确写道 "MinerU uses paths like: `images/hash.jpg`"

**结果:** 当前代码产生双重嵌套路径：

```
images_dir / "images/abc123.jpg"
= raw/{filename}/images/images/abc123.jpg  ← 文件不存在！

正确应为:
raw_dir / "images/abc123.jpg"
= raw/{filename}/images/abc123.jpg  ← 正确
```

**影响:** RAG-Anything 收到错误的绝对路径，将无法读取任何图片，导致图谱构建中图片处理完全失效。

**建议修复:**

```python
# 修改前:
images_dir = raw_dir / "images"
resolved_base = images_dir.resolve()
...
abs_path = (images_dir / item[field]).resolve()

# 修改后:
images_resolved = (raw_dir / "images").resolve()   # 安全检查基目录不变
...
abs_path = (raw_dir / item[field]).resolve()        # 解析基目录改为 raw_dir
if not abs_path.is_relative_to(images_resolved):    # 仍然限制在 images/ 子目录内
    item[field] = ""
    continue
item[field] = str(abs_path)
```

---

## 三、MEDIUM — 不一致/缺失

### M1. `chunk_top_k` 出现在 API 规范但未进入实现代码

**位置:** Section 5.5 请求体字段 (line 697) vs Section 7.4 `query_service.py`

**问题:** S5.5 列出了 `chunk_top_k` 作为三个问答端点的请求参数（默认值 20），但：

- `_build_query_param()` 函数签名中没有 `chunk_top_k` 参数
- `query()`、`query_stream()`、`query_data()` 三个函数签名中都没有 `chunk_top_k`
- 路由实现 `query_endpoint`/`query_stream_endpoint`/`query_data_endpoint` 也未从 `body` 提取 `chunk_top_k`

虽然 `_build_query_param` 的 `**overrides` 理论上可以透传，但路由代码从未传入此字段。

**建议（择一）:**
- A: 在 service 函数和路由中添加 `chunk_top_k` 参数，通过 `**overrides` 传给 QueryParam
- B: 从 S5.5 请求体规范中移除 `chunk_top_k`（如果 LightRAG 的 QueryParam 不支持此字段）

---

### M2. `build_graph()` 创建的本地 RAG 实例未调用 `finalize_storages()`

**位置:** Section 7.2 `build_service.py` (line 1155-1228)

**问题:** `build_graph()` 创建了一个独立的 `RAGAnything` 实例用于图谱构建，但函数结束时未清理：

```python
rag = RAGAnything(config=config, ...)
# ... 构建逻辑 ...
await rag_manager.invalidate(project_id)  # 只清理了缓存中的实例
update_project_status(project_id, "ready")
# ← 缺少: await rag.lightrag.finalize_storages()
```

`rag_manager.invalidate()` 清理的是**缓存中的**实例，而 `build_graph()` 创建的是**独立的局部**实例。该实例可能持有文件句柄或数据库连接，Python GC 不保证及时释放 async 资源。

**建议:** 在函数末尾（return 之前和 except 块中）添加 `finally` 清理：

```python
try:
    # ... 构建逻辑 ...
finally:
    if rag.lightrag:
        await rag.lightrag.finalize_storages()
```

---

### M3. MinIO 早期上传在 chunk 失败时产生孤儿对象

**位置:** Section 7.7 `worker.py` 步骤 2 (line 1684-1687) vs 步骤 4 失败处理 (line 1730-1737)

**问题:** Worker 在步骤 2（去重阶段）就将新文件上传到 MinIO：

```python
# 步骤 2: 新文件上传到 MinIO
obj_name = f"{uuid.uuid4()}{fp.suffix}"
minio_service.upload_file(batch.file_bucket, obj_name, fp)
to_process.append((fp, file_hash, obj_name))
```

但如果步骤 4 中 MinerU chunk 处理失败，chunk 级错误处理只创建 `batch_files(status='failed', file_id=None)`，不记录 `obj_name`：

```python
# 步骤 4: chunk 失败
for fp, fh, on in chunk:
    await create_batch_file(batch_id, None, status="failed", ...)
    #                       ↑ file_id=None, original obj_name 'on' 未保存到任何地方
```

**结果:** MinIO 中存在已上传但无元数据追踪的对象。批次删除时的孤儿清理（S5.8）只能清理 `literature_metadata` 中记录的对象，无法找到这些"幽灵"对象。

**建议（择一）:**
- A: **推迟 MinIO 上传到步骤 5**（MinerU 成功后再上传，失败则跳过）— 推荐，因为 MinerU 读取本地文件，不需要 MinIO
- B: 在 `batch_files` 表中添加 `original_object_name` 列，chunk 失败时也记录对象名，删除时可清理
- C: 批次删除时扫描整个桶前缀（如果有文件前缀约定），但当前 UUID 命名无前缀，不可行

---

## 四、LOW — 表述/可选改进

### L1. 步骤 ⑤ 描述包含 'duplicate' 但 duplicate 在步骤 ② 处理

**位置:** Section 2.2 步骤 ⑤ (line 118)

```
创建 batch_files 关联记录 (status='processed' 或 'duplicate')
```

但 duplicate 记录在步骤 ② 中创建（line 67），步骤 ⑤ 只处理通过去重的新文件，创建的是 `status='processed'` 或 `status='failed'`。

**建议:** 改为 `创建 batch_files 关联记录 (status='processed')`，或更准确地说 `(status='processed' 或 'failed')`。

---

### L2. `max_graph_nodes` 配置值未被服务代码引用

**位置:** Section 8.1 config.yaml (line 1889) vs Section 7.3 `graph_service.py` (line 1289)

S8.1 定义了 `lightrag.max_graph_nodes: 1000`，但 S7.3 `get_graph_data()` 将 `max_nodes=1000` 硬编码为默认参数值：

```python
async def get_graph_data(project_id, node_label: str, max_depth: int = 3, max_nodes: int = 1000):
```

修改 config.yaml 中的值不会影响服务行为。

**建议（择一）:**
- A: 服务代码读取 `config.lightrag.max_graph_nodes` 作为默认值
- B: 从 config.yaml 中移除 `max_graph_nodes`（由 API 请求参数控制即可）

---

### L3. `build_graph()` WebSocket 进度推送不明确

**位置:** Section 7.2 `build_service.py` vs Section 5.6 WebSocket 路径

S5.6 定义了 `WS /ws/projects/{project_id}/build` 用于构建进度推送。S7.2 调用了 `update_build_progress()` 但未显式调用 `ws_manager`，而 S7.7（worker）中明确使用了 `ws_manager.send_to_batch()`。

`update_build_progress()` 是否内部包含 WebSocket 推送，或是否需要额外的 `ws_manager` 调用，在代码中不明确。

**建议:** 在 S7.2 中明确 WebSocket 推送调用，或注明 `update_build_progress()` 内部包含 WS 推送。

---

## 五、Round 9 修复确认

以下 14 项在上一轮审查中已修复，本轮确认无回归：

| # | 问题 | 状态 |
|---|------|------|
| H1 | Worker batch_files 双重记录 | ✅ 已修复 — create_batch_file 移到后处理完成后 |
| H2 | 批次删除破坏图谱图片引用 | ✅ 已修复 — 前置检查 project_sources，409 拒绝 |
| H3 | 孤儿回收未检查 project_sources | ✅ 已修复 — 双重条件检查 |
| M1 | 数据流图去重时序不一致 | ✅ 已修复 — 步骤 ①② 重写 |
| M2 | batches jsonb 与 batch_files 冗余 | ✅ 已修复 — 删除 jsonb 字段 |
| M3 | query_service 调用模式不统一 | ✅ 已修复 — `_build_query_param()` 统一 |
| M4 | project_sources.batch_id FK 缺级联 | ✅ 已修复 — ON DELETE SET NULL |
| M5 | Worker 缺 db_session | ✅ 已修复 — 参数已传递 |
| L1 | processing_stage 位图无映射 | ✅ 已修复 — 字段已移除 |
| L2 | data_hash 无实现 | ✅ 已修复 — 字段已移除 |
| L3 | 架构图/注释缺 CRUD | ✅ 已修复 |
| L4 | 批次删除缺原始 PDF | ✅ 已修复 — 包含在 H2 重写中 |
| L5 | files/preview 数据来源 | ✅ 已修复 — 从 MinIO text_md_object_name |
| L6 | 决策表引用已删除字段 | ✅ 已修复 — 引用 batch_files |

---

## 六、按优先级排序的修复建议

| 优先级 | 问题 | 建议操作 |
|--------|------|----------|
| 🔴 H1 | img_path 解析基目录错误 | 改用 `raw_dir` 作为路径解析基目录，保持 `images/` 作为安全检查范围 |
| 🟡 M1 | chunk_top_k 规范与实现不一致 | 补充到 service/route 或从 API 规范中移除 |
| 🟡 M2 | build_graph 本地实例未 finalize | 添加 `finally` 块调用 `finalize_storages()` |
| 🟡 M3 | MinIO 早期上传产生孤儿 | 推迟到步骤 5 成功后再上传 |
| 🟢 L1 | 步骤 ⑤ duplicate 描述 | 改为 'processed' |
| 🟢 L2 | max_graph_nodes 未引用 | 读取配置或移除 |
| 🟢 L3 | 构建 WS 推送不明确 | 明确 ws_manager 调用 |

---

*报告生成于 2026-05-18，基于 project-plan.md 全文 2061 行逐 Section 审查 + RAG-Anything/MinerU/YOYO 源码交叉验证。*
