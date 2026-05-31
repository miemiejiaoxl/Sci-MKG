# MinerU Router API 使用教程

**服务地址**: `${MINERU_ROUTER_URL}` (默认见 .env)  
**API文档**: `${MINERU_ROUTER_URL}/docs`  
**版本**: 3.1.11  
**后端引擎**: hybrid-auto-engine  
**GPU 数量**: 8

---

## 服务概览

MinerU Router 是一个基于 FastAPI 的文档解析路由服务，支持将 PDF 等文档转换为 Markdown 格式。服务内部通过负载均衡将任务分发到多个 GPU 后端。

---

## API 端点

### 1. 健康检查 — `GET /health`

检查服务状态和负载情况。

```bash
curl http://<MINERU_HOST>:9501/health
```

返回示例：
```json
{
  "status": "healthy",
  "version": "3.1.11",
  "queued_tasks": 0,
  "processing_tasks": 0,
  "completed_tasks": 0,
  "failed_tasks": 0,
  "max_concurrent_requests": 6,
  "processing_window_size": 64,
  "servers": [...]
}
```

---

### 2. 异步任务提交 — `POST /tasks`

提交文件解析任务（异步），立即返回 task_id，后续轮询获取结果。

**请求格式**: `multipart/form-data`  
**字段名**: `files`（支持多文件批量上传）  
**支持格式**: PDF、图片、DOCX、PPTX、XLSX（不支持纯文本 .txt）

基础用法（仅 Markdown）：
```bash
curl -X POST http://<MINERU_HOST>:9501/tasks \
  -F "files=@document.pdf"
```

完整用法（Markdown + 图片 + content_list）：
```bash
curl -X POST http://<MINERU_HOST>:9501/tasks \
  -F "files=@document.pdf" \
  -F "return_md=true" \
  -F "return_images=true" \
  -F "return_content_list=true"
```

批量上传：
```bash
curl -X POST http://<MINERU_HOST>:9501/tasks \
  -F "files=@doc1.pdf" \
  -F "files=@doc2.pdf" \
  -F "return_images=true" \
  -F "return_content_list=true"
```

返回示例（HTTP 202）：
```json
{
  "task_id": "6b623826-44f4-4d76-a5ec-c0dec013c102",
  "status": "pending",
  "backend": "hybrid-auto-engine",
  "file_names": ["document"],
  "created_at": "2026-05-14T06:16:09.951558+00:00",
  "status_url": "http://<MINERU_HOST>:9501/tasks/6b623826-...",
  "result_url": "http://<MINERU_HOST>:9501/tasks/6b623826-.../result",
  "queued_ahead": 0,
  "message": "Task submitted successfully"
}
```

---

### 3. 查询任务状态 — `GET /tasks/{task_id}`

```bash
curl http://<MINERU_HOST>:9501/tasks/{task_id}
```

返回示例：
```json
{
  "task_id": "6b623826-...",
  "status": "completed",
  "created_at": "2026-05-14T06:16:09.951558+00:00",
  "started_at": "2026-05-14T06:16:09.952867+00:00",
  "completed_at": "2026-05-14T06:18:07.139889+00:00",
  "error": null,
  "queued_ahead": 0
}
```

**status 取值**: `pending` → `processing` → `completed` / `failed`

---

### 4. 获取任务结果 — `GET /tasks/{task_id}/result`

```bash
curl http://<MINERU_HOST>:9501/tasks/{task_id}/result
```

返回示例：
```json
{
  "backend": "hybrid-auto-engine",
  "version": "3.1.11",
  "results": {
    "document": {
      "md_content": "# 文档标题\n\n文档内容..."
    }
  }
}
```

结果按文件名（不含扩展名）作为 key，`md_content` 为解析后的 Markdown 文本。

---

### 5. 同步解析 — `POST /file_parse`

同步接口，等待解析完成后直接返回结果。适合小文件或需要即时结果的场景。

**注意**: 该接口会阻塞直到解析完成，单个 PDF 耗时约 30-60 秒。

#### 基础用法（仅返回 Markdown）

```bash
curl -X POST http://<MINERU_HOST>:9501/file_parse \
  -F "files=@document.pdf"
```

#### 完整用法（返回 Markdown + 图片 + content_list）

```bash
curl -X POST http://<MINERU_HOST>:9501/file_parse \
  -F "files=@document.pdf" \
  -F "return_images=true" \
  -F "return_content_list=true"
```

#### 可选参数（`/tasks` 和 `/file_parse` 通用）

| 参数 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| `files` | file | 必填 | 上传的文件（支持多文件，PDF/图片/DOCX/PPTX/XLSX） |
| `return_md` | string | `"true"` | 返回 Markdown 文本 |
| `return_images` | string | `"false"` | 设为 `"true"` 返回图片（JSON 模式为 base64，ZIP 模式为实际文件） |
| `return_content_list` | string | `"false"` | 设为 `"true"` 返回结构化内容列表（含 v1 和 v2 两个版本） |
| `response_format_zip` | string | `"false"` | 设为 `"true"` 以 ZIP 压缩包格式返回所有产出 |
| `return_original_file` | string | `"false"` | 设为 `"true"` 在结果中包含原始上传文件 |

#### 完整返回结构

```json
{
  "task_id": "...",
  "status": "completed",
  "backend": "hybrid-auto-engine",
  "version": "3.1.11",
  "results": {
    "document": {
      "md_content": "# 标题\n\n正文...\n\n![](images/abc123.jpg)\n...",
      "content_list": "[{\"type\":\"text\",\"text\":\"标题\",\"text_level\":1,\"bbox\":[100,135,722,180],\"page_idx\":0}, ...]",
      "images": {
        "abc123.jpg": "<base64 编码的图片数据>",
        "def456.jpg": "<base64 编码的图片数据>"
      }
    }
  }
}
```

#### content_list 字段说明

返回两个版本的结构化内容：

**v1 (`content_list` / ZIP 中的 `_content_list.json`)** — 扁平数组，每个元素一个内容块：

```json
{
  "type": "text",
  "text": "段落内容",
  "text_level": 1,
  "bbox": [x1, y1, x2, y2],
  "page_idx": 0
}
```

**v2 (ZIP 中的 `_content_list_v2.json`)** — 按页分组，类型更细分：

```json
[
  {
    "type": "title",
    "content": {
      "title_content": [{"type": "text", "content": "章节标题"}],
      "level": 1
    },
    "bbox": [100, 135, 722, 180]
  },
  {
    "type": "paragraph",
    "content": {
      "paragraph_content": [{"type": "text", "content": "正文内容..."}]
    },
    "bbox": [97, 337, 895, 597]
  }
]
```

v2 支持的 type: `title`, `paragraph`, `page_header`, `page_footer`, `page_footnote`, `image`, `table`

#### response_format_zip 模式

设置 `response_format_zip=true` 后，结果以 ZIP 压缩包返回（Content-Type: application/zip），内部目录结构：

```
{filename}/
  hybrid_auto/
    {filename}.md              # Markdown 文本
    {filename}_content_list.json    # 结构化内容 v1
    {filename}_content_list_v2.json # 结构化内容 v2
    {filename}_origin.pdf      # 原始文件（需 return_original_file=true）
    images/                    # 提取的图片文件
      abc123.jpg
      def456.jpg
      ...
```

#### images 字段说明

`images` 是一个字典，key 为图片文件名（与 md_content 中 `![](images/xxx.jpg)` 对应），value 为 base64 编码的图片二进制数据。解码保存示例：

```python
import base64
for filename, b64data in result["images"].items():
    with open(f"images/{filename}", "wb") as f:
        f.write(base64.b64decode(b64data))
```

---

## 典型工作流

### 异步模式（推荐用于大文件/批量处理）

```
1. POST /tasks (files + return_images=true + return_content_list=true)
   → 获取 task_id
2. GET /tasks/{id}    → 轮询状态直到 completed
3. GET /tasks/{id}/result → 获取完整结果 (md + images + content_list)
```

### 同步模式（适合小文件即时解析）

```
1. POST /file_parse (files + return_images=true + return_content_list=true)
   → 阻塞等待，直接返回完整结果
```

**两个接口支持相同的参数**，区别仅在于同步/异步：
- `/tasks` — 立即返回 task_id，需轮询获取结果
- `/file_parse` — 阻塞等待解析完成后直接返回结果

---

## 负载情况（当前快照）

| 指标 | 值 |
|------|-----|
| 服务状态 | healthy |
| 最大并发请求 | 24 (8 GPU × 3 并发/GPU) |
| 处理窗口大小 | 64 |

### GPU 后端节点

8 个 GPU 节点 (local-gpu-0 ~ local-gpu-7)，每个 GPU 支持 3 个并发请求，总并发能力为 24。

---

## 注意事项

1. 支持 PDF、图片、DOCX、PPTX、XLSX 格式，不支持纯文本文件（.txt）
2. 异步任务提交后需轮询状态，建议间隔 3-5 秒
3. 同步接口 `/file_parse` 会阻塞较长时间，大文件建议使用异步模式
4. 单个 PDF 解析耗时约 30-60 秒（取决于页数和复杂度）
5. 批量上传时，所有文件共享同一个 task_id
6. `return_images` 和 `return_content_list` 两个接口都支持，不加则只返回 md_content
7. 任务默认保留 24 小时后自动清理

---

## 并发压力测试

使用 `test_concurrent.py` 测试异步接口在多并发下的排队、处理和吞吐表现。

### 运行方式

```bash
# 默认跑 8、16、32 三轮并发测试
python test_concurrent.py document.pdf

# 指定并发梯度
python test_concurrent.py document.pdf --concurrency 8,16,32

# 只测单个并发数
python test_concurrent.py document.pdf -c 8

# 指定服务地址
python test_concurrent.py document.pdf --url http://your-gpu-server:9502
```

### 输出指标

每轮测试输出：
- **排队等待**: 从提交到开始处理的时间（平均/最短/最长）
- **处理耗时**: 从开始处理到完成的时间
- **端到端**: 从提交到拿到结果的总时间
- **吞吐量**: 每秒完成的任务数

最后输出所有轮次的对比汇总表。

### 8 GPU 并发预期

| 并发数 | 预期行为 |
|--------|----------|
| 8 | 刚好打满所有 GPU，排队等待应接近 0 |
| 16 | 2 倍过载，约一半任务需排队等待第一批完成 |
| 32 | 4 倍过载，大部分任务排队，观察队列调度效率 |
