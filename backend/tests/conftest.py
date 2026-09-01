"""pytest 基座：单一 HTTP API 接缝（TestClient）+ 真实 PostgreSQL。

隔离策略：session 开始执行 sql/schema.sql 幂等重建表结构；每个测试前
TRUNCATE 业务表。注意：测试会清空 DATABASE_URL 指向库的业务表——
需要专用测试库时，用环境变量 DATABASE_URL 覆盖（见 backend/README.md）。
"""

import asyncio
from collections.abc import Iterator
from pathlib import Path

import asyncpg
import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
SCHEMA_FILE = BACKEND_DIR / "sql" / "schema.sql"

from bikems.config import get_settings  # noqa: E402

_DSN = get_settings().database_url.replace("postgresql+asyncpg://", "postgresql://", 1)

# 每测清空的业务表（随工单充实）
_TRUNCATE_TABLES = ("users",)


def _run(coro) -> None:
    asyncio.run(coro)


async def _apply_schema() -> None:
    conn = await asyncpg.connect(_DSN)
    try:
        await conn.execute(SCHEMA_FILE.read_text(encoding="utf-8"))
    finally:
        await conn.close()


async def _truncate() -> None:
    conn = await asyncpg.connect(_DSN)
    try:
        tables = ", ".join(_TRUNCATE_TABLES)
        await conn.execute(f"TRUNCATE TABLE {tables} RESTART IDENTITY CASCADE")
    finally:
        await conn.close()


@pytest.fixture(scope="session", autouse=True)
def apply_schema() -> None:
    _run(_apply_schema())


@pytest.fixture(autouse=True)
def clean_tables() -> None:
    _run(_truncate())


@pytest.fixture()
def client() -> Iterator[TestClient]:
    from bikems.main import app

    with TestClient(app) as c:
        yield c
