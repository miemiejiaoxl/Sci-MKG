"""
MinerU Router 慢启动测试

模拟 worker.py 的慢启动逻辑：
1. wait_until_ready — 轮询直到所有 GPU healthy
2. 慢启动：4 → 8 → 22 个并发提交
3. 输出每阶段的成功/失败/耗时

用法:
  python test_slow_start.py                          # 使用目录下第一个 PDF
  python test_slow_start.py file.pdf                 # 指定文件
  python test_slow_start.py --url http://host:9502   # 指定服务地址
"""

import os
import sys
import time
import argparse
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

BASE_URL = os.environ.get("MINERU_ROUTER_URL", "http://localhost:9502")


def get_health():
    try:
        resp = requests.get(f"{BASE_URL}/health", timeout=10)
        resp.raise_for_status()
        return resp.json()
    except Exception as e:
        return None


def print_gpu_status(health):
    if not health:
        print("  [无法获取状态]")
        return
    servers = health.get("servers", [])
    healthy_count = sum(1 for s in servers if s.get("healthy"))
    total = len(servers)
    print(f"  GPU 状态: {healthy_count}/{total} healthy | max_concurrent: {health.get('max_concurrent_requests', '?')}")
    for s in servers:
        icon = "✓" if s.get("healthy") else "✗"
        err = f" | error: {s['last_error']}" if s.get("last_error") else ""
        print(f"    [{icon}] GPU-{s['gpu']} | processing: {s['processing_tasks']} | "
              f"completed: {s['completed_tasks']} | failed: {s['failed_tasks']}{err}")


def wait_until_ready(timeout=120):
    print(f"\n{'='*60}")
    print(f"  Phase 0: 等待所有 GPU 就绪 (最多 {timeout}s)")
    print(f"{'='*60}")
    elapsed = 0
    interval = 5
    while elapsed < timeout:
        health = get_health()
        if health:
            servers = health.get("servers", [])
            total = len(servers)
            healthy = sum(1 for s in servers if s.get("healthy"))
            print(f"  [{elapsed:3d}s] {healthy}/{total} GPUs healthy")
            if healthy == total and total > 0:
                print(f"  ✓ 全部就绪!")
                print_gpu_status(health)
                return True
        else:
            print(f"  [{elapsed:3d}s] MinerU 不可达")
        time.sleep(interval)
        elapsed += interval
    print(f"  ✗ 超时! 部分 GPU 未就绪")
    print_gpu_status(get_health())
    return False


def submit_and_poll(file_path, task_name=""):
    """提交一个文件，轮询等完成，返回 (status, duration, error)"""
    t0 = time.time()
    try:
        with open(file_path, "rb") as f:
            resp = requests.post(
                f"{BASE_URL}/tasks",
                files=[("files", (os.path.basename(file_path), f, "application/octet-stream"))],
                data={"return_md": "true"},
                timeout=(30, 300),
            )
        if resp.status_code in (502, 503):
            return "rejected", time.time() - t0, f"HTTP {resp.status_code}"
        if resp.status_code not in (200, 202):
            return "submit_failed", time.time() - t0, f"HTTP {resp.status_code}"

        task_id = resp.json()["task_id"]

        deadline = t0 + 600
        while time.time() < deadline:
            time.sleep(3)
            r = requests.get(f"{BASE_URL}/tasks/{task_id}", timeout=15)
            if r.status_code in (502, 503):
                continue
            r.raise_for_status()
            st = r.json()
            if st["status"] == "completed":
                return "completed", time.time() - t0, None
            elif st["status"] == "failed":
                return "failed", time.time() - t0, st.get("error", "unknown")

        return "timeout", time.time() - t0, "polling timeout 600s"
    except Exception as e:
        return "error", time.time() - t0, str(e)


def run_phase(phase_name, file_path, concurrency, prev_completed=0):
    print(f"\n{'='*60}")
    print(f"  {phase_name}: 并发 {concurrency}")
    print(f"{'='*60}")

    health_before = get_health()
    if health_before:
        print_gpu_status(health_before)

    results = []
    t_start = time.time()

    with ThreadPoolExecutor(max_workers=concurrency) as executor:
        futures = {
            executor.submit(submit_and_poll, file_path, f"task-{i}"): i
            for i in range(concurrency)
        }
        for fut in as_completed(futures):
            idx = futures[fut]
            status, duration, error = fut.result()
            icon = "✓" if status == "completed" else "✗"
            err_str = f" ({error[:80]})" if error else ""
            print(f"    [{icon}] task-{idx:2d}: {status} in {duration:.1f}s{err_str}")
            results.append((status, duration, error))

    t_total = time.time() - t_start
    completed = sum(1 for s, _, _ in results if s == "completed")
    failed = sum(1 for s, _, _ in results if s != "completed")

    print(f"\n  结果: {completed} 成功 / {failed} 失败 | 总耗时: {t_total:.1f}s")

    health_after = get_health()
    if health_after:
        print_gpu_status(health_after)

    return results


def main():
    parser = argparse.ArgumentParser(description="MinerU 慢启动测试")
    parser.add_argument("file", nargs="?", help="测试用 PDF 文件路径")
    parser.add_argument("--url", type=str, default=None)
    parser.add_argument("--skip-wait", action="store_true", help="跳过 GPU 就绪等待")
    args = parser.parse_args()

    if args.url:
        global BASE_URL
        BASE_URL = args.url

    if not args.file:
        script_dir = os.path.dirname(os.path.abspath(__file__))
        pdf_files = [f for f in os.listdir(script_dir) if f.endswith(".pdf")]
        if pdf_files:
            args.file = os.path.join(script_dir, pdf_files[0])
            print(f"未指定文件，使用: {pdf_files[0]}")
        else:
            print("错误: 未找到 PDF 文件，请指定文件路径")
            sys.exit(1)

    if not os.path.exists(args.file):
        print(f"错误: 文件不存在: {args.file}")
        sys.exit(1)

    print(f"MinerU 慢启动测试")
    print(f"服务地址: {BASE_URL}")
    print(f"测试文件: {args.file}")
    print(f"策略: wait_ready → 4 并发 → 等30s → 8 并发 → 等30s → 22 并发")

    # Phase 0: Wait until ready
    if not args.skip_wait:
        ready = wait_until_ready(timeout=120)
        if not ready:
            print("\n⚠ GPU 未全部就绪，继续测试...")

    # Phase 1: 4 concurrent
    r1 = run_phase("Phase 1", args.file, 4)

    # Wait 30s
    print(f"\n  等待 30s 让 GPU 稳定...")
    time.sleep(30)

    # Phase 2: 8 concurrent
    r2 = run_phase("Phase 2", args.file, 8)

    # Wait 30s
    print(f"\n  等待 30s...")
    time.sleep(30)

    # Phase 3: 22 concurrent
    r3 = run_phase("Phase 3", args.file, 22)

    # Summary
    print(f"\n{'='*60}")
    print(f"  慢启动测试汇总")
    print(f"{'='*60}")
    for name, results in [("Phase 1 (4并发)", r1), ("Phase 2 (8并发)", r2), ("Phase 3 (22并发)", r3)]:
        ok = sum(1 for s, _, _ in results if s == "completed")
        fail = sum(1 for s, _, _ in results if s != "completed")
        times = [d for s, d, _ in results if s == "completed"]
        avg = f"{sum(times)/len(times):.1f}s" if times else "N/A"
        print(f"  {name}: {ok}成功 {fail}失败 | 平均耗时: {avg}")

    total_ok = sum(1 for r in [r1, r2, r3] for s, _, _ in r if s == "completed")
    total_fail = sum(1 for r in [r1, r2, r3] for s, _, _ in r if s != "completed")
    print(f"\n  总计: {total_ok} 成功 / {total_fail} 失败")

    if total_fail == 0:
        print("  ✓ 慢启动策略验证通过!")
    else:
        print("  ⚠ 存在失败，检查 GPU 状态")


if __name__ == "__main__":
    main()
