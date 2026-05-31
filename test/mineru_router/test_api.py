"""
MinerU Router API 测试脚本
服务地址: 通过环境变量 MINERU_ROUTER_URL 配置
"""

import requests
import time
import sys
import os
from pathlib import Path

os.environ.setdefault("PYTHONIOENCODING", "utf-8")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE_URL = os.environ.get("MINERU_ROUTER_URL", "http://localhost:9501")


def health_check():
    """检查服务健康状态和负载"""
    resp = requests.get(f"{BASE_URL}/health")
    resp.raise_for_status()
    data = resp.json()

    print("=" * 60)
    print(f"服务状态: {data['status']}")
    print(f"版本: {data['version']}")
    print(f"最大并发: {data['max_concurrent_requests']}")
    print(f"排队任务: {data['queued_tasks']}")
    print(f"处理中: {data['processing_tasks']}")
    print(f"已完成: {data['completed_tasks']}")
    print(f"失败: {data['failed_tasks']}")
    print("-" * 60)
    print("GPU 后端节点:")
    for s in data["servers"]:
        print(f"  [{s['server_id']}] GPU {s['gpu']} | "
              f"状态: {s['healthy']} | "
              f"并发: {s['processing_tasks']}/{s['max_concurrent_requests']} | "
              f"排队: {s['queued_tasks']}")
    print("=" * 60)
    return data


def parse_async(file_paths: list[str], poll_interval: float = 3.0,
                 return_images: bool = False, return_content_list: bool = False):
    """异步模式解析文件"""
    files = [("files", (Path(p).name, open(p, "rb"), "application/pdf")) for p in file_paths]

    data = {"return_md": "true"}
    if return_images:
        data["return_images"] = "true"
    if return_content_list:
        data["return_content_list"] = "true"

    print(f"\n提交任务: {[Path(p).name for p in file_paths]}")
    print(f"  return_images={return_images}, return_content_list={return_content_list}")
    resp = requests.post(f"{BASE_URL}/tasks", files=files, data=data)
    resp.raise_for_status()
    task = resp.json()
    task_id = task["task_id"]
    print(f"任务ID: {task_id}")
    print(f"状态: {task['status']}")

    # 轮询等待完成
    while True:
        time.sleep(poll_interval)
        resp = requests.get(f"{BASE_URL}/tasks/{task_id}")
        resp.raise_for_status()
        status = resp.json()
        print(f"  状态: {status['status']} (排队前方: {status.get('queued_ahead', '?')})")

        if status["status"] == "completed":
            break
        elif status["status"] == "failed":
            print(f"  错误: {status.get('error')}")
            return None

    # 获取结果
    resp = requests.get(f"{BASE_URL}/tasks/{task_id}/result")
    resp.raise_for_status()
    result = resp.json()

    print(f"\n解析完成!")
    for name, content in result["results"].items():
        md = content.get("md_content", "")
        print(f"  [{name}] Markdown 长度: {len(md)} 字符")
        if md:
            preview = md[:200] + "..." if len(md) > 200 else md
            print(f"  预览: {preview}")

        if "content_list" in content:
            import json
            cl = json.loads(content["content_list"])
            print(f"  [{name}] content_list: {len(cl)} 个元素")

        if "images" in content:
            print(f"  [{name}] images: {len(content['images'])} 张图片")

    return result


def parse_sync(file_path: str, return_images: bool = False, return_content_list: bool = False):
    """同步模式解析文件（阻塞等待）"""
    print(f"\n同步解析: {Path(file_path).name} (可能需要 30-60 秒)...")
    print(f"  return_images={return_images}, return_content_list={return_content_list}")
    files = [("files", (Path(file_path).name, open(file_path, "rb"), "application/pdf"))]

    data = {}
    if return_images:
        data["return_images"] = "true"
    if return_content_list:
        data["return_content_list"] = "true"

    resp = requests.post(f"{BASE_URL}/file_parse", files=files, data=data, timeout=300)
    resp.raise_for_status()
    result = resp.json()

    print("解析完成!")
    for name, content in result["results"].items():
        md = content.get("md_content", "")
        print(f"  [{name}] Markdown 长度: {len(md)} 字符")
        if md:
            preview = md[:200] + "..." if len(md) > 200 else md
            print(f"  预览: {preview}")

        if "content_list" in content:
            import json
            cl = json.loads(content["content_list"])
            print(f"  [{name}] content_list: {len(cl)} 个元素")
            if cl:
                print(f"    首元素: {cl[0]}")

        if "images" in content:
            imgs = content["images"]
            print(f"  [{name}] images: {len(imgs)} 张图片")
            for img_name in list(imgs.keys())[:3]:
                print(f"    {img_name}: {len(imgs[img_name])} chars (base64)")

    return result


def parse_sync_full(file_path: str, output_dir: str = None):
    """同步解析并保存完整产出（Markdown + 图片 + content_list）"""
    import json
    import base64

    result = parse_sync(file_path, return_images=True, return_content_list=True)
    if not result:
        return

    if output_dir is None:
        output_dir = Path(file_path).stem + "_output"
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)
    (output_path / "images").mkdir(exist_ok=True)

    for name, content in result["results"].items():
        # 保存 Markdown
        md_file = output_path / f"{name}.md"
        md_file.write_text(content.get("md_content", ""), encoding="utf-8")
        print(f"\n已保存: {md_file}")

        # 保存 content_list
        if "content_list" in content:
            cl_file = output_path / f"{name}_content_list.json"
            cl_data = json.loads(content["content_list"])
            cl_file.write_text(json.dumps(cl_data, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"已保存: {cl_file} ({len(cl_data)} 个元素)")

        # 保存图片
        if "images" in content:
            for img_name, b64data in content["images"].items():
                img_file = output_path / "images" / img_name
                img_file.write_bytes(base64.b64decode(b64data))
            print(f"已保存: {len(content['images'])} 张图片到 {output_path / 'images'}/")

    return result


if __name__ == "__main__":
    # 1. 健康检查
    health_check()

    # 2. 如果提供了文件参数，进行解析测试
    if len(sys.argv) > 1:
        pdf_files = sys.argv[1:]
        mode = "full"  # 默认完整模式

        # 检查是否有 --mode 参数
        if "--async" in pdf_files:
            mode = "async"
            pdf_files.remove("--async")
        elif "--sync" in pdf_files:
            mode = "sync"
            pdf_files.remove("--sync")
        elif "--full" in pdf_files:
            mode = "full"
            pdf_files.remove("--full")

        print(f"\n测试文件: {pdf_files}")
        print(f"模式: {mode}")

        if mode == "async":
            parse_async(pdf_files, return_images=True, return_content_list=True)
        elif mode == "sync":
            for f in pdf_files:
                parse_sync(f)
        elif mode == "full":
            for f in pdf_files:
                parse_sync_full(f)
    else:
        print("\n用法:")
        print(f"  python {sys.argv[0]}                          # 仅健康检查")
        print(f"  python {sys.argv[0]} file.pdf                 # 完整解析(md+图片+content_list)")
        print(f"  python {sys.argv[0]} file.pdf --async         # 异步模式(仅md)")
        print(f"  python {sys.argv[0]} file.pdf --sync          # 同步模式(仅md)")
        print(f"  python {sys.argv[0]} file.pdf --full          # 完整模式(md+图片+content_list)")
        print(f"  python {sys.argv[0]} f1.pdf f2.pdf --async    # 异步批量解析")
