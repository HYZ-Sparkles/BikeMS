"""异步 SQLAlchemy 引擎与 Session 工厂。

提供：
- ``engine``：全局异步引擎
- ``AsyncSessionLocal``：session 工厂
- ``init_db()``：FastAPI lifespan 启动时调用（开发期可建表用）
- ``get_db()``：FastAPI 依赖注入，一次请求一个 session
"""

from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlmodel import SQLModel

from app.config import get_settings

settings = get_settings()

engine = create_async_engine(
    settings.database_url,
    echo=False,
    pool_size=10,
    max_overflow=20,
    # 注意：pool_pre_ping 与 asyncpg 在 SQLAlchemy 2.0 上会触发 MissingGreenlet
    pool_pre_ping=False,
)

AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


async def init_db() -> None:
    """启动钩子：开发期创建尚未存在的表（生产请通过 sql/ 脚本管理）。"""
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)


async def get_db() -> AsyncIterator[AsyncSession]:
    """FastAPI 依赖：yield 一个 AsyncSession，异常时回滚。"""
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
