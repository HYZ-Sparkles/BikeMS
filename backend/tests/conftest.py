"""pytest 基座：单一 HTTP API 接缝（TestClient）+ 真实 PostgreSQL。

隔离策略：session 开始按序执行 sql/ 脚本（schema → seed → 触发器 → 存储过程 → 视图）
幂等重建；每个测试前 TRUNCATE 业务表。注意：测试会清空 DATABASE_URL 指向库的
业务表——需要专用测试库时，用环境变量 DATABASE_URL 覆盖（见 backend/README.md）。
"""

import asyncio
from collections.abc import Iterator

import asyncpg
import pytest
from fastapi.testclient import TestClient

from bikems.config import postgres_dsn  # noqa: E402
from bikems.sql_scripts import apply_all, seed_sql  # noqa: E402

_DSN = postgres_dsn()

# 每测清空的业务表（随工单充实）；app_config / app_state 是配置不是业务数据，
# 不 TRUNCATE 而是重放种子复位（改刻度 / 删行测回退的用例由此互不污染）
_TRUNCATE_TABLES = ("users", "bikes", "orders", "transactions", "faults")


def _run(coro) -> None:
    asyncio.run(coro)


async def _apply_schema() -> None:
    conn = await asyncpg.connect(_DSN)
    try:
        await apply_all(conn)
    finally:
        await conn.close()


async def _truncate_and_reset_config() -> None:
    conn = await asyncpg.connect(_DSN)
    try:
        tables = ", ".join(_TRUNCATE_TABLES)
        await conn.execute(f"TRUNCATE TABLE {tables} RESTART IDENTITY CASCADE")
        await conn.execute(seed_sql())
    finally:
        await conn.close()


@pytest.fixture(scope="session", autouse=True)
def apply_schema() -> None:
    _run(_apply_schema())


@pytest.fixture(autouse=True)
def clean_tables() -> None:
    _run(_truncate_and_reset_config())


@pytest.fixture()
def client() -> Iterator[TestClient]:
    from bikems.main import app

    with TestClient(app) as c:
        yield c
