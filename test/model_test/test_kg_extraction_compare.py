# -*- coding: utf-8 -*-
"""
知识图谱实体抽取质量对比测试
对比: 本地 qwen3-27b / qwen3.5-397b-a17b vs 云端 qwen3.5-plus
关闭思考模式，测试纯抽取能力
"""
import asyncio, aiohttp, json, time, sys, os

sys.stdout.reconfigure(encoding='utf-8')

# ===== 配置 =====
CLOUD_URL = 'https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions'
CLOUD_KEY = os.getenv('LLM_API_KEY', '')

MODELS = [
    {'name': 'qwen3.5-27b', 'url': CLOUD_URL, 'key': CLOUD_KEY, 'label': 'Qwen3.5-27B (开源)'},
    {'name': 'qwen3.5-397b-a17b', 'url': CLOUD_URL, 'key': CLOUD_KEY, 'label': 'Qwen3.5-397B-A17B (MoE)'},
    {'name': 'qwen3.5-plus', 'url': CLOUD_URL, 'key': CLOUD_KEY, 'label': 'Qwen3.5-Plus (官方)'},
]

# ===== 抽取 Prompt (模拟 LightRAG 实体抽取) =====
SYSTEM_PROMPT = """你是一个专业的科学文献知识图谱构建助手。从给定文本中抽取实体和关系。

输出要求：严格JSON格式，不要输出任何其他内容。
{
  "entities": [{"name": "实体名", "type": "实体类型", "description": "简短描述"}],
  "relations": [{"source": "源实体", "target": "目标实体", "relation": "关系类型", "description": "关系描述"}]
}

实体类型包括: ScientificProblem, Method, Mechanism, Phenomenon, System, Condition, Result, Metric, Dataset, Equation, Paper, Person, Organization, Other"""

TEST_TEXTS = [
    {
        'id': 1,
        'title': '材料科学',
        'text': '石墨烯是由碳原子以sp2杂化轨道组成的六角型蜂巢晶格的二维碳纳米材料。2004年，英国曼彻斯特大学的Andre Geim和Konstantin Novoselov通过机械剥离法首次从石墨中分离出石墨烯，并因此获得2010年诺贝尔物理学奖。石墨烯具有优异的光学、电学和力学特性，其电子迁移率可达200000 cm²/(V·s)，是硅的100倍以上，热导率高达5300 W/(m·K)。',
    },
    {
        'id': 2,
        'title': '深度学习',
        'text': 'Transformer架构由Vaswani等人在2017年的论文"Attention Is All You Need"中提出，彻底改变了自然语言处理领域。该模型摒弃了传统的循环神经网络结构，完全基于自注意力机制(Self-Attention)进行序列建模。Multi-Head Attention允许模型同时关注不同位置的信息，而位置编码(Positional Encoding)则为模型提供序列顺序信息。BERT和GPT系列模型均基于Transformer架构构建。',
    },
    {
        'id': 3,
        'title': '生物医学',
        'text': 'CRISPR-Cas9基因编辑技术由Jennifer Doudna和Emmanuelle Charpentier于2012年开发，她们因此获得2020年诺贝尔化学奖。该技术利用向导RNA(gRNA)引导Cas9核酸酶精确切割目标DNA双链，实现基因敲除、插入或替换。在临床应用中，CRISPR已被用于治疗镰刀型细胞贫血症和β-地中海贫血。然而，脱靶效应(Off-target effects)仍是该技术面临的主要安全挑战。',
    },
    {
        'id': 4,
        'title': '天体物理',
        'text': '2019年，事件视界望远镜(EHT)团队发布了人类首张黑洞照片，拍摄对象为M87星系中心的超大质量黑洞，其质量约为太阳的65亿倍。EHT利用甚长基线干涉测量(VLBI)技术，将分布在全球8个观测站的射电望远镜组成一个等效口径约为地球直径的虚拟望远镜，实现了20微角秒的角分辨率。该成果验证了爱因斯坦广义相对论在强引力场下的预言。',
    },
]


async def call_model(session, model_cfg, text):
    headers = {
        'Authorization': f'Bearer {model_cfg["key"]}',
        'Content-Type': 'application/json',
    }
    body = {
        'model': model_cfg['name'],
        'messages': [
            {'role': 'system', 'content': SYSTEM_PROMPT},
            {'role': 'user', 'content': f'请从以下科学文本中抽取实体和关系：\n\n{text}'},
        ],
        'max_tokens': 2000,
        'temperature': 0,
        'extra_body': {'enable_thinking': False},
    }

    start = time.time()
    try:
        async with session.post(model_cfg['url'], headers=headers, json=body,
                                timeout=aiohttp.ClientTimeout(total=120)) as resp:
            latency = time.time() - start
            if resp.status == 200:
                data = await resp.json()
                content = data['choices'][0]['message']['content']
                tokens = data.get('usage', {})
                return {
                    'status': 'OK',
                    'content': content,
                    'latency': latency,
                    'prompt_tokens': tokens.get('prompt_tokens', 0),
                    'completion_tokens': tokens.get('completion_tokens', 0),
                }
            else:
                err = await resp.text()
                return {'status': 'FAIL', 'content': err[:200], 'latency': latency,
                        'prompt_tokens': 0, 'completion_tokens': 0}
    except Exception as e:
        return {'status': 'ERROR', 'content': str(e)[:200], 'latency': time.time() - start,
                'prompt_tokens': 0, 'completion_tokens': 0}


def parse_json_output(content):
    content = content.strip()
    if content.startswith('```'):
        lines = content.split('\n')
        content = '\n'.join(lines[1:-1] if lines[-1].strip() == '```' else lines[1:])
    try:
        data = json.loads(content)
        entities = data.get('entities', [])
        relations = data.get('relations', [])
        return entities, relations, True
    except json.JSONDecodeError:
        start = content.find('{')
        end = content.rfind('}')
        if start != -1 and end != -1:
            try:
                data = json.loads(content[start:end+1])
                return data.get('entities', []), data.get('relations', []), True
            except:
                pass
        return [], [], False


def score_extraction(entities, relations):
    e_score = min(len(entities), 10) * 2
    r_score = min(len(relations), 8) * 3
    type_bonus = sum(1 for e in entities if e.get('type') in
                     ['ScientificProblem','Method','Mechanism','Phenomenon','System',
                      'Result','Metric','Dataset','Paper','Person','Organization']) * 1
    desc_bonus = sum(1 for e in entities if e.get('description', '')) * 0.5
    desc_bonus += sum(1 for r in relations if r.get('description', '')) * 0.5
    return round(e_score + r_score + type_bonus + desc_bonus, 1)


async def main():
    print('=' * 100)
    print('知识图谱实体抽取质量对比测试')
    print('对比: Qwen3.5-27B / Qwen3.5-397B-A17B vs Qwen3.5-Plus')
    print('模式: 关闭思考 (enable_thinking=false)')
    print('=' * 100)

    connector = aiohttp.TCPConnector(limit=10)
    async with aiohttp.ClientSession(connector=connector) as session:
        all_results = {}
        for model in MODELS:
            print(f'\n{"─"*80}')
            print(f'模型: {model["label"]} ({model["name"]})')
            print(f'{"─"*80}')
            model_results = []

            for sample in TEST_TEXTS:
                result = await call_model(session, model, sample['text'])
                entities, relations, valid_json = parse_json_output(result['content'])
                score = score_extraction(entities, relations) if valid_json else 0

                print(f'  [{sample["title"]}] {result["status"]} | '
                      f'{result["latency"]:.1f}s | '
                      f'实体={len(entities)} 关系={len(relations)} | '
                      f'JSON有效={valid_json} | 得分={score}')

                model_results.append({
                    'sample': sample['title'],
                    'status': result['status'],
                    'latency': result['latency'],
                    'entities': len(entities),
                    'relations': len(relations),
                    'valid_json': valid_json,
                    'score': score,
                    'raw': result['content'][:500],
                    'prompt_tokens': result['prompt_tokens'],
                    'completion_tokens': result['completion_tokens'],
                })
            all_results[model['label']] = model_results

    # ===== 汇总 =====
    print('\n' + '=' * 100)
    print('汇总对比')
    print('=' * 100)
    print(f'\n{"模型":<25} | {"平均延迟":>8} | {"平均实体":>8} | {"平均关系":>8} | {"JSON成功率":>10} | {"总得分":>8}')
    print('-' * 100)

    for label, results in all_results.items():
        avg_lat = sum(r['latency'] for r in results) / len(results)
        avg_ent = sum(r['entities'] for r in results) / len(results)
        avg_rel = sum(r['relations'] for r in results) / len(results)
        json_rate = sum(1 for r in results if r['valid_json']) / len(results) * 100
        total_score = sum(r['score'] for r in results)
        print(f'{label:<25} | {avg_lat:>7.1f}s | {avg_ent:>8.1f} | {avg_rel:>8.1f} | {json_rate:>8.0f}% | {total_score:>8.1f}')

    # 详细输出
    print('\n' + '=' * 100)
    print('各样本详细对比')
    print('=' * 100)
    for i, sample in enumerate(TEST_TEXTS):
        print(f'\n--- 样本{sample["id"]}: {sample["title"]} ---')
        for label, results in all_results.items():
            r = results[i]
            print(f'  {label:<25}: 实体={r["entities"]:>2} 关系={r["relations"]:>2} '
                  f'延迟={r["latency"]:.1f}s 得分={r["score"]}')

    # 保存详细结果
    with open('test_kg_compare_results.json', 'w', encoding='utf-8') as f:
        json.dump(all_results, f, ensure_ascii=False, indent=2)
    print('\n详细结果已保存到 test_kg_compare_results.json')


if __name__ == '__main__':
    asyncio.run(main())
