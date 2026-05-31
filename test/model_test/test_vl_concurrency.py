"""
测试 VL 模型（Qwen3-VL-8B-Instruct）单实例并发极限。

发送不同并发数的请求，测量吞吐量和延迟，找到最佳并发数。
使用一张真实的科学论文图片（base64编码）。

用法：
    python test_vl_concurrency.py
    python test_vl_concurrency.py --max-concurrent 64 --requests 50
"""

import asyncio
import base64
import os
import sys
import time
import argparse
from pathlib import Path
from dataclasses import dataclass

import httpx
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[2] / "backend" / ".env")

VISION_BASE_URL = os.getenv("VISION_BASE_URL", "http://localhost/v1")
VISION_API_KEY = os.getenv("VISION_API_KEY", "")
VISION_MODEL = "Qwen3-VL-8B-Instruct"

PROMPT = (
    "Describe this image in detail. What scientific content does it show? "
    "Include any text, labels, axes, data points, or structural elements visible."
)

# 生成一个简单的测试图片（纯色带文字的 PNG）
def _make_test_image() -> str:
    """生成一个 100x100 的最小 PNG 作为测试用图片"""
    # 最小有效 PNG (1x1 red pixel) 用于压力测试
    # 实际测试应替换为真实论文图片
    import struct, zlib
    width, height = 100, 80

    def create_png(w, h):
        def chunk(chunk_type, data):
            c = chunk_type + data
            return struct.pack('>I', len(data)) + c + struct.pack('>I', zlib.crc32(c) & 0xffffffff)

        raw_data = b''
        for y in range(h):
            raw_data += b'\x00'  # filter byte
            for x in range(w):
                # 简单的渐变图案模拟图表
                r = int(255 * x / w)
                g = int(255 * y / h)
                b = 128
                raw_data += struct.pack('BBB', r, g, b)

        return (
            b'\x89PNG\r\n\x1a\n' +
            chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)) +
            chunk(b'IDAT', zlib.compress(raw_data)) +
            chunk(b'IEND', b'')
        )

    png_bytes = create_png(width, height)
    return base64.b64encode(png_bytes).decode()


# 尝试找一张真实图片
def _get_test_image() -> str:
    search_dirs = [
        Path("f:/Sci-MKG/backend/data/batches/1/raw"),
        Path("f:/Sci-MKG/backend/data/graphs/3"),
    ]
    for d in search_dirs:
        if d.exists():
            for img in d.rglob("*.jpg"):
                data = img.read_bytes()
                if len(data) > 1000:
                    print(f"Using real image: {img} ({len(data)//1024}KB)")
                    return base64.b64encode(data).decode()
            for img in d.rglob("*.png"):
                data = img.read_bytes()
                if len(data) > 1000:
                    print(f"Using real image: {img} ({len(data)//1024}KB)")
                    return base64.b64encode(data).decode()

    print("No real image found, using synthetic test image (100x80 gradient)")
    return _make_test_image()


@dataclass
class RequestResult:
    success: bool
    latency: float
    tokens: int
    error: str = ""


async def send_vl_request(client: httpx.AsyncClient, image_b64: str, semaphore: asyncio.Semaphore) -> RequestResult:
    async with semaphore:
        start = time.perf_counter()
        try:
            resp = await client.post(
                f"{VISION_BASE_URL}/chat/completions",
                json={
                    "model": VISION_MODEL,
                    "messages": [
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": PROMPT},
                                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{image_b64}"}},
                            ],
                        }
                    ],
                    "max_tokens": 512,
                    "temperature": 0,
                },
                headers={"Authorization": f"Bearer {VISION_API_KEY}"},
                timeout=120.0,
            )
            latency = time.perf_counter() - start

            if resp.status_code == 200:
                data = resp.json()
                tokens = data.get("usage", {}).get("completion_tokens", 0)
                return RequestResult(success=True, latency=latency, tokens=tokens)
            else:
                return RequestResult(success=False, latency=latency, tokens=0,
                                     error=f"HTTP {resp.status_code}: {resp.text[:100]}")
        except Exception as e:
            latency = time.perf_counter() - start
            return RequestResult(success=False, latency=latency, tokens=0, error=str(e)[:100])


async def run_benchmark(concurrency: int, total_requests: int, image_b64: str):
    semaphore = asyncio.Semaphore(concurrency)

    async with httpx.AsyncClient() as client:
        # Warmup
        warmup_sem = asyncio.Semaphore(1)
        r = await send_vl_request(client, image_b64, warmup_sem)
        if not r.success:
            print(f"  Warmup failed: {r.error}")
            return None

        # Benchmark
        start = time.perf_counter()
        tasks = [send_vl_request(client, image_b64, semaphore) for _ in range(total_requests)]
        results = await asyncio.gather(*tasks)
        total_time = time.perf_counter() - start

    successes = [r for r in results if r.success]
    failures = [r for r in results if not r.success]

    if not successes:
        print(f"  concurrency={concurrency}: ALL FAILED")
        if failures:
            print(f"    Error: {failures[0].error}")
        return None

    latencies = [r.latency for r in successes]
    total_tokens = sum(r.tokens for r in successes)

    stats = {
        "concurrency": concurrency,
        "total_requests": total_requests,
        "successes": len(successes),
        "failures": len(failures),
        "total_time": total_time,
        "throughput_rps": len(successes) / total_time,
        "throughput_tps": total_tokens / total_time,
        "latency_avg": sum(latencies) / len(latencies),
        "latency_p50": sorted(latencies)[len(latencies) // 2],
        "latency_p95": sorted(latencies)[int(len(latencies) * 0.95)],
        "latency_max": max(latencies),
    }
    return stats


async def main():
    parser = argparse.ArgumentParser(description="VL model concurrency benchmark")
    parser.add_argument("--max-concurrent", type=int, default=48, help="Max concurrency to test")
    parser.add_argument("--requests", type=int, default=30, help="Requests per concurrency level")
    parser.add_argument("--levels", type=str, default=None,
                        help="Comma-separated concurrency levels (e.g. '4,8,16,32')")
    args = parser.parse_args()

    print(f"VL Concurrency Benchmark")
    print(f"  Model: {VISION_MODEL}")
    print(f"  Endpoint: {VISION_BASE_URL}")
    print(f"  Requests per level: {args.requests}")
    print()

    image_b64 = _get_test_image()
    print()

    if args.levels:
        levels = [int(x) for x in args.levels.split(",")]
    else:
        levels = [1, 2, 4, 8, 12, 16, 24, 32, 48]
        levels = [l for l in levels if l <= args.max_concurrent]

    print(f"{'Conc':>5} | {'OK':>4} | {'Fail':>4} | {'Time':>6} | {'RPS':>6} | {'TPS':>6} | {'Avg':>6} | {'P50':>6} | {'P95':>6} | {'Max':>6}")
    print("-" * 85)

    all_stats = []
    for conc in levels:
        stats = await run_benchmark(conc, args.requests, image_b64)
        if stats:
            print(f"{stats['concurrency']:>5} | {stats['successes']:>4} | {stats['failures']:>4} | "
                  f"{stats['total_time']:>5.1f}s | {stats['throughput_rps']:>5.2f} | {stats['throughput_tps']:>5.0f} | "
                  f"{stats['latency_avg']:>5.2f}s | {stats['latency_p50']:>5.2f}s | "
                  f"{stats['latency_p95']:>5.2f}s | {stats['latency_max']:>5.2f}s")
            all_stats.append(stats)

            # 如果失败率超过 20% 或延迟超过 60s，停止测试
            if stats['failures'] > args.requests * 0.2:
                print(f"\n  Stopping: failure rate > 20% at concurrency {conc}")
                break
            if stats['latency_p95'] > 60:
                print(f"\n  Stopping: P95 latency > 60s at concurrency {conc}")
                break
        else:
            print(f"{conc:>5} | FAILED")
            break

    if all_stats:
        best = max(all_stats, key=lambda s: s['throughput_rps'])
        print(f"\n{'='*85}")
        print(f"Best throughput: concurrency={best['concurrency']}, "
              f"{best['throughput_rps']:.2f} req/s, "
              f"avg latency {best['latency_avg']:.2f}s")
        print(f"\nRecommended VL_MAX_CONCURRENT = {best['concurrency']}")


if __name__ == "__main__":
    asyncio.run(main())
