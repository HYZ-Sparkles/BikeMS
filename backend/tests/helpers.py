"""接缝测试共享辅助：注册 / 登录 / 管理员 / 造数 / 直连测试库（工单 04 起多文件复用）。"""

import asyncio
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal

import asyncpg
from fastapi.testclient import TestClient

from bikems.config import postgres_dsn

_DSN = postgres_dsn()

# 造数固定时刻（naive UTC）：created_at 等非断言字段统一用，个别用例另传覆盖
FIXED_TS = datetime(2026, 1, 1, 0, 0, 0)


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


def make_admin(client: TestClient, username: str = "boss") -> tuple[int, str]:
    """注册普通用户后直连升 role=1 再登录，返回 (user_id, token)。

    管理员无注册入口（README 身份认证），走真实注册流程保证 pwd_changed_at 等
    口径与生产一致；role 提升不经 API（系统不提供该接口）。
    """
    body = register_user(client, username)
    db_execute("UPDATE users SET role = 1 WHERE user_id = $1", body["user_id"])
    return body["user_id"], login_user(client, username)


def insert_bike(
    status: int = 0,
    x: float | None = None,
    y: float | None = None,
    total_rides: int = 0,
    last_maintenance: datetime | None = None,
    created_at: datetime | None = None,
) -> int:
    """直插一辆车并返回 bike_id（status 四态语义同 bikes 表；坐标缺省 NULL）。"""
    return db_fetch(
        "INSERT INTO bikes (status, current_x, current_y, total_rides,"
        " last_maintenance, created_at)"
        " VALUES ($1, $2, $3, $4, $5, $6) RETURNING bike_id",
        status,
        x,
        y,
        total_rides,
        last_maintenance,
        created_at or FIXED_TS,
    )[0]["bike_id"]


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


def fund_user(uid: int, amount: str = "100.00") -> None:
    """直连给用户充值余额（绕过 recharge 存储过程，仅为过开锁触发器的余额校验）。

    统计 / 监控等只关心聚合与口径的测试用：造数须过开锁触发器（sql/triggers.sql：
    余额 >= 1、车辆正常、无进行中/未结清异常订单），先充值再走真实开锁链路。
    """
    db_execute("UPDATE users SET balance = $2 WHERE user_id = $1", uid, Decimal(amount))
