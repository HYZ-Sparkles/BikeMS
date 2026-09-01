"""接缝测试共享辅助：注册 / 登录 / 请求头 / 直连测试库（工单 04 起多文件复用）。"""

import asyncio
from collections.abc import Sequence

import asyncpg
from fastapi.testclient import TestClient

from bikems.config import postgres_dsn

_DSN = postgres_dsn()


def register_user(
    client: TestClient, username: str = "alice", password: str = "secret123"
) -> dict:
    """注册一个普通用户并返回响应体（含 user_id）。"""
    return client.post(
        "/api/v1/auth/register", json={"username": username, "password": password}
    ).json()


def login_user(
    client: TestClient, username: str = "alice", password: str = "secret123"
) -> str:
    """登录并返回 access_token（失败即断言炸掉，测试只关心成功路径的登录）。"""
    resp = client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    assert resp.status_code == 200
    return resp.json()["access_token"]


def bearer_headers(token: str) -> dict[str, str]:
    """带 Bearer 登录态的请求头。"""
    return {"Authorization": f"Bearer {token}"}


def db_execute(query: str, *args) -> None:
    """直连测试库执行单条语句（造数 / 验证约束用）。"""

    async def _run() -> None:
        conn = await asyncpg.connect(_DSN)
        try:
            await conn.execute(query, *args)
        finally:
            await conn.close()

    asyncio.run(_run())


def db_fetch(query: str, *args) -> list[asyncpg.Record]:
    """直连测试库查询（查库验证业务状态用）。"""

    async def _run() -> list[asyncpg.Record]:
        conn = await asyncpg.connect(_DSN)
        try:
            return await conn.fetch(query, *args)
        finally:
            await conn.close()

    return asyncio.run(_run())


def db_fetchval(query: str, *args) -> object | None:
    """直连测试库取单值（SELECT get_config(...) 之类的一行一列查询）。"""
    rows: Sequence[asyncpg.Record] = db_fetch(query, *args)
    return rows[0][0] if rows else None
