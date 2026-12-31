import logging
from contextlib import asynccontextmanager
from typing import AsyncGenerator, Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings

logger = logging.getLogger(__name__)

_engine: Optional[AsyncEngine] = None
_session_factory: Optional[async_sessionmaker[AsyncSession]] = None


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        settings = get_settings()
        _engine = create_async_engine(
            settings.async_database_url,
            pool_size=10,
            max_overflow=20,
            pool_pre_ping=True,
            future=True,
            # Disable prepared statement cache for Supabase Transaction Pooler (PgBouncer) compatibility
            connect_args={"statement_cache_size": 0},
        )
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            bind=get_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
    return _session_factory


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


@asynccontextmanager
async def tenant_db_session(platform_id: str) -> AsyncGenerator[AsyncSession, None]:
    """Opens a session with app.current_platform_id set for PostgreSQL RLS enforcement."""
    factory = get_session_factory()
    async with factory() as session:
        try:
            await session.execute(
                text("SELECT set_config('app.current_platform_id', :pid, true)"),
                {"pid": str(platform_id)},
            )
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def check_db_health() -> bool:
    try:
        async with get_engine().connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True
    except Exception as exc:
        logger.warning("Database health check failed: %s", exc)
        return False


async def close_db() -> None:
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None


def format_pgvector(values: list[float]) -> str:
    """Formats a float list into pgvector textual representation: '[0.1,0.2,...]'."""
    return "[" + ",".join(f"{float(v):.8f}" for v in values) + "]"
