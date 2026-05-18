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
