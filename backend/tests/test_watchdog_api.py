"""自动锁车与强制结束接缝测试（工单 07）。

watchdog 是随应用 lifespan 启动的后台任务（TestClient 上下文即真实运行），
时间相关行为不靠长真等待——把刻度调成秒级（静止超时 3 秒 / 扫描间隔 1 秒：
直改 app_config 的 sim 值并开演示模式，每测由 seed 复位）后轮询测试库等触发。
计费单位调大到 60 秒使费用在等待抖动下确定：时长 > 免费 2 秒且 < 60 秒恒 1 元。

位移口径（spec）：自上一锚点累计位移 ≥ 30 米才算有效位移并重算静止计时；
锚点初值 = 开锁位置，无轨迹视为自开锁起静止。0.0005° 经度 ≈ 48 米 > 阈值。
"""

import time
from datetime import datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from helpers import (
    bearer_headers,
    db_execute,
    db_fetch,
    insert_bike,
    login_user,
    make_admin,
    register_user,
)

_START_X, _START_Y = 121.5, 31.3
_MOVE_STEP = 0.0005  # ≈48 米（≥ 30 米有效位移阈值）
_TRACK_TS_FORMAT = "%Y-%m-%dT%H:%M:%S"


def _setup_user(
    client: TestClient, username: str = "alice", balance: str = "10.00"
) -> tuple[int, str]:
    """注册 + 直连调余额 + 登录，返回 (user_id, token)。"""
    uid = register_user(client, username)["user_id"]
    db_execute(
        "UPDATE users SET balance = $2 WHERE user_id = $1", uid, Decimal(balance)
    )
    return uid, login_user(client, username)


def _set_second_scales(
    free: int = 2, unit: int = 60, timeout: int = 3, interval: int = 1
) -> None:
    """演示模式 + 秒级刻度（seed 每测复位；本函数改 sim 值并开模式）。"""
    db_execute("UPDATE app_state SET sim_mode = TRUE WHERE id = 1")
    for key, value in (
        ("free_duration", free),
        ("billing_unit", unit),
        ("stationary_timeout", timeout),
        ("watchdog_interval", interval),
    ):
        db_execute("UPDATE app_config SET sim_value = $1 WHERE key = $2", value, key)


def _unlock(client: TestClient, token: str) -> tuple[int, int]:
    """开一辆停在起点的车，返回 (order_id, bike_id)。"""
    bike_id = insert_bike(x=_START_X, y=_START_Y, created_at=datetime(2026, 1, 1))
    resp = client.post(
        "/api/v1/orders/unlock",
        headers=bearer_headers(token),
        json={"bike_id": bike_id, "x": _START_X, "y": _START_Y},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["order_id"], bike_id


def _report(client: TestClient, token: str, order_id: int, x: float, y: float) -> None:
    resp = client.post(
        f"/api/v1/orders/{order_id}/track",
        headers=bearer_headers(token),
        json={"x": x, "y": y},
    )
    assert resp.status_code == 200, resp.text


def _backdate(order_id: int, seconds: int) -> None:
    db_execute(
        "UPDATE orders SET start_time = start_time - make_interval(secs => $2)"
        " WHERE order_id = $1",
        order_id,
        seconds,
    )


def _wait_settled(order_id: int, deadline_s: float = 15.0) -> dict | None:
    """轮询测试库等订单离开进行中状态；超时返回 None（断言侧给出可读失败）。"""
    until = time.monotonic() + deadline_s
    while time.monotonic() < until:
        rows = db_fetch(
            "SELECT status, end_time, end_location_x, end_location_y, distance"
            " FROM orders WHERE order_id = $1",
            order_id,
        )
        if rows[0]["status"] != 0:
            return dict(rows[0])
        time.sleep(0.3)
    return None


def _bike_row(bike_id: int) -> dict:
    return dict(
        db_fetch(
            "SELECT status, current_x, current_y, total_rides FROM bikes"
            " WHERE bike_id = $1",
            bike_id,
        )[0]
    )


def _lock(client: TestClient, token: str, order_id: int) -> None:
    resp = client.post(
        f"/api/v1/orders/{order_id}/lock",
        headers=bearer_headers(token),
        json={"x": _START_X, "y": _START_Y},
    )
    assert resp.status_code == 200, resp.text


# ============================================================
# watchdog 自动锁车（真实后台任务触发）
# ============================================================
def test_watchdog_auto_locks_stationary_order(client: TestClient) -> None:
    """静止超过超时：自动结算、计费含等待时段、车定格尾点、total_rides +1。"""
    _set_second_scales()  # 免费 2 / 单位 60 / 静止 3 / 扫描 1
    uid, token = _setup_user(client)
    order_id, bike_id = _unlock(client, token)
    # 开锁后立刻报一个 ≈48 米外的点：这是一次有效位移，静止计时自该点重新起算
    _report(client, token, order_id, _START_X + _MOVE_STEP, _START_Y)

    order = _wait_settled(order_id)
    assert order is not None, "静止超过超时后 watchdog 未自动结算"
    assert order["status"] == 1
    # 计费到触发时刻（静止等待照常计费）：end_time 距「记录的」最后位移时刻
    # ≥ 静止超时——轨迹 ts 按秒截断，可与开锁时刻相差不足 1 秒，故对照位移
    # 时刻而非 start_time 断言
    assert order["end_time"] is not None
    moved = datetime.strptime(
        db_fetch("SELECT track->0->>2 FROM orders WHERE order_id = $1", order_id)[0][0],
        _TRACK_TS_FORMAT,
    )
    assert (order["end_time"] - moved).total_seconds() >= 3
    # 车辆定格为轨迹尾点并释放、total_rides 照常 +1（auto 结算同一过程）
    bike = _bike_row(bike_id)
    assert bike["status"] == 0
    assert bike["current_x"] == pytest.approx(_START_X + _MOVE_STEP)
    assert bike["total_rides"] == 1
    # 扣款 + 消费流水（时长 3~15 秒 > 免费 2 秒、< 单位 60 秒 → 恒 1 元）
    balance = db_fetch("SELECT balance FROM users WHERE user_id = $1", uid)[0]["balance"]
    assert balance == Decimal("9.00")
    tx = db_fetch(
        "SELECT type, amount FROM transactions WHERE related_id = $1", order_id
    )
    assert len(tx) == 1
    assert tx[0]["amount"] == Decimal("-1.00")


def test_watchdog_movement_resets_timer(client: TestClient) -> None:
    """持续位移期间不触发；停止位移后按新计时点触发。"""
    _set_second_scales()
    _, token = _setup_user(client)
    order_id, _ = _unlock(client, token)
    # 每 0.8 秒上报一个比上一锚点远 ≈48 米的点，持续约 5 秒（> 静止超时 3 秒）
    for i in range(1, 7):
        _report(client, token, order_id, _START_X + _MOVE_STEP * i, _START_Y)
        time.sleep(0.8)
    status = db_fetch("SELECT status FROM orders WHERE order_id = $1", order_id)[0][
        "status"
    ]
    assert status == 0, "位移持续发生时 watchdog 不应触发自动锁车"

    order = _wait_settled(order_id)
    assert order is not None, "停止位移超过超时后 watchdog 未自动结算"
    assert order["status"] == 1
    # 终点 = 最后一个轨迹点（累计位移 ≈48×6 米）
    assert order["end_location_x"] == pytest.approx(_START_X + _MOVE_STEP * 6)


def test_watchdog_insufficient_balance_goes_abnormal(client: TestClient) -> None:
    """自动结算余额不足：转异常待支付、不扣款、车辆照常释放。"""
    _set_second_scales()
    uid, token = _setup_user(client, balance="1.00")
    order_id, bike_id = _unlock(client, token)
    db_execute("UPDATE users SET balance = $2 WHERE user_id = $1", uid, Decimal("0.50"))
    # 不上报轨迹：无位移 → 自开锁起静止

    order = _wait_settled(order_id)
    assert order is not None
    assert order["status"] == 2
    assert order["end_time"] is not None
    # 车辆即时释放、定格起点（无轨迹 auto 结算回退起点）
    bike = _bike_row(bike_id)
    assert bike["status"] == 0
    assert bike["current_x"] == pytest.approx(_START_X)
    assert bike["total_rides"] == 1
    assert db_fetch("SELECT * FROM transactions WHERE user_id = $1", uid) == []
    # 异常订单进入横幅数据源
    resp = client.get("/api/v1/orders/me/abnormal", headers=bearer_headers(token))
    assert [item["order_id"] for item in resp.json()] == [order_id]


# ============================================================
# 管理员强制结束（与自动锁车同一结算路径）
# ============================================================
def test_force_end_settles_same_as_lock(client: TestClient) -> None:
    """强制结束走 end_ride 同一过程：结算结果与手动关锁一致（费用/状态/释放）。"""
    _, admin_token = make_admin(client)
    uid, token = _setup_user(client)
    order_id, bike_id = _unlock(client, token)
    _backdate(order_id, 65)  # 正常刻度 1 元

    resp = client.post(
        f"/api/v1/admin/orders/{order_id}/force-end",
        headers=bearer_headers(admin_token),
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["order_id"] == order_id
    assert body["status"] == 1
    assert Decimal(body["fee"]) == Decimal("1.00")
    assert Decimal(body["balance"]) == Decimal("9.00")
    order = db_fetch(
        "SELECT status, end_time FROM orders WHERE order_id = $1", order_id
    )[0]
    assert order["status"] == 1 and order["end_time"] is not None
    bike = _bike_row(bike_id)
    assert bike["status"] == 0 and bike["total_rides"] == 1


def test_force_end_prechecks(client: TestClient) -> None:
    """强制结束：404 不存在、409 非进行中、403 普通用户、401 未登录。"""
    _, admin_token = make_admin(client)
    _, token = _setup_user(client)
    order_id, _ = _unlock(client, token)

    assert (
        client.post(
            "/api/v1/admin/orders/999999/force-end", headers=bearer_headers(admin_token)
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/admin/orders/{order_id}/force-end", headers=bearer_headers(token)
        ).status_code
        == 403
    )
    assert client.post("/api/v1/admin/orders/1/force-end").status_code == 401
    # 已结束的订单不可再强制结束
    _backdate(order_id, 55)
    _lock(client, token, order_id)
    assert (
        client.post(
            f"/api/v1/admin/orders/{order_id}/force-end",
            headers=bearer_headers(admin_token),
        ).status_code
        == 409
    )


# ============================================================
# 进行中订单列表（管理后台）
# ============================================================
def test_ongoing_orders_list(client: TestClient) -> None:
    """列表字段完整（含最后位移时间）；权限：管理员 200、普通用户 403、未登录 401。"""
    _, admin_token = make_admin(client)
    _, token_a = _setup_user(client, "ridera")
    _, token_b = _setup_user(client, "riderb")
    order_a, _ = _unlock(client, token_a)
    order_b, _ = _unlock(client, token_b)
    _report(client, token_a, order_a, _START_X + _MOVE_STEP, _START_Y)

    resp = client.get(
        "/api/v1/admin/orders/ongoing", headers=bearer_headers(admin_token)
    )
    assert resp.status_code == 200, resp.text
    items = {item["order_id"]: item for item in resp.json()["items"]}
    assert set(items) == {order_a, order_b}
    row_a = items[order_a]
    assert row_a["username"] == "ridera"
    assert row_a["bike_id"] == db_fetch(
        "SELECT bike_id FROM orders WHERE order_id = $1", order_a
    )[0]["bike_id"]
    assert row_a["start_time"] is not None
    # 有位移的订单：最后位移时间 = 轨迹点时刻（naive UTC 文本，两边同格式解析比较）
    moved_ts = db_fetch("SELECT track->0->>2 FROM orders WHERE order_id = $1", order_a)[
        0
    ][0]
    assert datetime.fromisoformat(row_a["last_move_time"]) == datetime.strptime(
        moved_ts, _TRACK_TS_FORMAT
    )
    # 未上报轨迹的订单：无位移，最后位移时间回退开锁时刻
    assert datetime.fromisoformat(items[order_b]["last_move_time"]) == db_fetch(
        "SELECT start_time FROM orders WHERE order_id = $1", order_b
    )[0]["start_time"]

    assert (
        client.get(
            "/api/v1/admin/orders/ongoing", headers=bearer_headers(token_a)
        ).status_code
        == 403
    )
    assert client.get("/api/v1/admin/orders/ongoing").status_code == 401


# ============================================================
# 最近一单（骑行面板发现系统结束后的结算结果数据源）
# ============================================================
def test_my_last_order_reflects_settlement(client: TestClient) -> None:
    """/orders/me/last：已完成订单回实付金额与余额；进行中为最新订单 fee=null；无订单 null。"""
    _, token = _setup_user(client)
    assert (
        client.get("/api/v1/orders/me/last", headers=bearer_headers(token)).json() is None
    )

    order_id, _ = _unlock(client, token)
    _backdate(order_id, 65)
    _lock(client, token, order_id)

    resp = client.get("/api/v1/orders/me/last", headers=bearer_headers(token))
    body = resp.json()
    assert body["order_id"] == order_id
    assert body["status"] == 1
    assert Decimal(body["fee"]) == Decimal("1.00")  # 与实付流水一致
    assert Decimal(body["balance"]) == Decimal("9.00")
    assert body["end_time"] is not None

    # 再开一单：最近一单是进行中订单（fee 为 null），供前端区分展示
    new_order, _ = _unlock(client, token)
    body = client.get("/api/v1/orders/me/last", headers=bearer_headers(token)).json()
    assert body["order_id"] == new_order
    assert body["status"] == 0
    assert body["fee"] is None
    assert client.get("/api/v1/orders/me/last").status_code == 401
