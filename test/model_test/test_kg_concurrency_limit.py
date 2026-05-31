# -*- coding: utf-8 -*-
"""
Qwen3.5-27B 知识图谱抽取并发极限测试
"""
import asyncio, aiohttp, json, time, sys, os

sys.stdout.reconfigure(encoding='utf-8')

API_KEY = os.getenv('LLM_API_KEY', '')
BASE_URL = os.getenv('LLM_BASE_URL', 'http://localhost/v1') + '/chat/completions'
HEADERS = {'Authorization': f'Bearer {API_KEY}', 'Content-Type': 'application/json'}
MODEL = 'Qwen3.5-27B'

SYSTEM_PROMPT = """你是一个专业的科学文献知识图谱构建助手。从给定文本中抽取实体和关系。
输出要求：严格JSON格式，不要输出任何其他内容。
{"entities": [{"name": "实体名", "type": "实体类型", "description": "简短描述"}], "relations": [{"source": "源实体", "target": "目标实体", "relation": "关系类型", "description": "关系描述"}]}
实体类型: ScientificProblem, Method, Mechanism, Phenomenon, System, Condition, Result, Metric, Dataset, Equation, Paper, Person, Organization, Other"""

# ~1200 tokens 的科学文本片段 (中文约400-500字)
TEXT_SAMPLES = [
    """石墨烯是由碳原子以sp2杂化轨道组成的六角型蜂巢晶格的二维碳纳米材料。2004年，英国曼彻斯特大学的Andre Geim和Konstantin Novoselov通过机械剥离法首次从石墨中分离出石墨烯，并因此获得2010年诺贝尔物理学奖。石墨烯具有优异的光学、电学和力学特性，其电子迁移率可达200000 cm²/(V·s)，是硅的100倍以上，热导率高达5300 W/(m·K)。在应用方面，石墨烯可用于制备超级电容器、锂离子电池电极材料、柔性显示屏和生物传感器。化学气相沉积法(CVD)是目前最有前景的大面积石墨烯制备方法，通过在铜箔基底上分解甲烷气体，可以生长出高质量的单层石墨烯薄膜。然而，将石墨烯从金属基底转移到目标基底的过程中容易引入缺陷和褶皱，这仍然是制约其商业化应用的关键技术瓶颈。""",

    """Transformer架构由Vaswani等人在2017年的论文"Attention Is All You Need"中提出，彻底改变了自然语言处理领域。该模型摒弃了传统的循环神经网络(RNN)和长短期记忆网络(LSTM)结构，完全基于自注意力机制(Self-Attention)进行序列建模。Multi-Head Attention允许模型同时关注不同位置的信息，而位置编码(Positional Encoding)则为模型提供序列顺序信息。在此基础上，BERT采用双向编码器进行预训练，通过掩码语言模型(MLM)和下一句预测(NSP)任务学习上下文表示。GPT系列则采用单向解码器架构，通过自回归方式生成文本。Vision Transformer(ViT)将图像分割为固定大小的patch序列，证明了Transformer在计算机视觉领域同样有效。近期的Mixture of Experts(MoE)架构通过稀疏激活实现了参数量的大幅扩展而不显著增加计算成本。""",

    """CRISPR-Cas9基因编辑技术由Jennifer Doudna和Emmanuelle Charpentier于2012年开发，她们因此获得2020年诺贝尔化学奖。该技术利用向导RNA(gRNA)引导Cas9核酸酶精确切割目标DNA双链，实现基因敲除、插入或替换。在临床应用中，CRISPR已被用于治疗镰刀型细胞贫血症和β-地中海贫血，Vertex Pharmaceuticals开发的Casgevy是首个获FDA批准的CRISPR疗法。然而，脱靶效应(Off-target effects)仍是该技术面临的主要安全挑战，可能导致非预期的基因组改变。为解决这一问题，研究者开发了高保真Cas9变体(如eSpCas9和HiFi Cas9)以及碱基编辑器(Base Editor)和先导编辑器(Prime Editor)等新一代工具，可在不产生双链断裂的情况下实现精确的单碱基替换或小片段插入删除。""",

    """2019年，事件视界望远镜(EHT)团队发布了人类首张黑洞照片，拍摄对象为M87星系中心的超大质量黑洞，其质量约为太阳的65亿倍。EHT利用甚长基线干涉测量(VLBI)技术，将分布在全球8个观测站的射电望远镜组成一个等效口径约为地球直径的虚拟望远镜，实现了20微角秒的角分辨率。该成果验证了爱因斯坦广义相对论在强引力场下的预言。2022年，EHT团队又发布了银河系中心黑洞Sgr A*的照片，其质量约为太阳的400万倍。黑洞的事件视界是光无法逃逸的边界，其半径由史瓦西半径公式r_s = 2GM/c²给出。吸积盘中的等离子体在接近事件视界时被加速到接近光速，产生强烈的同步辐射，这正是EHT观测到的环状亮斑结构的物理起源。""",

    """大语言模型(LLM)的涌现能力是指模型在参数量超过某个阈值后突然展现出的新能力，这一现象由Google Research的Jason Wei等人在2022年系统性地描述。典型的涌现能力包括思维链推理(Chain-of-Thought)、少样本学习(Few-shot Learning)和指令遵循(Instruction Following)。GPT-4在多项基准测试中展现了接近人类水平的表现，包括在美国律师资格考试中排名前10%。然而，LLM也面临幻觉(Hallucination)问题，即生成看似合理但事实错误的内容。检索增强生成(RAG)通过将外部知识库与生成模型结合，有效缓解了幻觉问题。RLHF(基于人类反馈的强化学习)则通过奖励模型引导LLM生成更符合人类偏好的输出，是ChatGPT成功的关键技术之一。""",

    """锂离子电池的正极材料经历了从LiCoO2到三元材料NCM(镍钴锰)再到磷酸铁锂LiFePO4的发展历程。John Goodenough因发现钴酸锂正极材料获得2019年诺贝尔化学奖。当前研究热点是固态电解质电池，用固态电解质(如Li7La3Zr2O12石榴石型和Li6PS5Cl硫化物型)替代传统液态有机电解液，可从根本上解决热失控安全问题并提升能量密度至500 Wh/kg以上。硅基负极材料理论比容量(4200 mAh/g)远超石墨(372 mAh/g)，但充放电过程中300%的体积膨胀导致严重的容量衰减。纳米结构设计(如硅纳米线、多孔硅和硅碳复合材料)和预锂化技术是解决硅负极循环稳定性的主要策略。宁德时代和比亚迪分别推出了麒麟电池和刀片电池，通过结构创新提升了系统级能量密度。""",
]


async def call_kg_extract(session, text_idx):
    text = TEXT_SAMPLES[text_idx % len(TEXT_SAMPLES)]
    body = {
        'model': MODEL,
        'messages': [
            {'role': 'system', 'content': SYSTEM_PROMPT},
            {'role': 'user', 'content': f'请从以下科学文本中抽取实体和关系：\n\n{text}'},
        ],
        'max_tokens': 2000,
        'temperature': 0,
        'chat_template_kwargs': {'enable_thinking': False},
    }
    start = time.time()
    try:
        async with session.post(BASE_URL, headers=HEADERS, json=body,
                                timeout=aiohttp.ClientTimeout(total=300)) as resp:
            latency = time.time() - start
            if resp.status == 200:
                data = await resp.json()
                tokens = data.get('usage', {})
                return ('OK', latency, tokens.get('completion_tokens', 0), tokens.get('prompt_tokens', 0))
            else:
                return ('FAIL', latency, 0, 0)
    except Exception as e:
        return ('ERROR', time.time() - start, 0, 0)


async def test_concurrent(concurrency):
    start = time.time()
    connector = aiohttp.TCPConnector(limit=concurrency + 10)
    async with aiohttp.ClientSession(connector=connector) as session:
        tasks = [call_kg_extract(session, i) for i in range(concurrency)]
        results = await asyncio.gather(*tasks)
    total_time = time.time() - start

    success = sum(1 for r in results if r[0] == 'OK')
    failed = concurrency - success
    latencies = [r[1] for r in results if r[0] == 'OK']
    total_out_tokens = sum(r[2] for r in results if r[0] == 'OK')
    total_in_tokens = sum(r[3] for r in results if r[0] == 'OK')

    avg_lat = sum(latencies) / len(latencies) if latencies else 0
    max_lat = max(latencies) if latencies else 0
    min_lat = min(latencies) if latencies else 0
    thr = success / total_time if total_time > 0 else 0
    out_tps = total_out_tokens / total_time if total_time > 0 else 0
    in_tps = total_in_tokens / total_time if total_time > 0 else 0

    print(f'  并发={concurrency:>3} | 成功={success}/{concurrency} | '
          f'总耗时={total_time:>6.1f}s | '
          f'延迟 min={min_lat:.1f}s avg={avg_lat:.1f}s max={max_lat:.1f}s | '
          f'{thr:.2f}r/s | 输入{in_tps:.0f}t/s 输出{out_tps:.0f}t/s')
    return {
        'concurrency': concurrency, 'success': success, 'failed': failed,
        'total_time': total_time, 'avg_lat': avg_lat, 'max_lat': max_lat,
        'min_lat': min_lat, 'throughput': thr, 'out_tps': out_tps, 'in_tps': in_tps,
    }


async def main():
    print('=' * 100)
    print(f'Qwen3.5-27B 知识图谱抽取并发极限测试')
    print(f'服务器: {os.getenv("LLM_BASE_URL", "localhost")}')
    print(f'输入: ~1200 tokens 科学文本 | 任务: 实体关系抽取 (JSON输出)')
    print(f'思考模式: 关闭')
    print('=' * 100)

    all_results = []
    for c in [1, 2, 4, 8, 12, 16, 24, 32, 48, 64, 96, 128, 192, 256]:
        r = await test_concurrent(c)
        all_results.append(r)
        if r['failed'] > c * 0.3:
            print('  *** 失败率过高，停止测试 ***')
            break
        await asyncio.sleep(3)

    # 汇总
    print('\n' + '=' * 100)
    print('汇总: Qwen3.5-27B 图谱抽取并发极限')
    print('-' * 100)
    print(f'{"并发":>6} | {"成功率":>8} | {"总耗时":>7} | {"平均延迟":>7} | '
          f'{"最大延迟":>7} | {"吞吐":>8} | {"输出tok/s":>10} | {"输入tok/s":>10}')
    print('-' * 100)
    for r in all_results:
        c = r['concurrency']
        print(f'{c:>6} | {r["success"]:>4}/{c:<4}| {r["total_time"]:>6.1f}s | '
              f'{r["avg_lat"]:>6.1f}s | {r["max_lat"]:>6.1f}s | '
              f'{r["throughput"]:>6.2f}r/s | {r["out_tps"]:>8.0f}t/s | {r["in_tps"]:>8.0f}t/s')
    print('=' * 100)

    # 找最佳吞吐点
    best = max(all_results, key=lambda x: x['throughput'])
    print(f'\n最佳吞吐: 并发={best["concurrency"]}, {best["throughput"]:.2f} req/s, '
          f'输出 {best["out_tps"]:.0f} tok/s')


if __name__ == '__main__':
    asyncio.run(main())
