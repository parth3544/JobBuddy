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

engine = create_async_engine(
    settings.database_url,
    echo=False,
    pool_size=2,
    max_overflow=3,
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
