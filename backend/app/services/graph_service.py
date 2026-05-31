import logging

from app.services.rag_instance_manager import rag_manager
from app.config import get_config

logger = logging.getLogger(__name__)


async def _get_lightrag(project_id: int):
    rag = await rag_manager.get_rag(project_id)
    if not rag.lightrag:
        raise ValueError(f"LightRAG not initialized for project {project_id}")
    return rag.lightrag


# --- Labels ---

async def get_labels(project_id: int) -> list[str]:
    lightrag = await _get_lightrag(project_id)
    return await lightrag.get_graph_labels()


async def get_popular_labels(project_id: int, limit: int = 300) -> list[str]:
    lightrag = await _get_lightrag(project_id)
    graph = lightrag.chunk_entity_relation_graph
    if hasattr(graph, '_graph') and graph._graph is not None:
        degree_sorted = sorted(graph._graph.degree(), key=lambda x: x[1], reverse=True)
        return [name for name, _ in degree_sorted[:limit]]
    return (await lightrag.get_graph_labels())[:limit]


async def search_labels(project_id: int, query: str, limit: int = 50) -> list[str]:
    all_labels = await get_labels(project_id)
    q = query.lower()
    return [label for label in all_labels if q in label.lower()][:limit]


# --- Subgraph ---

async def get_graph_data(project_id: int, node_label: str, max_depth: int = 3, max_nodes: int | None = None):
    if max_nodes is None:
        max_nodes = get_config().get("lightrag", {}).get("max_graph_nodes", 1000)
    lightrag = await _get_lightrag(project_id)
    kg = await lightrag.get_knowledge_graph(
        node_label=node_label,
        max_depth=max_depth,
        max_nodes=max_nodes,
    )
    return kg


async def get_full_graph(project_id: int, max_nodes: int = 500):
    """Return all nodes and edges from the graph (up to max_nodes)."""
    lightrag = await _get_lightrag(project_id)
    graph = lightrag.chunk_entity_relation_graph
    if not hasattr(graph, '_graph') or graph._graph is None:
        return {"nodes": [], "edges": []}

    g = graph._graph
    nodes = []
    for node_id, data in list(g.nodes(data=True))[:max_nodes]:
        nodes.append({
            "id": node_id,
            "label": node_id,
            "entity_type": data.get("entity_type", ""),
            "description": data.get("description", ""),
        })

    node_set = {n["id"] for n in nodes}
    edges = []
    for src, tgt, data in g.edges(data=True):
        if src in node_set and tgt in node_set:
            edges.append({
                "source": src,
                "target": tgt,
                "weight": data.get("weight", 1.0),
                "description": data.get("description", ""),
            })

    return {"nodes": nodes, "edges": edges}


# --- Entity CRUD ---

async def entity_exists(project_id: int, name: str) -> bool:
    lightrag = await _get_lightrag(project_id)
    entity = await lightrag.get_entity(name)
    return entity is not None


async def create_entity(project_id: int, entity_name: str, entity_data: dict) -> dict:
    lightrag = await _get_lightrag(project_id)
    return await lightrag.create_entity(entity_name, entity_data)


async def edit_entity(project_id: int, entity_name: str, updated_data: dict,
                      allow_rename: bool = False, allow_merge: bool = False) -> dict:
    lightrag = await _get_lightrag(project_id)
    return await lightrag.edit_entity(
        entity_name, updated_data,
        allow_rename=allow_rename, allow_merge=allow_merge,
    )


async def merge_entities(project_id: int, entities_to_change: list[str], entity_to_change_into: str) -> dict:
    lightrag = await _get_lightrag(project_id)
    return await lightrag.merge_entities(entities_to_change, entity_to_change_into)


# --- Relation CRUD ---

async def create_relation(project_id: int, source_entity: str, target_entity: str, relation_data: dict) -> dict:
    lightrag = await _get_lightrag(project_id)
    return await lightrag.create_relation(source_entity, target_entity, relation_data)


async def edit_relation(project_id: int, source_id: str, target_id: str, updated_data: dict) -> dict:
    lightrag = await _get_lightrag(project_id)
    return await lightrag.edit_relation(source_id, target_id, updated_data)


# --- Delete operations ---

async def delete_by_entity(project_id: int, entity_name: str):
    lightrag = await _get_lightrag(project_id)
    await lightrag.adelete_by_entity(entity_name)
    return {"deleted": entity_name}


async def delete_by_relation(project_id: int, source_entity: str, target_entity: str):
    lightrag = await _get_lightrag(project_id)
    await lightrag.adelete_by_relation(source_entity, target_entity)
    return {"deleted": f"{source_entity} -> {target_entity}"}


async def delete_by_doc_id(project_id: int, doc_id: str):
    lightrag = await _get_lightrag(project_id)
    await lightrag.adelete_by_doc_id(doc_id)
    return {"deleted_doc": doc_id}


# --- Info & Export ---

async def get_entity_info(project_id: int, entity_name: str) -> dict | None:
    lightrag = await _get_lightrag(project_id)
    return await lightrag.get_entity_info(entity_name)


async def get_relation_info(project_id: int, source_entity: str, target_entity: str) -> dict | None:
    lightrag = await _get_lightrag(project_id)
    return await lightrag.get_relation_info(source_entity, target_entity)


async def export_data(project_id: int) -> dict:
    lightrag = await _get_lightrag(project_id)
    return await lightrag.aexport_data()


async def get_docs_status(project_id: int) -> dict:
    lightrag = await _get_lightrag(project_id)
    statuses = {}
    for status_type in ["processed", "pending", "failed"]:
        docs = await lightrag.get_docs_by_status(status_type)
        statuses[status_type] = docs if docs else []
    return statuses
