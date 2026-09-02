"""关锁结算与异常订单接缝测试（工单 06）。

计费口径：总时长 ≤ 免费时长免费；否则从开锁起 ceil(时长 / 计费单位) × 1 元。
时长不真实等待——直改 orders.start_time 回拨秒数模拟（路由 end_time 取调用时刻，
回拨值避开边界留出请求耗时余量）；演示刻度经 /sim/toggle 全局切换，同时回归
get_config 生效路径。auto 路径（自动锁车 / 强制结束的复用接缝，工单 07）直连
SELECT * FROM end_ride(...) 验证程序化调用契约。
"""

import math
from datetime import datetime, timedelta
from decimal import Decimal

import asyncpg
import pytest
from fastapi.testclient import TestClient

from bikems.timeutil import utcnow_naive
from helpers import bearer_headers, db_execute, db_fetch, db_fetchval, insert_bike, login_user, register_user

_START_X, _START_Y = 121.5, 31.3
_EARTH_RADIUS_M = 6371000.0


def _haversine_m(x1: float, y1: float, x2: float, y2: float) -> float:
    """与结算过程同口径的球面直线距离（米），用于距离断言。"""
    lon1, lat1, lon2, lat2 = map(math.radians, (x1, y1, x2, y2))
    a = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * _EARTH_RADIUS_M * math.asin(math.sqrt(a))


def _set_balance(uid: int, balance: str) -> None:
    """直改余额（开锁校验要求 >= 1 元：欠费用例先足额开锁、再降余额模拟欠费）。"""
    db_execute(
        "UPDATE users SET balance = $2 WHERE user_id = $1", uid, Decimal(balance)
    )


def _setup_user(
    client: TestClient, username: str = "alice", balance: str = "10.00"
) -> tuple[int, str]:
    """注册 + 登录 + 直连调余额，返回 (user_id, token)。"""
    body = register_user(client, username)
    uid = body["user_id"]
    _set_balance(uid, balance)
    token = login_user(client, username)
    return uid, token


def _unlock(client: TestClient, token: str, bike_id: int | None = None) -> int:
    """开一辆默认正常的车并返回 order_id（bike_id 缺省时自插一辆停在起点）。"""
    if bike_id is None:
        bike_id = insert_bike(x=_START_X, y=_START_Y, created_at=datetime(2026, 1, 1))
    resp = client.post(
        "/api/v1/orders/unlock",
        headers=bearer_headers(token),
        json={"bike_id": bike_id, "x": _START_X, "y": _START_Y},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["order_id"]


def _backdate(order_id: int, seconds: int) -> None:
    """把订单 start_time 回拨 N 秒，模拟已骑时长（fee 按 end_time - start_time 算）。"""
    db_execute(
        "UPDATE orders SET start_time = start_time - make_interval(secs => $2)"
        " WHERE order_id = $1",
        order_id,
        seconds,
    )


def _lock(client: TestClient, token: str, order_id: int, x: float, y: float):
    """手动关锁（提交终点位置）。"""
    return client.post(
        f"/api/v1/orders/{order_id}/lock",
        headers=bearer_headers(token),
        json={"x": x, "y": y},
    )


def _settle(client: TestClient, token: str, order_id: int):
    """主动结算异常订单。"""
    return client.post(f"/api/v1/orders/{order_id}/settle", headers=bearer_headers(token))


def _order_row(order_id: int) -> dict:
    return dict(
        db_fetch(
            "SELECT status, end_time, end_location_x, end_location_y, distance"
            " FROM orders WHERE order_id = $1",
            order_id,
        )[0]
    )


def _bike_row(bike_id: int) -> dict:
    return dict(
        db_fetch(
            "SELECT status, current_x, current_y, total_rides FROM bikes WHERE bike_id = $1",
            bike_id,
        )[0]
    )


# ============================================================
# 计费规则边界（免费窗口与计费单位跳档，正常刻度 60s / 900s）
# ============================================================
def test_calc_ride_fee_free_and_unit_boundaries() -> None:
    """免费边界：恰好免费时长免费、多 1 秒计 1 档；跳档：恰满一单位 1 元、多 1 秒 2 元。"""
    t0 = datetime(2026, 1, 1, 0, 0, 0)
    cases = [
        (0, "0.00"),  # 即开即关
        (59, "0.00"),  # 免费窗口内
        (60, "0.00"),  # 恰好等于免费时长（≤ 免费）
        (61, "1.00"),  # 超免费 1 秒：全程计费，ceil(61/900)=1
        (900, "1.00"),  # 总时长恰满一个计费单位
        (901, "2.00"),  # 多 1 秒跳两档
        (1800, "2.00"),  # 恰满两个单位
        (1801, "3.00"),
    ]
    for seconds, expected in cases:
        fee = db_fetchval("SELECT calc_ride_fee($1, $2)", t0, t0 + timedelta(seconds=seconds))
        assert fee == Decimal(expected), (seconds, fee)


def test_calc_ride_fee_follows_sim_scale() -> None:
    """演示刻度（免费 5 秒 / 单位 30 秒）下同一函数同一批时长的计费跳档。"""
    db_execute("UPDATE app_state SET sim_mode = TRUE WHERE id = 1")
    t0 = datetime(2026, 1, 1, 0, 0, 0)
    cases = [(5, "0.00"), (6, "1.00"), (30, "1.00"), (31, "2.00"), (60, "2.00")]
    for seconds, expected in cases:
        fee = db_fetchval("SELECT calc_ride_fee($1, $2)", t0, t0 + timedelta(seconds=seconds))
        assert fee == Decimal(expected), (seconds, fee)


# ============================================================
# 手动关锁：正常结算
# ============================================================
def test_lock_within_free_window_zero_fee(client: TestClient) -> None:
    """免费窗口内关锁：0 元、订单已完成、记 0 元消费流水、车定格终点恢复正常。"""
    uid, token = _setup_user(client)
    bike_id = insert_bike(x=_START_X, y=_START_Y, created_at=datetime(2026, 1, 1))
    order_id = _unlock(client, token, bike_id)
    _backdate(order_id, 55)  # 正常刻度免费 60 秒内

    resp = _lock(client, token, order_id, _START_X + 0.001, _START_Y)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["order_id"] == order_id
    assert body["status"] == 1
    assert Decimal(body["fee"]) == Decimal("0.00")
    assert Decimal(body["balance"]) == Decimal("10.00")  # 未扣款
    # 无轨迹：距离按起终点直线回填（0.001° 经度 ≈ 95 米）
    assert body["distance"] == pytest.approx(95, abs=3)

    order = _order_row(order_id)
    assert order["status"] == 1
    assert order["end_time"] is not None
    assert order["end_location_x"] == pytest.approx(_START_X + 0.001)
    assert order["distance"] == pytest.approx(95, abs=3)

    # 免费骑行也记一笔 0 元消费流水（关联订单；schema 符号约束允许 0）
    tx = db_fetch(
        "SELECT type, amount, related_id FROM transactions WHERE user_id = $1", uid
    )[0]
    assert tx["type"] == 1
    assert tx["amount"] == Decimal("0.00")
    assert tx["related_id"] == order_id

    bike = _bike_row(bike_id)
    assert bike["status"] == 0
    assert bike["current_x"] == pytest.approx(_START_X + 0.001)
    assert bike["total_rides"] == 1

    # 关锁后不再有进行中订单
    resp = client.get("/api/v1/orders/me/current", headers=bearer_headers(token))
    assert resp.json() is None


def test_lock_billing_tiers_normal_scale(client: TestClient) -> None:
    """正常刻度跳档：超免费 1 档 1 元、跨两档 2 元；余额足额自动扣款。"""
    for i, (elapsed, fee) in enumerate(((65, "1.00"), (965, "2.00"))):
        uid, token = _setup_user(client, f"rider{i}")
        order_id = _unlock(client, token)
        _backdate(order_id, elapsed)

        resp = _lock(client, token, order_id, _START_X, _START_Y)
        assert resp.status_code == 200
        body = resp.json()
        assert Decimal(body["fee"]) == Decimal(fee), elapsed
        assert body["status"] == 1
        assert Decimal(body["balance"]) == Decimal("10.00") - Decimal(fee)
        assert _order_row(order_id)["status"] == 1
        tx = db_fetch(
            "SELECT amount FROM transactions WHERE related_id = $1 AND type = 1", order_id
        )
        assert len(tx) == 1
        assert tx[0]["amount"] == -Decimal(fee)


def test_lock_billing_sim_scale(client: TestClient) -> None:
    """演示刻度（免费 5 秒 / 单位 30 秒）下的关锁计费：6 秒 1 元、36 秒 2 元。"""
    _, token = _setup_user(client)
    toggle = client.post("/api/v1/sim/toggle", headers=bearer_headers(token))
    assert toggle.json()["sim_mode"] is True
    try:
        for elapsed, fee in ((6, "1.00"), (36, "2.00")):
            _, rider = _setup_user(client, f"sim{elapsed}")
            order_id = _unlock(client, rider)
            _backdate(order_id, elapsed)
            resp = _lock(client, rider, order_id, _START_X, _START_Y)
            assert resp.status_code == 200
            assert Decimal(resp.json()["fee"]) == Decimal(fee), elapsed
    finally:
        client.post("/api/v1/sim/toggle", headers=bearer_headers(token))


def test_lock_boundary_balance_exactly_fee(client: TestClient) -> None:
    """余额恰好等于费用：足额扣款成功，余额清零、订单完成。"""
    uid, token = _setup_user(client, balance="1.00")
    order_id = _unlock(client, token)
    _backdate(order_id, 65)  # 1 元

    resp = _lock(client, token, order_id, _START_X, _START_Y)
    assert resp.status_code == 200
    assert resp.json()["status"] == 1
    assert Decimal(resp.json()["balance"]) == Decimal("0.00")


def test_lock_distance_is_track_polyline_length(client: TestClient) -> None:
    """有轨迹时 distance = 起点 → 各轨迹点 → 终点的折线长度（米，四舍五入）。"""
    _, token = _setup_user(client)
    order_id = _unlock(client, token)
    # 上报两点后关锁在第三处：A→B→C→D 三段各约 0.001° 经度 ≈ 95 米
    for lon in (_START_X + 0.001, _START_X + 0.002):
        resp = client.post(
            f"/api/v1/orders/{order_id}/track",
            headers=bearer_headers(token),
            json={"x": lon, "y": _START_Y},
        )
        assert resp.status_code == 200
    _backdate(order_id, 65)

    end_x = _START_X + 0.003
    resp = _lock(client, token, order_id, end_x, _START_Y)
    assert resp.status_code == 200
    expected = (
        _haversine_m(_START_X, _START_Y, _START_X + 0.001, _START_Y)
        + _haversine_m(_START_X + 0.001, _START_Y, _START_X + 0.002, _START_Y)
        + _haversine_m(_START_X + 0.002, _START_Y, end_x, _START_Y)
    )
    assert resp.json()["distance"] == pytest.approx(expected, abs=2)


# ============================================================
# 余额不足：异常挂起与结清
# ============================================================
def test_lock_insufficient_balance_creates_abnormal(client: TestClient) -> None:
    """余额不足关锁：订单转异常、不扣款、车辆即时释放、该用户再开锁被拒。"""
    uid, token = _setup_user(client, balance="1.00")
    bike_id = insert_bike(x=_START_X, y=_START_Y, created_at=datetime(2026, 1, 1))
    order_id = _unlock(client, token, bike_id)
    _set_balance(uid, "0.50")  # 结算前降余额：模拟关锁时欠费
    _backdate(order_id, 65)  # 1 元 > 0.50

    resp = _lock(client, token, order_id, _START_X + 0.001, _START_Y)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == 2
    assert Decimal(body["fee"]) == Decimal("1.00")  # 待支付金额
    assert Decimal(body["balance"]) == Decimal("0.50")  # 未扣款

    order = _order_row(order_id)
    assert order["status"] == 2
    assert order["end_time"] is not None  # 欠费也记录终点，结清不再需要位置
    assert order["distance"] is not None
    assert db_fetch("SELECT * FROM transactions WHERE user_id = $1", uid) == []

    # 车辆即时释放：定格终点、恢复正常、total_rides 照常 +1
    bike = _bike_row(bike_id)
    assert bike["status"] == 0
    assert bike["current_x"] == pytest.approx(_START_X + 0.001)
    assert bike["total_rides"] == 1

    # 他人可立刻开走这辆车
    _, bob = _setup_user(client, "bob")
    resp = client.post(
        "/api/v1/orders/unlock",
        headers=bearer_headers(bob),
        json={"bike_id": bike_id, "x": _START_X + 0.001, "y": _START_Y},
    )
    assert resp.status_code == 201

    # 欠费用户再开锁被拒且原因正确
    resp = client.post(
        "/api/v1/orders/unlock",
        headers=bearer_headers(token),
        json={"bike_id": insert_bike(x=_START_X, y=_START_Y, created_at=datetime(2026, 1, 1)), "x": _START_X, "y": _START_Y},
    )
    assert resp.status_code == 400
    assert resp.json()["detail"] == "存在未结清的异常订单，请先结算"


def test_abnormal_list_and_settle_after_recharge(client: TestClient) -> None:
    """异常订单全流程：横幅数据源列表 → 充值 → 主动结算扣款记流水 → 恢复骑行资格。"""
    uid, token = _setup_user(client, balance="1.00")
    bike_id = insert_bike(x=_START_X, y=_START_Y, created_at=datetime(2026, 1, 1))
    order_id = _unlock(client, token, bike_id)
    _set_balance(uid, "0.50")  # 结算前降余额：模拟关锁时欠费
    _backdate(order_id, 65)
    assert _lock(client, token, order_id, _START_X, _START_Y).json()["status"] == 2

    resp = client.get("/api/v1/orders/me/abnormal", headers=bearer_headers(token))
    assert resp.status_code == 200
    items = resp.json()
    assert len(items) == 1
    assert items[0]["order_id"] == order_id
    assert items[0]["bike_id"] == bike_id
    assert Decimal(items[0]["fee"]) == Decimal("1.00")
    assert items[0]["end_time"] is not None

    # 充值后结算：扣款、记流水、订单转已完成
    recharge = client.post(
        "/api/v1/users/me/recharge", headers=bearer_headers(token), json={"amount": "10"}
    )
    assert recharge.status_code == 200
    resp = _settle(client, token, order_id)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == 1
    assert Decimal(body["fee"]) == Decimal("1.00")
    assert Decimal(body["balance"]) == Decimal("9.50")  # 0.50 + 10 - 1
    assert body["distance"] is not None

    assert _order_row(order_id)["status"] == 1
    tx = db_fetch(
        "SELECT type, amount FROM transactions WHERE related_id = $1 AND type = 1", order_id
    )
    assert len(tx) == 1
    assert tx[0]["amount"] == Decimal("-1.00")

    # 结清后横幅清空、可再次开锁、total_rides 不重复累计
    assert client.get("/api/v1/orders/me/abnormal", headers=bearer_headers(token)).json() == []
    assert _bike_row(bike_id)["total_rides"] == 1
    assert _unlock(client, token) > 0


def test_settle_insufficient_balance_rejected(client: TestClient) -> None:
    """结算时余额仍不足：400 具体原因，订单保持异常、无扣款。"""
    uid, token = _setup_user(client, balance="1.00")
    order_id = _unlock(client, token)
    _set_balance(uid, "0.50")
    _backdate(order_id, 65)
    assert _lock(client, token, order_id, _START_X, _START_Y).json()["status"] == 2

    resp = _settle(client, token, order_id)
    assert resp.status_code == 400
    assert resp.json()["detail"] == "余额不足，请先充值"
    assert _order_row(order_id)["status"] == 2
    assert db_fetch("SELECT * FROM transactions WHERE related_id = $1", order_id) == []


# ============================================================
# auto 路径（自动锁车 / 强制结束复用的程序化接缝，工单 07）
# ============================================================
def test_auto_end_ride_freezes_at_track_tail(client: TestClient) -> None:
    """auto=TRUE：终点取轨迹尾点（车辆定格尾点）、计费与扣款同手动路径。"""
    _, token = _setup_user(client)
    bike_id = insert_bike(x=_START_X, y=_START_Y, created_at=datetime(2026, 1, 1))
    order_id = _unlock(client, token, bike_id)
    tail = (_START_X + 0.002, _START_Y + 0.001)
    for lon, lat in ((_START_X + 0.001, _START_Y), tail):
        resp = client.post(
            f"/api/v1/orders/{order_id}/track",
            headers=bearer_headers(token),
            json={"x": lon, "y": lat},
        )
        assert resp.status_code == 200
    _backdate(order_id, 65)

    row = db_fetch(
        "SELECT fee, paid FROM end_ride($1, NULL, NULL, $2, TRUE)",
        order_id,
        utcnow_naive(),
    )[0]
    assert row["fee"] == Decimal("1.00")
    assert row["paid"] is True

    order = _order_row(order_id)
    assert order["status"] == 1
    assert order["end_location_x"] == pytest.approx(tail[0])
    assert order["end_location_y"] == pytest.approx(tail[1])
    bike = _bike_row(bike_id)
    assert bike["status"] == 0
    assert bike["current_x"] == pytest.approx(tail[0])
    assert bike["total_rides"] == 1


def test_auto_end_ride_without_track_falls_back_to_start(client: TestClient) -> None:
    """auto=TRUE 且无轨迹：终点回退骑行起点（车辆未移动）。"""
    _, token = _setup_user(client)
    bike_id = insert_bike(x=_START_X, y=_START_Y, created_at=datetime(2026, 1, 1))
    order_id = _unlock(client, token, bike_id)
    _backdate(order_id, 55)  # 免费窗口内

    row = db_fetch(
        "SELECT fee, paid FROM end_ride($1, NULL, NULL, $2, TRUE)",
        order_id,
        utcnow_naive(),
    )[0]
    assert row["fee"] == Decimal("0.00")

    order = _order_row(order_id)
    assert order["status"] == 1
    assert order["end_location_x"] == pytest.approx(_START_X)
    bike = _bike_row(bike_id)
    assert bike["current_x"] == pytest.approx(_START_X)
    assert bike["total_rides"] == 1


def test_auto_end_ride_insufficient_balance_abnormal(client: TestClient) -> None:
    """auto 路径余额不足：与手动一致转异常、不扣款、车辆照常释放。"""
    uid, token = _setup_user(client, balance="1.00")
    bike_id = insert_bike(x=_START_X, y=_START_Y, created_at=datetime(2026, 1, 1))
    order_id = _unlock(client, token, bike_id)
    _set_balance(uid, "0.50")
    _backdate(order_id, 65)

    row = db_fetch(
        "SELECT fee, paid FROM end_ride($1, NULL, NULL, $2, TRUE)",
        order_id,
        utcnow_naive(),
    )[0]
    assert row["fee"] == Decimal("1.00")
    assert row["paid"] is False
    assert _order_row(order_id)["status"] == 2
    assert _bike_row(bike_id)["status"] == 0
    assert db_fetch("SELECT * FROM transactions WHERE user_id = $1", uid) == []


def test_end_ride_rejects_already_settled_order(client: TestClient) -> None:
    """对已完成订单再次结算：具体原因拒绝（并发兜底；HTTP 层另有 409 预检）。"""
    _, token = _setup_user(client)
    order_id = _unlock(client, token)
    _backdate(order_id, 55)
    assert _lock(client, token, order_id, _START_X, _START_Y).status_code == 200

    with pytest.raises(asyncpg.exceptions.PostgresError, match="订单已结算"):
        db_fetch(
            "SELECT fee FROM end_ride($1, NULL, NULL, $2, TRUE)",
            order_id,
            utcnow_naive(),
        )


def test_end_ride_rejects_missing_end_time(client: TestClient) -> None:
    """防御：结算时刻 NULL 直接拒绝——GREATEST(NULL, 0)=0 会把缺失时长当免费结单。"""
    _, token = _setup_user(client)
    order_id = _unlock(client, token)
    with pytest.raises(asyncpg.exceptions.PostgresError, match="结算时刻缺失"):
        db_fetch("SELECT fee FROM end_ride($1, NULL, NULL, NULL, TRUE)", order_id)


# ============================================================
# 接口预检与登录态
# ============================================================
def test_lock_and_settle_prechecks(client: TestClient) -> None:
    """关锁 / 结算：404 不存在、403 非本人、409 状态不符（关锁非进行中、结算非异常）。"""
    _, alice = _setup_user(client)
    _, bob = _setup_user(client, "bob")
    bike_id = insert_bike(x=_START_X, y=_START_Y, created_at=datetime(2026, 1, 1))
    order_id = _unlock(client, alice, bike_id)

    assert _lock(client, alice, 999999, _START_X, _START_Y).status_code == 404
    assert _settle(client, alice, 999999).status_code == 404
    # 非本人
    assert _lock(client, bob, order_id, _START_X, _START_Y).status_code == 403
    assert _settle(client, bob, order_id).status_code == 403
    # 状态不符：进行中订单不可结算；已完成订单不可再关锁 / 结算
    assert _settle(client, alice, order_id).status_code == 409
    _backdate(order_id, 55)
    assert _lock(client, alice, order_id, _START_X, _START_Y).status_code == 200
    assert _lock(client, alice, order_id, _START_X, _START_Y).status_code == 409
    assert _settle(client, alice, order_id).status_code == 409


def test_settlement_endpoints_require_login(client: TestClient) -> None:
    """未登录访问关锁 / 结算 / 异常订单列表一律 401。"""
    assert (
        client.post("/api/v1/orders/1/lock", json={"x": 121.5, "y": 31.3}).status_code == 401
    )
    assert client.post("/api/v1/orders/1/settle").status_code == 401
    assert client.get("/api/v1/orders/me/abnormal").status_code == 401
