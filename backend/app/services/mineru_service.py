import asyncio
import io
import logging
import zipfile
from pathlib import Path

import httpx

from app.config import get_config

logger = logging.getLogger(__name__)


class MineruService:
    def __init__(self, router_url: str | None = None, timeout: float = 600.0):
        cfg = get_config().get("mineru", {})
        self.router_url = (router_url or cfg["router_url"]).rstrip("/")
        self.timeout = timeout

    async def health_check(self) -> dict:
        async with httpx.AsyncClient() as client:
            resp = await client.get(f"{self.router_url}/health")
            resp.raise_for_status()
            return resp.json()

    async def get_chunk_size(self) -> int:
        health = await self.health_check()
        return health["max_concurrent_requests"]

    async def submit_chunk(self, file_paths: list[Path]) -> str:
        files = []
        file_handles = []
        for p in file_paths:
            fh = open(p, "rb")
            file_handles.append(fh)
            files.append(("files", (p.name, fh, "application/octet-stream")))

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(
                    f"{self.router_url}/tasks",
                    files=files,
                    data={
                        "return_md": "true",
                        "return_images": "true",
                        "return_content_list": "true",
                        "response_format_zip": "true",
                    },
                )
                resp.raise_for_status()
                return resp.json()["task_id"]
        finally:
            for fh in file_handles:
                fh.close()

    async def poll_until_done(self, task_id: str, interval: float = 3.0) -> dict:
        cfg = get_config().get("mineru", {})
        max_wait = cfg.get("timeout", 600)
        elapsed = 0.0
        async with httpx.AsyncClient() as client:
            while elapsed < max_wait:
                resp = await client.get(f"{self.router_url}/tasks/{task_id}")
                resp.raise_for_status()
                status = resp.json()
                if status["status"] in ("completed", "failed"):
                    return status
                await asyncio.sleep(interval)
                elapsed += interval
        return {"status": "failed", "error": f"Polling timeout after {max_wait}s"}

    async def download_result_zip(self, task_id: str) -> bytes:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.get(f"{self.router_url}/tasks/{task_id}/result")
            resp.raise_for_status()
            return resp.content

    @staticmethod
    def extract_zip(zip_bytes: bytes, raw_dir: Path):
        raw_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            for member in zf.namelist():
                target = (raw_dir / member).resolve()
                if not target.is_relative_to(raw_dir.resolve()):
                    raise ValueError(f"Zip entry escapes target dir: {member}")
            zf.extractall(raw_dir)

        # Flatten hybrid_auto subdirectories:
        # ZIP structure: {filename}/hybrid_auto/{filename}.md, images/, etc.
        # Target:        {filename}/{filename}.md, images/, etc.
        for child in raw_dir.iterdir():
            if not child.is_dir():
                continue
            hybrid_dir = child / "hybrid_auto"
            if not hybrid_dir.is_dir():
                continue
            for item in hybrid_dir.iterdir():
                dest = child / item.name
                if not dest.exists():
                    item.rename(dest)
            hybrid_dir.rmdir()
