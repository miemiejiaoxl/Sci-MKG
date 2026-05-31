"""
MinerU Router 异步接口并发压力测试

测试 POST /tasks 在多并发下的排队、处理和吞吐表现。
默认依次跑 8、16、32 并发，输出每轮详细指标和对比汇总。
"""

import os
import sys
import time
import argparse
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass

# Fix Windows console encoding for Chinese output
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

BASE_URL = os.environ.get("MINERU_ROUTER_URL", "http://localhost:9502")


@dataclass
class TaskResult:
    task_id: str
    submit_time: float
    first_processing_time: float | None
    complete_time: float | None
    status: str
    error: str | None = None

    @property
    def queue_wait(self) -> float | None:
        if self.first_processing_time:
            return self.first_processing_time - self.submit_time
        return None

    @property
    def processing_duration(self) -> float | None:
        if self.first_processing_time and self.complete_time:
            return self.complete_time - self.first_processing_time
        return None

    @property
    def total_time(self) -> float | None:
        if self.complete_time:
            return self.complete_time - self.submit_time
        return None


def submit_task(file_path: str) -> tuple[str, float]:
    with open(file_path, "rb") as f:
        files = {"files": (os.path.basename(file_path), f)}
        data = {"return_md": "true"}
        t0 = time.time()
        resp = requests.post(f"{BASE_URL}/tasks", files=files, data=data)
        resp.raise_for_status()
    result = resp.json()
    return result["task_id"], t0


def poll_task(task_id: str, poll_interval: float = 2.0, timeout: float = 600) -> TaskResult:
    submit_time = time.time()
    first_processing = None
    deadline = submit_time + timeout

    while time.time() < deadline:
        resp = requests.get(f"{BASE_URL}/tasks/{task_id}")
        resp.raise_for_status()
        info = resp.json()
        status = info.get("status", "unknown")

        if status == "processing" and first_processing is None:
            first_processing = time.time()

        if status == "completed":
            return TaskResult(
                task_id=task_id,
                submit_time=submit_time,
                first_processing_time=first_processing or time.time(),
                complete_time=time.time(),
                status="completed",
            )
        elif status == "failed":
            return TaskResult(
                task_id=task_id,
                submit_time=submit_time,
                first_processing_time=first_processing,
                complete_time=time.time(),
                status="failed",
                error=info.get("error", "unknown error"),
            )

        time.sleep(poll_interval)

    return TaskResult(
        task_id=task_id,
        submit_time=submit_time,
        first_processing_time=first_processing,
        complete_time=None,
        status="timeout",
        error=f"exceeded {timeout}s",
    )


def run_single_task(file_path: str, submit_time_override: float = None) -> TaskResult:
    task_id, t0 = submit_task(file_path)
    result = poll_task(task_id)
    result.submit_time = submit_time_override or t0
    return result


def get_health():
    try:
        resp = requests.get(f"{BASE_URL}/health", timeout=5)
        resp.raise_for_status()
        return resp.json()
    except Exception as e:
        print(f"  [WARN] /health 请求失败: {e}")
        return None


def run_concurrency_round(file_path: str, concurrency: int) -> list[TaskResult]:
    print(f"\n{'='*60}")
    print(f"  并发数: {concurrency} | 文件: {os.path.basename(file_path)}")
    print(f"{'='*60}")

    health_before = get_health()
    if health_before:
        queue = health_before.get("queued_tasks", "?")
        processing = health_before.get("processing_tasks", "?")
        print(f"  测试前状态 — 队列: {queue}, 处理中: {processing}")

    results: list[TaskResult] = []
    t_start = time.time()

    # 并发提交所有任务
    task_ids = []
    print(f"  提交 {concurrency} 个任务...")
    with ThreadPoolExecutor(max_workers=concurrency) as executor:
        futures = [executor.submit(submit_task, file_path) for _ in range(concurrency)]
        for fut in as_completed(futures):
            try:
                task_id, t0 = fut.result()
                task_ids.append((task_id, t0))
            except Exception as e:
                print(f"  [ERROR] 提交失败: {e}")

    print(f"  已提交 {len(task_ids)} 个任务，开始轮询...")

    # 并发轮询所有任务
    with ThreadPoolExecutor(max_workers=concurrency) as executor:
        poll_futures = {}
        for task_id, t0 in task_ids:
            fut = executor.submit(poll_task, task_id)
            poll_futures[fut] = t0

        for fut in as_completed(poll_futures):
            t0 = poll_futures[fut]
            try:
                result = fut.result()
                result.submit_time = t0
                results.append(result)
                status_icon = "[OK]" if result.status == "completed" else "[FAIL]"
                total = f"{result.total_time:.1f}s" if result.total_time else "N/A"
                print(f"  {status_icon} {result.task_id[:8]}... {result.status} ({total})")
            except Exception as e:
                print(f"  [ERROR] 轮询异常: {e}")

    t_total = time.time() - t_start

    # 统计
    completed = [r for r in results if r.status == "completed"]
    failed = [r for r in results if r.status == "failed"]
    timed_out = [r for r in results if r.status == "timeout"]

    print(f"\n  --- 本轮结果 (并发={concurrency}) ---")
    print(f"  完成: {len(completed)} | 失败: {len(failed)} | 超时: {len(timed_out)}")
    print(f"  总耗时: {t_total:.1f}s")

    if completed:
        queue_waits = [r.queue_wait for r in completed if r.queue_wait is not None]
        proc_times = [r.processing_duration for r in completed if r.processing_duration is not None]
        total_times = [r.total_time for r in completed if r.total_time is not None]

        if queue_waits:
            print(f"  排队等待 — 平均: {sum(queue_waits)/len(queue_waits):.1f}s, "
                  f"最短: {min(queue_waits):.1f}s, 最长: {max(queue_waits):.1f}s")
        if proc_times:
            print(f"  处理耗时 — 平均: {sum(proc_times)/len(proc_times):.1f}s, "
                  f"最短: {min(proc_times):.1f}s, 最长: {max(proc_times):.1f}s")
        if total_times:
            print(f"  端到端  — 平均: {sum(total_times)/len(total_times):.1f}s, "
                  f"最短: {min(total_times):.1f}s, 最长: {max(total_times):.1f}s")
            throughput = len(completed) / t_total
            print(f"  吞吐量: {throughput:.2f} 任务/秒")

    health_after = get_health()
    if health_after:
        print(f"  测试后状态 — 队列: {health_after.get('queued_tasks', '?')}, "
              f"处理中: {health_after.get('processing_tasks', '?')}, "
              f"已完成: {health_after.get('completed_tasks', '?')}")

    return results


def print_comparison(all_results: dict[int, list[TaskResult]]):
    print(f"\n{'='*60}")
    print(f"  并发测试对比汇总")
    print(f"{'='*60}")
    print(f"  {'并发数':>6} | {'成功':>4} | {'失败':>4} | {'平均耗时':>8} | {'最长耗时':>8} | {'吞吐量':>10}")
    print(f"  {'-'*6} | {'-'*4} | {'-'*4} | {'-'*8} | {'-'*8} | {'-'*10}")

    for conc, results in sorted(all_results.items()):
        completed = [r for r in results if r.status == "completed"]
        failed = [r for r in results if r.status != "completed"]
        total_times = [r.total_time for r in completed if r.total_time]

        avg_t = f"{sum(total_times)/len(total_times):.1f}s" if total_times else "N/A"
        max_t = f"{max(total_times):.1f}s" if total_times else "N/A"

        if total_times:
            wall_time = max(r.complete_time for r in completed) - min(r.submit_time for r in completed)
            throughput = f"{len(completed)/wall_time:.2f} t/s" if wall_time > 0 else "N/A"
        else:
            throughput = "N/A"

        print(f"  {conc:>6} | {len(completed):>4} | {len(failed):>4} | {avg_t:>8} | {max_t:>8} | {throughput:>10}")


def main():
    parser = argparse.ArgumentParser(description="MinerU Router 并发压力测试")
    parser.add_argument("file", nargs="?", help="测试用 PDF 文件路径")
    parser.add_argument("--concurrency", "-c", type=str, default="8,16,32",
                        help="并发数列表，逗号分隔 (默认: 8,16,32)")
    parser.add_argument("--url", type=str, default=None,
                        help="服务地址 (默认: MINERU_ROUTER_URL 环境变量或 http://localhost:9502)")
    args = parser.parse_args()

    if args.url:
        global BASE_URL
        BASE_URL = args.url

    # 查找默认测试文件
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

    concurrency_levels = [int(x.strip()) for x in args.concurrency.split(",")]

    print(f"MinerU Router 并发压力测试")
    print(f"服务地址: {BASE_URL}")
    print(f"测试文件: {args.file}")
    print(f"并发梯度: {concurrency_levels}")

    # 先检查服务健康状态
    health = get_health()
    if health:
        print(f"\n服务状态: {health.get('status', '?')}")
        backends = health.get("backends", health.get("gpu_nodes", []))
        if backends:
            print(f"GPU 节点数: {len(backends)}")
    else:
        print("\n[WARN] 无法获取服务状态，继续测试...")

    all_results = {}
    for conc in concurrency_levels:
        results = run_concurrency_round(args.file, conc)
        all_results[conc] = results
        # 轮次间等待，让队列清空
        if conc != concurrency_levels[-1]:
            print("\n  等待 10s 让队列清空...")
            time.sleep(10)

    print_comparison(all_results)


if __name__ == "__main__":
    main()
