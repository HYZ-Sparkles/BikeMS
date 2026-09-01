"""用户接缝测试：充值 / 交易流水（工单 02）。"""

import asyncio
from datetime import datetime
from decimal import Decimal

import asyncpg
import pytest
from fastapi.testclient import TestClient

from bikems.config import postgres_dsn

from helpers import bearer_headers, login_user, register_user

_DSN = postgres_dsn()


def _db_execute(query: str, *args) -> None:
    """直连测试库执行单条写语句（造数 / 验证约束用）。"""

    async def _run() -> None:
        conn = await asyncpg.connect(_DSN)
        try:
            await conn.execute(query, *args)
        finally:
            await conn.close()

    asyncio.run(_run())


def _db_fetch(query: str, *args) -> list[asyncpg.Record]:
    async def _run() -> list[asyncpg.Record]:
        conn = await asyncpg.connect(_DSN)
        try:
            return await conn.fetch(query, *args)
        finally:
            await conn.close()

    return asyncio.run(_run())


def _get_tx(client: TestClient, token: str, params: dict | None = None) -> dict:
    resp = client.get(
        "/api/v1/users/me/transactions", headers=bearer_headers(token), params=params or {}
    )
    assert resp.status_code == 200
    return resp.json()


# ============================================================
# 充值
# ============================================================
def test_recharge_updates_balance_and_creates_transaction(client: TestClient) -> None:
    """充值任意正金额：余额立即增加，且生成 type=0、amount 为正的流水。"""
    register_user(client, "alice")
    token = login_user(client, "alice")

    resp = client.post(
        "/api/v1/users/me/recharge", headers=bearer_headers(token), json={"amount": "12.5"}
    )
    assert resp.status_code == 200
    assert Decimal(resp.json()["balance"]) == Decimal("12.5")

    # 再充一笔小额：余额累加而非覆盖
    resp = client.post(
        "/api/v1/users/me/recharge", headers=bearer_headers(token), json={"amount": "0.01"}
    )
    assert resp.status_code == 200
    assert Decimal(resp.json()["balance"]) == Decimal("12.51")

    # 流水经读接口验证：两笔充值，最新在前
    body = _get_tx(client, token)
    assert body["total"] == 2
    assert body["page"] == 1 and body["page_size"] == 10
    first = body["items"][0]
    assert first["type"] == 0
    assert Decimal(first["amount"]) == Decimal("0.01")
    assert first["related_id"] is None  # 充值流水不关联订单
    assert Decimal(body["items"][1]["amount"]) == Decimal("12.5")


def test_recharge_non_positive_amount_rejected(client: TestClient) -> None:
    """充值 0 / 负数：非正金额被请求校验拒绝（422），余额与流水不变。"""
    register_user(client, "alice")
    token = login_user(client, "alice")

    for amount in ("0", "0.00", "-1", "-0.01"):
        resp = client.post(
            "/api/v1/users/me/recharge", headers=bearer_headers(token), json={"amount": amount}
        )
        assert resp.status_code == 422, amount

    assert _get_tx(client, token)["total"] == 0
    resp = client.get("/api/v1/auth/profile", headers=bearer_headers(token))
    assert Decimal(resp.json()["balance"]) == 0


def test_recharge_three_decimal_places_rejected(client: TestClient) -> None:
    """充值金额最多两位小数：三位小数（如 1.234）返回 422。"""
    register_user(client, "alice")
    token = login_user(client, "alice")

    resp = client.post(
        "/api/v1/users/me/recharge", headers=bearer_headers(token), json={"amount": "1.234"}
    )
    assert resp.status_code == 422


def test_recharge_overflow_returns_400(client: TestClient) -> None:
    """余额累加超出 DECIMAL(10,2) 量程：单笔合法但合计溢出返回 400。"""
    register_user(client, "alice")
    token = login_user(client, "alice")

    # 单笔上限 99999999.99 恰好能入账
    resp = client.post(
        "/api/v1/users/me/recharge",
        headers=bearer_headers(token),
        json={"amount": "99999999.99"},
    )
    assert resp.status_code == 200

    # 再充任意正金额都会把余额顶出量程
    resp = client.post(
        "/api/v1/users/me/recharge", headers=bearer_headers(token), json={"amount": "0.01"}
    )
    assert resp.status_code == 400
    assert resp.json()["detail"] == "充值金额过大"


def test_balance_check_constraint_enforced(client: TestClient) -> None:
    """余额 CHECK (balance >= 0)：绕过应用直接把余额改成负数被数据库拒绝。"""
    body = register_user(client, "alice")
    uid = body["user_id"]

    with pytest.raises(asyncpg.exceptions.CheckViolationError):
        _db_execute("UPDATE users SET balance = -1 WHERE user_id = $1", uid)

    balance = _db_fetch("SELECT balance FROM users WHERE user_id = $1", uid)[0]["balance"]
    assert balance == 0


def test_transaction_sign_check_constraint_enforced(client: TestClient) -> None:
    """流水符号约束（充值为正、消费为零或负）：符号错配的直插被数据库拒绝。"""
    body = register_user(client, "alice")
    uid = body["user_id"]
    when = datetime(2026, 1, 1, 10, 0, 0)

    # 充值流水配负金额
    with pytest.raises(asyncpg.exceptions.CheckViolationError):
        _db_execute(
            "INSERT INTO transactions (user_id, type, amount, create_time)"
            " VALUES ($1, 0, $2, $3)",
            uid,
            Decimal("-1"),
            when,
        )
    # 消费流水配正金额
    with pytest.raises(asyncpg.exceptions.CheckViolationError):
        _db_execute(
            "INSERT INTO transactions (user_id, type, amount, create_time)"
            " VALUES ($1, 1, $2, $3)",
            uid,
            Decimal("1"),
            when,
        )
    # 0 元消费流水合法：免费窗口的结算会用到
    _db_execute(
        "INSERT INTO transactions (user_id, type, amount, create_time) VALUES ($1, 1, $2, $3)",
        uid,
        Decimal("0"),
        when,
    )


# ============================================================
# 交易流水：排序 / 分页 / 筛选
# ============================================================
def _insert_tx(uid: int, type_: int, amount: str, create_time: datetime) -> int:
    """SQL 直插一条流水，返回 transaction_id（便于验证 id 兜底排序）。"""
    return _db_fetch(
        "INSERT INTO transactions (user_id, type, amount, create_time) "
        "VALUES ($1, $2, $3, $4) RETURNING transaction_id",
        uid,
        type_,
        Decimal(amount),
        create_time,
    )[0]["transaction_id"]


def test_transactions_desc_order_and_pagination(client: TestClient) -> None:
    """流水按 create_time 倒序（同刻按 id 倒序兜底）分页，且只含自己的流水。"""
    alice = register_user(client, "alice")
    alice_token = login_user(client, "alice")

    t1 = _insert_tx(alice["user_id"], 0, "100.00", datetime(2026, 1, 1, 10, 0, 0))
    t2 = _insert_tx(alice["user_id"], 1, "-3.50", datetime(2026, 1, 2, 10, 0, 0))
    t3 = _insert_tx(alice["user_id"], 0, "20.00", datetime(2026, 1, 3, 10, 0, 0))
    # 与 t3 同一时刻插入：id 更大的 t4 应排在 t3 之前
    t4 = _insert_tx(alice["user_id"], 0, "5.00", datetime(2026, 1, 3, 10, 0, 0))
    # 另一用户的数据不进入 alice 的列表
    bob = register_user(client, "bob")
    _insert_tx(bob["user_id"], 0, "999.00", datetime(2026, 1, 4, 10, 0, 0))

    page1 = _get_tx(client, alice_token, {"page": 1, "page_size": 2})
    assert page1["total"] == 4
    assert [item["transaction_id"] for item in page1["items"]] == [t4, t3]
    assert page1["items"][0]["type"] == 0
    assert Decimal(page1["items"][0]["amount"]) == Decimal("5.00")

    page2 = _get_tx(client, alice_token, {"page": 2, "page_size": 2})
    assert page2["total"] == 4
    assert [item["transaction_id"] for item in page2["items"]] == [t2, t1]

    # 翻过界：返回空页但 total 仍准确
    page3 = _get_tx(client, alice_token, {"page": 3, "page_size": 2})
    assert page3["items"] == []
    assert page3["total"] == 4

    # bob 只看到自己那笔
    bob_token = login_user(client, "bob")
    bob_page = _get_tx(client, bob_token)
    assert bob_page["total"] == 1
    assert Decimal(bob_page["items"][0]["amount"]) == Decimal("999.00")


def test_transactions_filter_by_date_range(client: TestClient) -> None:
    """日期区间筛选：区间按 naive UTC 理解，含 end_date 当天。"""
    alice = register_user(client, "alice")
    alice_token = login_user(client, "alice")
    uid = alice["user_id"]

    _insert_tx(uid, 0, "1.00", datetime(2026, 1, 1, 23, 59, 59))
    _insert_tx(uid, 0, "2.00", datetime(2026, 1, 2, 0, 0, 0))
    _insert_tx(uid, 1, "-3.00", datetime(2026, 1, 2, 12, 0, 0))
    _insert_tx(uid, 0, "4.00", datetime(2026, 1, 3, 0, 0, 1))

    # 闭区间 [1-02, 1-02]：恰好框住 1-2 当天两条
    body = _get_tx(
        client, alice_token, {"start_date": "2026-01-02", "end_date": "2026-01-02"}
    )
    assert body["total"] == 2
    assert {Decimal(i["amount"]) for i in body["items"]} == {Decimal("2.00"), Decimal("-3.00")}

    # 只给 start_date：从当天零点（含）起
    body = _get_tx(client, alice_token, {"start_date": "2026-01-02"})
    assert body["total"] == 3

    # 只给 end_date：到当天末尾（含）为止
    body = _get_tx(client, alice_token, {"end_date": "2026-01-01"})
    assert body["total"] == 1
    assert Decimal(body["items"][0]["amount"]) == Decimal("1.00")

    # 空区间：无匹配
    body = _get_tx(
        client, alice_token, {"start_date": "2027-01-01", "end_date": "2027-12-31"}
    )
    assert body["total"] == 0 and body["items"] == []


def test_transactions_filter_by_type(client: TestClient) -> None:
    """类型筛选：type=0 只看充值、type=1 只看消费。"""
    alice = register_user(client, "alice")
    alice_token = login_user(client, "alice")
    uid = alice["user_id"]

    _insert_tx(uid, 0, "50.00", datetime(2026, 1, 1, 10, 0, 0))
    _insert_tx(uid, 1, "-2.00", datetime(2026, 1, 2, 10, 0, 0))
    _insert_tx(uid, 0, "30.00", datetime(2026, 1, 3, 10, 0, 0))
    _insert_tx(uid, 1, "-4.00", datetime(2026, 1, 4, 10, 0, 0))

    body = _get_tx(client, alice_token, {"type": 0})
    assert body["total"] == 2
    assert {Decimal(i["amount"]) for i in body["items"]} == {Decimal("50.00"), Decimal("30.00")}

    body = _get_tx(client, alice_token, {"type": 1})
    assert body["total"] == 2
    assert {Decimal(i["amount"]) for i in body["items"]} == {Decimal("-2.00"), Decimal("-4.00")}

    # 类型与日期区间可叠加
    body = _get_tx(
        client,
        alice_token,
        {"type": 1, "start_date": "2026-01-03", "end_date": "2026-01-04"},
    )
    assert body["total"] == 1
    assert Decimal(body["items"][0]["amount"]) == Decimal("-4.00")


def test_transactions_invalid_page_and_type_rejected(client: TestClient) -> None:
    """分页与类型参数越界（page<1、page_size>100、type 非法）返回 422。"""
    register_user(client, "alice")
    token = login_user(client, "alice")

    for params in (
        {"page": 0},
        {"page": -1},
        {"page_size": 0},
        {"page_size": 101},
        {"type": 2},
        {"type": -1},
    ):
        resp = client.get(
            "/api/v1/users/me/transactions", headers=bearer_headers(token), params=params
        )
        assert resp.status_code == 422, params


# ============================================================
# 登录态
# ============================================================
def test_user_endpoints_requirelogin_user(client: TestClient) -> None:
    """未登录访问充值与流水接口返回 401。"""
    resp = client.post("/api/v1/users/me/recharge", json={"amount": "10"})
    assert resp.status_code == 401

    resp = client.get("/api/v1/users/me/transactions")
    assert resp.status_code == 401
