"""
Rebuild GraphML for Projects 4 and 5 with full attributes:
- entity_type (from LLM cache, unified to Title Case)
- node description (from vdb_entities)
- edge description (from vdb_relationships)
"""
import json
import re
import networkx as nx

illegal_xml = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f]')

def clean(s):
    if isinstance(s, str):
        return illegal_xml.sub('', s)
    return s or ''


def rebuild_graphml(project_id):
    base = f'data/graphs/{project_id}'
    print(f'\n=== Project {project_id} ===')

    with open(f'{base}/kv_store_entity_chunks.json', 'r', encoding='utf-8') as f:
        ec = json.load(f)
    print(f'  entity_chunks: {len(ec)} nodes')

    with open(f'{base}/kv_store_relation_chunks.json', 'r', encoding='utf-8') as f:
        rc = json.load(f)
    print(f'  relation_chunks: {len(rc)} edges')

    with open(f'{base}/vdb_entities.json', 'r', encoding='utf-8') as f:
        vdb_e = json.load(f)
    entity_desc = {}
    for item in vdb_e.get('data', []):
        name = item.get('entity_name', '')
        content = item.get('content', '')
        lines = content.split('\n', 1)
        desc = lines[1].strip() if len(lines) > 1 else ''
        if name and name not in entity_desc:
            entity_desc[name] = desc
    print(f'  vdb_entities descriptions: {len(entity_desc)}')

    with open(f'{base}/vdb_relationships.json', 'r', encoding='utf-8') as f:
        vdb_r = json.load(f)
    edge_desc = {}
    for item in vdb_r.get('data', []):
        src = item.get('src_id', '')
        tgt = item.get('tgt_id', '')
        content = item.get('content', '')
        if src and tgt:
            key = f'{src}<SEP>{tgt}'
            if key not in edge_desc:
                lines = content.split('\n', 1)
                desc = lines[1].strip() if len(lines) > 1 else lines[0]
                edge_desc[key] = desc
    print(f'  vdb_relationships descriptions: {len(edge_desc)}')

    print(f'  Loading LLM cache...')
    entity_type_map = {}
    try:
        with open(f'{base}/kv_store_llm_response_cache.json', 'r', encoding='utf-8') as f:
            cache = json.load(f)

        for key, value in cache.items():
            if not key.startswith('default:extract:'):
                continue
            if isinstance(value, dict):
                text = value.get('return', '') or ''
            elif isinstance(value, str):
                text = value
            else:
                continue

            for line in text.split('\n'):
                line = line.strip()
                if not line.startswith('entity'):
                    continue
                parts = line.split('<|#|>')
                if len(parts) >= 3:
                    entity_name = parts[1].strip()
                    entity_type = parts[2].strip().title()
                    if entity_name and entity_name not in entity_type_map:
                        entity_type_map[entity_name] = entity_type

        print(f'  entity_types extracted: {len(entity_type_map)}')
    except Exception as e:
        print(f'  Warning: could not parse LLM cache: {e}')

    G = nx.Graph()
    for name in ec.keys():
        clean_name = clean(name)
        desc = clean(entity_desc.get(name, ''))
        etype = clean(entity_type_map.get(name, ''))
        G.add_node(clean_name, description=desc, entity_type=etype)

    added_edges = 0
    for key, val in rc.items():
        parts = key.split('<SEP>')
        if len(parts) == 2:
            src = clean(parts[0])
            tgt = clean(parts[1])
            if src in G.nodes and tgt in G.nodes:
                desc = clean(edge_desc.get(key, ''))
                G.add_edge(src, tgt, weight=val.get('count', 1), description=desc)
                added_edges += 1

    print(f'  Graph: {G.number_of_nodes()} nodes, {G.number_of_edges()} edges')

    typed = sum(1 for _, d in G.nodes(data=True) if d.get('entity_type'))
    print(f'  Nodes with entity_type: {typed}/{G.number_of_nodes()} ({typed/G.number_of_nodes()*100:.1f}%)')

    edged = sum(1 for _, _, d in G.edges(data=True) if d.get('description'))
    print(f'  Edges with description: {edged}/{G.number_of_edges()} ({edged/G.number_of_edges()*100:.1f}%)')

    nx.write_graphml(G, f'{base}/graph_chunk_entity_relation.graphml')
    print(f'  GraphML saved!')


if __name__ == '__main__':
    rebuild_graphml(4)
    print('\nDone!')
