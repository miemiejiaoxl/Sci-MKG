import asyncio
import io
import logging
import zipfile
from pathlib import Path

import httpx

from app.config import get_config

logger = logging.getLogger(__name__)


class MineruService:
    def __init__(self):
        cfg = get_config().get("mineru", {})
        raw = cfg.get("router_url") or cfg.get("router_urls")
        if isinstance(raw, list):
            self.url = raw[0].rstrip("/")
        else:
            self.url = raw.rstrip("/")
        self.timeout = cfg.get("timeout", 600)
        self._client: httpx.AsyncClient | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(connect=30, read=self.timeout, write=60, pool=30),
                limits=httpx.Limits(max_connections=30, max_keepalive_connections=10),
            )
        return self._client

    async def close(self):
        if self._client and not self._client.is_closed:
            await self._client.aclose()
            self._client = None

    async def health_check(self) -> dict:
        client = await self._get_client()
        resp = await client.get(f"{self.url}/health", timeout=15.0)
        resp.raise_for_status()
        return resp.json()

    async def get_healthy_count(self) -> tuple[int, int]:
        try:
            health = await self.health_check()
            servers = health.get("servers", [])
            total = len(servers)
            healthy = sum(1 for s in servers if s.get("healthy"))
            return healthy, total
        except Exception:
            return 0, 0

    async def get_max_concurrent(self) -> int:
        try:
            health = await self.health_check()
            return health.get("max_concurrent_requests", 24)
        except Exception:
            logger.warning("MinerU %s unreachable, defaulting to 24", self.url)
            return 24

    async def wait_until_ready(self, timeout: float = 120):
        elapsed = 0.0
        interval = 5.0
        while elapsed < timeout:
            try:
                health = await self.health_check()
                servers = health.get("servers", [])
                total = len(servers)
                healthy = sum(1 for s in servers if s.get("healthy"))
                if healthy == total and total > 0:
                    logger.info("MinerU ready: %d/%d GPUs healthy", healthy, total)
                    return
                logger.info("MinerU warming up: %d/%d GPUs healthy, waiting...", healthy, total)
            except Exception as e:
                logger.info("MinerU not reachable yet: %s", e)
            await asyncio.sleep(interval)
            elapsed += interval
        logger.warning("MinerU warm-up timeout after %.0fs, proceeding anyway", timeout)

    async def submit_task(self, file_path: Path) -> str:
        max_retries = 10
        base_delay = 15.0
        client = await self._get_client()

        for attempt in range(max_retries):
            with open(file_path, "rb") as fh:
                try:
                    resp = await client.post(
                        f"{self.url}/tasks",
                        files=[("files", (file_path.name, fh, "application/octet-stream"))],
                        data={
                            "return_md": "true",
                            "return_images": "true",
                            "return_content_list": "true",
                            "response_format_zip": "true",
                        },
                    )
                    if resp.status_code in (502, 503):
                        delay = base_delay * (attempt + 1)
                        logger.warning(
                            "MinerU returned %d, retry %d/%d in %.0fs",
                            resp.status_code, attempt + 1, max_retries, delay,
                        )
                        await asyncio.sleep(delay)
                        continue
                    if resp.status_code not in (200, 202):
                        logger.error("MinerU submit failed: status=%d body=%s", resp.status_code, resp.text[:500])
                        resp.raise_for_status()
                    data = resp.json()
                    logger.info("MinerU submit OK: task_id=%s file=%s", data.get("task_id"), file_path.name)
                    return data["task_id"]
                except httpx.TimeoutException:
                    delay = base_delay * (attempt + 1)
                    logger.warning("MinerU submit timeout, retry %d/%d in %.0fs", attempt + 1, max_retries, delay)
                    await asyncio.sleep(delay)
                    continue
                except (httpx.ConnectError, httpx.RemoteProtocolError) as e:
                    delay = base_delay * (attempt + 1)
                    logger.warning("MinerU connection error: %s, retry %d/%d in %.0fs", e, attempt + 1, max_retries, delay)
                    await asyncio.sleep(delay)
                    continue

        raise RuntimeError(f"MinerU busy after {max_retries} retries")

    async def poll_until_done(self, task_id: str, interval: float = 3.0) -> dict:
        max_wait = self.timeout
        elapsed = 0.0
        transient_errors = 0
        client = await self._get_client()
        while elapsed < max_wait:
            try:
                resp = await client.get(f"{self.url}/tasks/{task_id}", timeout=30.0)
                if resp.status_code in (502, 503):
                    transient_errors += 1
                    if transient_errors > 20:
                        return {"status": "failed", "error": "Too many transient errors polling"}
                    await asyncio.sleep(interval * 2)
                    elapsed += interval * 2
                    continue
                resp.raise_for_status()
                transient_errors = 0
                status = resp.json()
                if status["status"] in ("completed", "failed"):
                    return status
            except httpx.HTTPStatusError:
                raise
            except Exception:
                transient_errors += 1
                if transient_errors > 20:
                    return {"status": "failed", "error": "Too many connection errors polling"}
            await asyncio.sleep(interval)
            elapsed += interval
        return {"status": "failed", "error": f"Polling timeout after {max_wait}s"}

    async def download_result_zip(self, task_id: str) -> bytes:
        client = await self._get_client()
        resp = await client.get(f"{self.url}/tasks/{task_id}/result")
        resp.raise_for_status()
        return resp.content

    @staticmethod
    def extract_zip(zip_bytes: bytes, raw_dir: Path):
        raw_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            top_dirs = {n.split("/")[0] for n in zf.namelist() if "/" in n}
            logger.info("ZIP top-level dirs: %s", sorted(top_dirs))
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
                elif item.is_dir():
                    import shutil
                    shutil.copytree(item, dest, dirs_exist_ok=True)
                    shutil.rmtree(item)
            if hybrid_dir.exists() and not any(hybrid_dir.iterdir()):
                hybrid_dir.rmdir()
