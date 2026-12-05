import os
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase

from app.config import settings

_connect_args = (
    {
        "statement_cache_size": 0,
        "prepared_statement_cache_size": 0,
    }
    if ":6543" in settings.database_url
    else {}
)

_POOL_SIZE = int(os.getenv("DB_POOL_SIZE", "8"))
_MAX_OVERFLOW = int(os.getenv("DB_MAX_OVERFLOW", "12"))

engine = create_async_engine(
    settings.database_url,
    echo=False,
    pool_size=_POOL_SIZE,
    max_overflow=_MAX_OVERFLOW,
    pool_timeout=15,
    pool_recycle=180,
    pool_use_lifo=True,
    pool_pre_ping=True,
    connect_args=_connect_args,
)

AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


async def get_db() -> AsyncSession:
    async with AsyncSessionLocal() as session:
        yield session
