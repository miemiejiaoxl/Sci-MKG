from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from app.config import get_config

_engine = None
_session_factory = None


def get_engine():
    global _engine
    if _engine is None:
        cfg = get_config()["postgresql"]
        _engine = create_async_engine(
            cfg["url"],
            echo=False,
            pool_size=cfg.get("pool_size", 10),
            max_overflow=cfg.get("max_overflow", 20),
            pool_recycle=cfg.get("pool_recycle", 300),
        )
    return _engine


def get_session_factory():
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            get_engine(), class_=AsyncSession, expire_on_commit=False
        )
    return _session_factory


async def get_db():
    factory = get_session_factory()
    async with factory() as session:
        yield session
