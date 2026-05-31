# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What This Is

Client-side test harness for a remote MinerU Router service — a FastAPI document parsing API that converts PDFs, DOCX, PPTX, XLSX, and images into Markdown. The server URL is configured via `MINERU_ROUTER_URL` environment variable.

## Running Tests

Requires Python with `requests` installed.

```powershell
# 单文件功能测试
python test_api.py file.pdf                 # full parse (md + images + content_list)
python test_api.py file.pdf --async         # async mode (POST /tasks + polling)
python test_api.py file.pdf --sync          # sync mode (POST /file_parse, blocks ~30-60s)

# 并发压力测试 (默认跑 8/16/32 三轮)
python test_concurrent.py file.pdf
python test_concurrent.py file.pdf -c 8,16,32
python test_concurrent.py file.pdf -c 8     # 只测单个并发数
```

Default URL: configured via `MINERU_ROUTER_URL` environment variable or `--url` flag

## Architecture

- `test_api.py` — 单文件功能测试。四个函数: `health_check()`, `parse_async()`, `parse_sync()`, `parse_sync_full()`
- `test_concurrent.py` — 并发压力测试。用 ThreadPoolExecutor 并行提交 N 个异步任务，收集排队/处理/端到端耗时指标
- `README.md` — API reference for the remote MinerU Router service endpoints and parameters
