from fastapi import APIRouter

from app.config import get_config
from app.services.minio_service import test_connection as test_minio
from app.services.mineru_service import MineruService

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health")
async def health_check():
    checks = {}

    from app.database import get_engine
    try:
        async with get_engine().connect() as conn:
            await conn.execute(__import__("sqlalchemy").text("SELECT 1"))
        checks["postgresql"] = {"ok": True}
    except Exception as e:
        checks["postgresql"] = {"ok": False, "error": str(e)}

    minio_ok, minio_msg = test_minio()
    checks["minio"] = {"ok": minio_ok, "error": None if minio_ok else minio_msg}

    try:
        mineru = MineruService()
        info = await mineru.health_check()
        checks["mineru"] = {"ok": True, "max_concurrent": info.get("max_concurrent_requests")}
    except Exception as e:
        checks["mineru"] = {"ok": False, "error": str(e)}

    all_ok = all(c["ok"] for c in checks.values())
    return {"status": "healthy" if all_ok else "degraded", "checks": checks}


@router.get("/settings")
async def get_settings():
    cfg = get_config()
    return {
        "mineru_router_url": cfg.get("mineru", {}).get("router_url"),
        "lightrag": cfg.get("lightrag", {}),
        "llm": {k: v for k, v in cfg.get("llm", {}).items() if k != "api_key"},
        "embedding": {k: v for k, v in cfg.get("embedding", {}).items() if k != "api_key"},
        "vision": {k: v for k, v in cfg.get("vision", {}).items() if k != "api_key"},
    }
