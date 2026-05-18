import logging
from collections import defaultdict

from fastapi import WebSocket

logger = logging.getLogger(__name__)


class ConnectionManager:
    def __init__(self):
        self._batch_connections: dict[int, list[WebSocket]] = defaultdict(list)
        self._project_connections: dict[int, list[WebSocket]] = defaultdict(list)

    async def connect_batch(self, batch_id: int, ws: WebSocket):
        await ws.accept()
        self._batch_connections[batch_id].append(ws)

    async def connect_project(self, project_id: int, ws: WebSocket):
        await ws.accept()
        self._project_connections[project_id].append(ws)

    def disconnect_batch(self, batch_id: int, ws: WebSocket):
        conns = self._batch_connections.get(batch_id, [])
        if ws in conns:
            conns.remove(ws)

    def disconnect_project(self, project_id: int, ws: WebSocket):
        conns = self._project_connections.get(project_id, [])
        if ws in conns:
            conns.remove(ws)

    async def send_to_batch(self, batch_id: int, data: dict):
        dead = []
        for ws in self._batch_connections.get(batch_id, []):
            try:
                await ws.send_json(data)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect_batch(batch_id, ws)

    async def send_to_project(self, project_id: int, data: dict):
        dead = []
        for ws in self._project_connections.get(project_id, []):
            try:
                await ws.send_json(data)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect_project(project_id, ws)


manager = ConnectionManager()
