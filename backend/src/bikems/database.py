"""异步 SQLAlchemy 引擎与 Session 工厂。

表结构由 sql/ 脚本管理（schema.sql + init_db），应用启动不做 create_all。
"""

from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from bikems.config import get_settings

settings = get_settings()

engine = create_async_engine(
    settings.database_url,
    echo=False,
    # NullPool：测试中每个 TestClient 各有自己的事件循环，常驻连接池会把
    # asyncpg 连接绑死在旧 loop 上；本地直连建连开销可忽略，换来免疫跨循环问题
    poolclass=NullPool,
)

AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


async def get_db() -> AsyncIterator[AsyncSession]:
    """FastAPI 依赖：yield 一个 AsyncSession，异常时回滚。"""
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
