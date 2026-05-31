# -*- coding: utf-8 -*-
"""
Qwen3-VL-8B-Instruct + Qwen3-Embedding-8B 单卡极限压力测试
"""
import asyncio, aiohttp, time, sys, os

sys.stdout.reconfigure(encoding='utf-8')

API_KEY = os.getenv('LLM_API_KEY', '')
VLM_URL = os.getenv('VISION_BASE_URL', 'http://localhost/v1') + '/chat/completions'
EMB_URL = os.getenv('EMBEDDING_BASE_URL', 'http://localhost/v1') + '/embeddings'
HEADERS = {'Authorization': f'Bearer {API_KEY}', 'Content-Type': 'application/json'}

IMAGE_URL = 'https://dashscope.oss-cn-beijing.aliyuncs.com/images/dog_and_girl.jpeg'

VLM_PROMPTS = [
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

EMB_TEXTS = [
    '知识图谱是一种结构化的语义知识库，用于表示实体及其关系',
    '机器学习是人工智能的一个子领域，通过数据驱动的方式学习模式',
    '深度学习使用多层神经网络来提取数据的层次化特征表示',
    '自然语言处理旨在让计算机理解和生成人类语言',
    '计算机视觉使机器能够从图像和视频中获取信息',
    '强化学习通过与环境交互来学习最优策略',
    '图神经网络可以处理非欧几里得结构的数据',
    '注意力机制允许模型关注输入的不同部分',
    '预训练语言模型通过大规模语料学习通用语言表示',
    '多模态学习融合来自不同模态的信息进行推理',
    '实体关系抽取是从非结构化文本中识别实体及其关系的任务',
    '文本分类是将文本归入预定义类别的自然语言处理任务',
    '语义搜索通过理解查询意图来返回相关结果',
    '向量数据库专门用于存储和检索高维向量数据',
    '检索增强生成结合了检索系统和生成模型的优势',
    '大语言模型通过自回归方式生成连贯的文本序列',
]


# ==================== VLM 测试 ====================

async def call_vlm(session, prompt):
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
        async with session.post(VLM_URL, headers=HEADERS, json=body,
                                timeout=aiohttp.ClientTimeout(total=600)) as resp:
            latency = time.time() - start
            if resp.status == 200:
                data = await resp.json()
                tokens = data.get('usage', {}).get('completion_tokens', 0)
                return ('OK', latency, tokens)
            else:
                return ('FAIL', latency, 0)
    except Exception as e:
        return ('ERROR', time.time() - start, 0)


async def test_vlm_concurrent(concurrency):
    prompts = [VLM_PROMPTS[i % len(VLM_PROMPTS)] for i in range(concurrency)]
    start = time.time()
    connector = aiohttp.TCPConnector(limit=concurrency + 10)
    async with aiohttp.ClientSession(connector=connector) as session:
        tasks = [call_vlm(session, p) for p in prompts]
        results = await asyncio.gather(*tasks)
    total_time = time.time() - start

    success = sum(1 for r in results if r[0] == 'OK')
    failed = concurrency - success
    latencies = [r[1] for r in results if r[0] == 'OK']
    total_tokens = sum(r[2] for r in results if r[0] == 'OK')

    avg_lat = sum(latencies) / len(latencies) if latencies else 0
    max_lat = max(latencies) if latencies else 0
    min_lat = min(latencies) if latencies else 0
    thr = success / total_time if total_time > 0 else 0
    tps = total_tokens / total_time if total_time > 0 else 0

    print(f'  并发={concurrency:>3} | 成功={success}/{concurrency} | '
          f'总耗时={total_time:>6.1f}s | '
          f'延迟 min={min_lat:.1f}s avg={avg_lat:.1f}s max={max_lat:.1f}s | '
          f'{thr:.2f}r/s | {tps:.0f}tok/s')
    return (concurrency, success, failed, total_time, avg_lat, max_lat, thr, tps)


# ==================== Embedding 测试 ====================

async def call_embedding(session, texts, dim=1536):
    body = {
        'model': 'qwen3-embedding-8b-local',
        'input': texts,
        'dimensions': dim,
    }
    start = time.time()
    try:
        async with session.post(EMB_URL, headers=HEADERS, json=body,
                                timeout=aiohttp.ClientTimeout(total=120)) as resp:
            latency = time.time() - start
            if resp.status == 200:
                data = await resp.json()
                count = len(data['data'])
                tokens = data.get('usage', {}).get('total_tokens', 0)
                return ('OK', latency, count, tokens)
            else:
                return ('FAIL', latency, 0, 0)
    except Exception as e:
        return ('ERROR', time.time() - start, 0, 0)


async def test_embedding_concurrent(concurrency, batch_size=1, dim=1536):
    """每个并发请求发送 batch_size 条文本"""
    start = time.time()
    connector = aiohttp.TCPConnector(limit=concurrency + 10)
    async with aiohttp.ClientSession(connector=connector) as session:
        tasks = []
        for i in range(concurrency):
            texts = [EMB_TEXTS[(i * batch_size + j) % len(EMB_TEXTS)] for j in range(batch_size)]
            tasks.append(call_embedding(session, texts, dim))
        results = await asyncio.gather(*tasks)
    total_time = time.time() - start

    success = sum(1 for r in results if r[0] == 'OK')
    failed = concurrency - success
    latencies = [r[1] for r in results if r[0] == 'OK']
    total_texts = sum(r[2] for r in results if r[0] == 'OK')
    total_tokens = sum(r[3] for r in results if r[0] == 'OK')

    avg_lat = sum(latencies) / len(latencies) if latencies else 0
    max_lat = max(latencies) if latencies else 0
    min_lat = min(latencies) if latencies else 0
    texts_per_sec = total_texts / total_time if total_time > 0 else 0
    tps = total_tokens / total_time if total_time > 0 else 0

    print(f'  并发={concurrency:>3} batch={batch_size:>2} | 成功={success}/{concurrency} | '
          f'总耗时={total_time:>6.1f}s | '
          f'延迟 min={min_lat:.2f}s avg={avg_lat:.2f}s max={max_lat:.2f}s | '
          f'{texts_per_sec:.1f}text/s | {tps:.0f}tok/s')
    return (concurrency, batch_size, success, failed, total_time, avg_lat, max_lat, texts_per_sec, tps)


async def main():
    # ===== VLM 极限测试 =====
    print('=' * 95)
    print('【测试1】Qwen3-VL-8B-Instruct 单卡并发极限')
    print('  模型: Qwen3-VL-8B-Instruct | max_tokens=150 | 图片URL输入')
    print('=' * 95)

    vlm_results = []
    for c in [1, 4, 8, 16, 32, 64, 96, 128, 192, 256]:
        r = await test_vlm_concurrent(c)
        vlm_results.append(r)
        if r[2] > c * 0.3:  # 超过30%失败则停止
            print('  *** 失败率过高，停止测试 ***')
            break
        await asyncio.sleep(3)

    # ===== Embedding 极限测试 =====
    print()
    print('=' * 95)
    print('【测试2】Qwen3-Embedding-8B 单卡并发极限 (dim=1536)')
    print('  模型: qwen3-embedding-8b-local | dimensions=1536')
    print('=' * 95)

    print('\n  --- 单条文本并发 (batch_size=1) ---')
    emb_results_single = []
    for c in [1, 4, 8, 16, 32, 64, 128, 256, 512]:
        r = await test_embedding_concurrent(c, batch_size=1, dim=1536)
        emb_results_single.append(r)
        if r[3] > c * 0.3:
            print('  *** 失败率过高，停止测试 ***')
            break
        await asyncio.sleep(2)

    print('\n  --- 批量文本并发 (batch_size=8) ---')
    emb_results_batch = []
    for c in [1, 4, 8, 16, 32, 64, 128]:
        r = await test_embedding_concurrent(c, batch_size=8, dim=1536)
        emb_results_batch.append(r)
        if r[3] > c * 0.3:
            print('  *** 失败率过高，停止测试 ***')
            break
        await asyncio.sleep(2)

    print('\n  --- 批量文本并发 (batch_size=16) ---')
    emb_results_batch16 = []
    for c in [1, 4, 8, 16, 32, 64]:
        r = await test_embedding_concurrent(c, batch_size=16, dim=1536)
        emb_results_batch16.append(r)
        if r[3] > c * 0.3:
            print('  *** 失败率过高，停止测试 ***')
            break
        await asyncio.sleep(2)

    # ===== 汇总 =====
    print()
    print('=' * 95)
    print('汇总: VLM 极限')
    print('-' * 95)
    print(f'{"并发":>6} | {"成功率":>8} | {"总耗时":>7} | {"平均延迟":>7} | {"最大延迟":>7} | {"吞吐":>8} | {"Token速度":>9}')
    print('-' * 95)
    for c, s, f, t, avg, mx, thr, tps in vlm_results:
        print(f'{c:>6} | {s:>4}/{c:<4}| {t:>6.1f}s | {avg:>6.1f}s | {mx:>6.1f}s | {thr:>6.2f}r/s | {tps:>7.0f}t/s')

    print()
    print('汇总: Embedding 极限 (dim=1536)')
    print('-' * 95)
    print(f'{"并发":>6} | {"batch":>5} | {"成功率":>8} | {"总耗时":>7} | {"平均延迟":>8} | {"最大延迟":>8} | {"文本速度":>9} | {"Token速度":>9}')
    print('-' * 95)
    for results_list in [emb_results_single, emb_results_batch, emb_results_batch16]:
        for c, bs, s, f, t, avg, mx, tps_text, tps_tok in results_list:
            print(f'{c:>6} | {bs:>5} | {s:>4}/{c:<4}| {t:>6.1f}s | {avg:>7.2f}s | {mx:>7.2f}s | {tps_text:>7.1f}t/s | {tps_tok:>7.0f}t/s')
        print('-' * 95)

    print('=' * 95)
    print('测试完成')


if __name__ == '__main__':
    asyncio.run(main())
