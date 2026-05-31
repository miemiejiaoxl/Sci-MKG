# -*- coding: utf-8 -*-
"""Qwen3-VL-8B-Instruct 并发极限压力测试"""
import asyncio, aiohttp, time, sys, os

sys.stdout.reconfigure(encoding='utf-8')

API_KEY = os.getenv('VISION_API_KEY', '')
BASE_URL = os.getenv('VISION_BASE_URL', 'http://localhost/v1') + '/chat/completions'
HEADERS = {'Authorization': f'Bearer {API_KEY}', 'Content-Type': 'application/json'}

IMAGE_URL = 'https://dashscope.oss-cn-beijing.aliyuncs.com/images/dog_and_girl.jpeg'

PROMPTS = [
    '描述图片中的人物外貌和穿着',
    '描述图片中的动物品种和动作',
    '描述图片的背景环境和天气',
    '这张图片传达了什么情感？',
    '图片中有哪些颜色？',
    '描述图片中人和动物的互动',
    '这张照片大概是什么时间拍的？',
    '图片中的沙滩有什么特征？',
    '分析这张图片的构图特点',
    '图片中的光线是怎样的？',
    '描述图片中人物的表情',
    '这张图片适合用什么标题？',
    '图片中有哪些物品？',
    '描述海浪的状态',
    '图片的色调是什么风格？',
    '这张图片可能在哪里拍摄的？',
]


async def call_vlm(session, prompt, idx):
    body = {
        'model': 'Qwen3-VL-8B-Instruct',
        'messages': [{'role': 'user', 'content': [
            {'type': 'text', 'text': prompt},
            {'type': 'image_url', 'image_url': {'url': IMAGE_URL}},
        ]}],
        'max_tokens': 150,
        'temperature': 0.1,
    }
    start = time.time()
    try:
        async with session.post(BASE_URL, headers=HEADERS, json=body,
                                timeout=aiohttp.ClientTimeout(total=300)) as resp:
            latency = time.time() - start
            if resp.status == 200:
                data = await resp.json()
                tokens = data.get('usage', {}).get('completion_tokens', 0)
                return ('OK', latency, tokens)
            else:
                return ('FAIL', latency, 0)
    except Exception as e:
        return ('ERROR', time.time() - start, 0)


async def test_concurrent(concurrency):
    tasks_prompts = [PROMPTS[i % len(PROMPTS)] for i in range(concurrency)]
    start = time.time()
    connector = aiohttp.TCPConnector(limit=concurrency + 10)
    async with aiohttp.ClientSession(connector=connector) as session:
        tasks = [call_vlm(session, p, i) for i, p in enumerate(tasks_prompts)]
        results = await asyncio.gather(*tasks)
    total_time = time.time() - start

    success = sum(1 for r in results if r[0] == 'OK')
    failed = concurrency - success
    latencies = [r[1] for r in results if r[0] == 'OK']
    total_tokens = sum(r[2] for r in results if r[0] == 'OK')

    avg_lat = sum(latencies) / len(latencies) if latencies else 0
    max_lat = max(latencies) if latencies else 0
    min_lat = min(latencies) if latencies else 0
    throughput = success / total_time if total_time > 0 else 0
    tps = total_tokens / total_time if total_time > 0 else 0

    print(f'  并发={concurrency:>3} | 成功={success}/{concurrency} | '
          f'总耗时={total_time:>6.1f}s | '
          f'延迟 min={min_lat:.1f}s avg={avg_lat:.1f}s max={max_lat:.1f}s | '
          f'吞吐={throughput:.2f}req/s | {tps:.0f}tok/s')
    return success, failed, total_time, avg_lat, max_lat, tps


async def main():
    print('=' * 95)
    print('Qwen3-VL-8B-Instruct 并发极限压力测试')
    print(f'服务器: {os.getenv("VISION_BASE_URL", "localhost")}')
    print('测试内容: 图片理解 (URL图片 + 文本prompt, max_tokens=150)')
    print('=' * 95)

    all_results = []
    for c in [1, 2, 4, 8, 16, 32, 48, 64]:
        r = await test_concurrent(c)
        all_results.append((c, *r))
        if r[1] > c * 0.5:
            print('  *** 失败率过高，停止测试 ***')
            break
        await asyncio.sleep(2)

    print()
    print('=' * 95)
    header = f'{"并发":>4} | {"成功率":>6} | {"总耗时":>6} | {"平均延迟":>6} | {"最大延迟":>6} | {"吞吐量":>8} | {"Token速度":>8}'
    print(header)
    print('-' * 95)
    for c, success, failed, total, avg, maxl, tps in all_results:
        rate = f'{success}/{c}'
        thr = success / total if total > 0 else 0
        print(f'{c:>6} | {rate:>8} | {total:>6.1f}s | {avg:>7.1f}s | {maxl:>7.1f}s | {thr:>6.2f}r/s | {tps:>7.0f}t/s')
    print('=' * 95)


if __name__ == '__main__':
    asyncio.run(main())
