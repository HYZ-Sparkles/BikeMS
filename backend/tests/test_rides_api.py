"""附近检索 / 开锁 / 轨迹上报接缝测试（工单 05）。

坐标均为 GCJ-02 度；中心点取上海市区，距离按「每度纬度约 111320 米、
每度经度按圆心纬度 cos 收缩」估算（与 nearby_bikes 的 bounding box 同口径）。
"""

import json
import re
from datetime import datetime
from decimal import Decimal

import asyncpg
import pytest
from fastapi.testclient import TestClient

from helpers import bearer_headers, db_execute, db_fetch, login_user, register_user

_CENTER_X, _CENTER_Y = 121.481, 31.236
_M_PER_DEG_LAT = 111320.0
# 圆心纬度的经度收缩系数（cos(31.236°) ≈ 0.855）
_M_PER_DEG_LON = 95200.0

# 触发器名（唯一索引兜底用例要按名禁用/恢复）
_UNLOCK_TRIGGER = "trg_orders_before_insert"


def _setup_user(
    client: TestClient, username: str = "alice", balance: str = "10.00", credit: int = 100
) -> tuple[int, str]:
    """注册 + 登录 + 直连调余额/信用分，返回 (user_id, token)。"""
    body = register_user(client, username)
    uid = body["user_id"]
    db_execute(
        "UPDATE users SET balance = $2, credit = $3 WHERE user_id = $1",
        uid,
        Decimal(balance),
        credit,
    )
    token = login_user(client, username)
    return uid, token


def _insert_bike(status: int = 0, x: float | None = _CENTER_X, y: float | None = _CENTER_Y) -> int:
    """直插一辆车，返回 bike_id（默认正常车、停在中心点）。"""
    return db_fetch(
        "INSERT INTO bikes (status, current_x, current_y, total_rides, created_at)"
        " VALUES ($1, $2, $3, 0, $4) RETURNING bike_id",
        status,
        x,
        y,
        datetime(2026, 1, 1),
    )[0]["bike_id"]


def _nearby(client: TestClient, token: str, radius_m: int | None = None) -> list[dict]:
    """以中心点为圆心检索附近车辆，返回响应列表。"""
    params: dict = {"x": _CENTER_X, "y": _CENTER_Y}
    if radius_m is not None:
        params["radius_m"] = radius_m
    resp = client.get("/api/v1/bikes/nearby", headers=bearer_headers(token), params=params)
    assert resp.status_code == 200
    return resp.json()


def _unlock(
    client: TestClient, token: str, bike_id: int, x: float = _CENTER_X, y: float = _CENTER_Y
):
    """对指定车辆发起开锁。"""
    return client.post(
        "/api/v1/orders/unlock",
        headers=bearer_headers(token),
        json={"bike_id": bike_id, "x": x, "y": y},
    )


def _insert_inprogress_order(uid: int, bike_id: int, status: int = 0) -> int:
    """直插一条订单（造「已有进行中 / 异常订单」前置条件用），返回 order_id。"""
    return db_fetch(
        "INSERT INTO orders (user_id, bike_id, status, start_time, start_location_x,"
        " start_location_y) VALUES ($1, $2, $3, $4, 121.5, 31.3) RETURNING order_id",
        uid,
        bike_id,
        status,
        datetime(2026, 1, 1),
    )[0]["order_id"]


# ============================================================
# 附近检索
# ============================================================
def test_nearby_only_returns_normal_bikes_sorted_by_distance(client: TestClient) -> None:
    """只返回正常车（骑行中/故障/报废/无坐标一律不出现），按距离升序。"""
    _, token = _setup_user(client)
    far = _insert_bike(0, _CENTER_X, _CENTER_Y + 0.005)  # 北 ~557 m
    near = _insert_bike(0, _CENTER_X + 0.001, _CENTER_Y)  # 东 ~95 m
    _insert_bike(1, _CENTER_X + 0.0005, _CENTER_Y)  # 骑行中
    _insert_bike(2, _CENTER_X + 0.0005, _CENTER_Y)  # 故障
    _insert_bike(3, _CENTER_X + 0.0005, _CENTER_Y)  # 报废
    db_fetch(
        "INSERT INTO bikes (status, current_x, current_y, total_rides, created_at)"
        " VALUES (0, NULL, NULL, 0, $1)",  # 正常但坐标为空
        datetime(2026, 1, 1),
    )

    items = _nearby(client, token)
    assert [b["bike_id"] for b in items] == [near, far]
    assert items[0]["distance_m"] <= items[1]["distance_m"]
    assert items[0]["x"] == pytest.approx(_CENTER_X + 0.001)
    assert items[0]["y"] == pytest.approx(_CENTER_Y)
    assert items[0]["total_rides"] == 0


def test_nearby_excludes_out_of_radius(client: TestClient) -> None:
    """半径外不返回；半径可调——放大到 5000 后圈外车进入结果。"""
    _, token = _setup_user(client)
    inside = _insert_bike(0, _CENTER_X, _CENTER_Y + 0.005)  # ~557 m
    outer = _insert_bike(0, _CENTER_X, _CENTER_Y + 0.04)  # ~4.45 km

    assert [b["bike_id"] for b in _nearby(client, token, radius_m=1000)] == [inside]
    assert [b["bike_id"] for b in _nearby(client, token, radius_m=5000)] == [inside, outer]


def test_nearby_caps_results_at_50(client: TestClient) -> None:
    """批量 55 辆近距车：最多返回 50 辆（按距离截断）。"""
    _, token = _setup_user(client)
    for i in range(55):
        _insert_bike(0, _CENTER_X, _CENTER_Y + i * 1e-6)  # 间距 ~0.11 m，全在圈内

    items = _nearby(client, token, radius_m=1000)
    assert len(items) == 50
    distances = [b["distance_m"] for b in items]
    assert distances == sorted(distances)


def test_nearby_radius_clamped_to_bounds(client: TestClient) -> None:
    """radius_m 越界钳制到 100~5000：50 当 100、99999 当 5000。"""
    _, token = _setup_user(client)
    bike = _insert_bike(0, _CENTER_X, _CENTER_Y + 0.003)  # ~334 m

    # 50 钳到 100 → 仍圈外；100 本身也圈外
    assert _nearby(client, token, radius_m=50) == []
    assert _nearby(client, token, radius_m=100) == []
    # 99999 钳到 5000 → 圈内；与显式 5000 结果一致
    assert [b["bike_id"] for b in _nearby(client, token, radius_m=99999)] == [bike]
    assert [b["bike_id"] for b in _nearby(client, token, radius_m=5000)] == [bike]


# ============================================================
# 车辆详情
# ============================================================
def test_bike_detail_returns_public_fields(client: TestClient) -> None:
    """详情返回车辆公开字段（状态/位置/总次数/最后维护/录入时间）。"""
    _, token = _setup_user(client)
    bike_id = db_fetch(
        "INSERT INTO bikes (status, current_x, current_y, total_rides, last_maintenance,"
        " created_at) VALUES (2, 121.5, 31.3, 7, $1, $2) RETURNING bike_id",
        datetime(2026, 2, 1, 8, 30, 0),
        datetime(2026, 1, 1),
    )[0]["bike_id"]

    resp = client.get(f"/api/v1/bikes/{bike_id}", headers=bearer_headers(token))
    assert resp.status_code == 200
    body = resp.json()
    assert body["bike_id"] == bike_id
    assert body["status"] == 2
    assert body["current_x"] == pytest.approx(121.5)
    assert body["current_y"] == pytest.approx(31.3)
    assert body["total_rides"] == 7
    assert body["last_maintenance"] == "2026-02-01T08:30:00"
    assert body["created_at"] == "2026-01-01T00:00:00"


def test_bike_detail_404_for_missing_bike(client: TestClient) -> None:
    """车辆不存在返回 404。"""
    _, token = _setup_user(client)
    resp = client.get("/api/v1/bikes/999999", headers=bearer_headers(token))
    assert resp.status_code == 404


# ============================================================
# 开锁：五项校验（各自触发、文案精确）
# ============================================================
def test_unlock_rejects_when_user_has_inprogress_order(client: TestClient) -> None:
    """校验 1：已有进行中订单（直插一单进行中，再开锁被拒）。"""
    uid, token = _setup_user(client)
    occupied = _insert_bike()
    another = _insert_bike()
    _insert_inprogress_order(uid, occupied, status=0)

    resp = _unlock(client, token, another)
    assert resp.status_code == 400
    assert resp.json()["detail"] == "已有进行中订单，请先结束当前骑行"


def test_unlock_rejects_when_user_has_abnormal_order(client: TestClient) -> None:
    """校验 2：存在未结清异常订单（status=2）。"""
    uid, token = _setup_user(client)
    bike = _insert_bike()
    _insert_inprogress_order(uid, bike, status=2)

    resp = _unlock(client, token, _insert_bike())
    assert resp.status_code == 400
    assert resp.json()["detail"] == "存在未结清的异常订单，请先结算"


def test_unlock_rejects_insufficient_credit(client: TestClient) -> None:
    """校验 3：信用分 < 60；且信用分校验先于余额校验。"""
    _, token = _setup_user(client, balance="0.00", credit=59)
    _insert_bike()

    resp = _unlock(client, token, _insert_bike())
    assert resp.status_code == 400
    assert resp.json()["detail"] == "信用分不足，暂时无法骑行"


def test_unlock_rejects_insufficient_balance(client: TestClient) -> None:
    """校验 4：余额 < 1 元（0 与 0.99 都拒）。"""
    for i, balance in enumerate(("0.00", "0.99")):
        _, token = _setup_user(client, f"poor{i}", balance=balance)
        resp = _unlock(client, token, _insert_bike())
        assert resp.status_code == 400, balance
        assert resp.json()["detail"] == "余额不足 1 元，请先充值"


def test_unlock_rejects_missing_bike(client: TestClient) -> None:
    """校验 5a：车辆不存在。"""
    _, token = _setup_user(client)
    resp = _unlock(client, token, 999999)
    assert resp.status_code == 400
    assert resp.json()["detail"] == "车辆不存在"


def test_unlock_rejects_unavailable_bike(client: TestClient) -> None:
    """校验 5b：车辆非正常态（骑行中/故障/报废）一律拒绝。"""
    _, token = _setup_user(client)
    for status in (1, 2, 3):
        resp = _unlock(client, token, _insert_bike(status))
        assert resp.status_code == 400, status
        assert resp.json()["detail"] == "车辆当前不可用"


# ============================================================
# 开锁：并发兜底与成功路径
# ============================================================
def test_duplicate_unlock_same_user_rejected(client: TestClient) -> None:
    """重复开锁（同人第二单）：开锁成功后再开另一辆车，触发器拒绝。"""
    _, token = _setup_user(client)
    first = _insert_bike()
    second = _insert_bike()

    assert _unlock(client, token, first).status_code == 201
    resp = _unlock(client, token, second)
    assert resp.status_code == 400
    assert resp.json()["detail"] == "已有进行中订单，请先结束当前骑行"


def test_duplicate_unlock_same_bike_by_second_user_rejected(client: TestClient) -> None:
    """重复开锁（第二人开同车）：车已进入骑行中，触发器拒绝。"""
    _, alice_token = _setup_user(client)
    _, bob_token = _setup_user(client, "bob")
    bike = _insert_bike()

    assert _unlock(client, alice_token, bike).status_code == 201
    resp = _unlock(client, bob_token, bike)
    assert resp.status_code == 400
    assert resp.json()["detail"] == "车辆当前不可用"


def test_unique_partial_index_backstops_disabled_trigger(client: TestClient) -> None:
    """唯一索引兜底：禁用触发器后直插第二条进行中订单被 23505 拒绝（同人/同车）。"""
    alice_uid, token = _setup_user(client)
    bob_uid, _ = _setup_user(client, "bob")
    first = _insert_bike()
    second = _insert_bike()
    assert _unlock(client, token, first).status_code == 201

    try:
        db_execute(f"ALTER TABLE orders DISABLE TRIGGER {_UNLOCK_TRIGGER}")
        with pytest.raises(asyncpg.exceptions.UniqueViolationError):
            db_execute(
                "INSERT INTO orders (user_id, bike_id, status, start_time,"
                " start_location_x, start_location_y) VALUES ($1, $2, 0, $3, 121.5, 31.3)",
                alice_uid,
                second,
                datetime(2026, 1, 2),
            )
        with pytest.raises(asyncpg.exceptions.UniqueViolationError):
            db_execute(
                "INSERT INTO orders (user_id, bike_id, status, start_time,"
                " start_location_x, start_location_y) VALUES ($1, $2, 0, $3, 121.5, 31.3)",
                bob_uid,
                first,
                datetime(2026, 1, 2),
            )
    finally:
        # 必须恢复，否则污染后续用例
        db_execute(f"ALTER TABLE orders ENABLE TRIGGER {_UNLOCK_TRIGGER}")


def test_unlock_success_creates_order_and_sets_bike_riding(client: TestClient) -> None:
    """开锁成功：返回 201 + 进行中订单体；库里订单 status=0、车辆 status=1。"""
    uid, token = _setup_user(client)
    bike = _insert_bike()

    resp = _unlock(client, token, bike, x=121.501, y=31.301)
    assert resp.status_code == 201
    body = resp.json()
    assert body["bike_id"] == bike
    assert body["status"] == 0
    assert body["start_location_x"] == pytest.approx(121.501)
    assert body["start_location_y"] == pytest.approx(31.301)
    assert body["track"] is None  # 刚开锁尚无轨迹
    assert body["distance"] is None
    assert re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", body["start_time"])
    order_id = body["order_id"]

    row = db_fetch(
        "SELECT order_id, user_id, bike_id, status FROM orders WHERE order_id = $1", order_id
    )[0]
    assert row["order_id"] == order_id
    assert row["user_id"] == uid
    assert row["bike_id"] == bike
    assert row["status"] == 0
    assert db_fetch("SELECT status FROM bikes WHERE bike_id = $1", bike)[0]["status"] == 1


def test_unlock_response_body_matches_current_order(client: TestClient) -> None:
    """开锁返回体与 GET /orders/me/current 一致（同一进行中订单）。"""
    _, token = _setup_user(client)
    bike = _insert_bike()
    unlock_body = _unlock(client, token, bike).json()

    resp = client.get("/api/v1/orders/me/current", headers=bearer_headers(token))
    assert resp.status_code == 200
    assert resp.json() == unlock_body


# ============================================================
# 轨迹上报
# ============================================================
def test_track_report_appends_points_with_timestamp(client: TestClient) -> None:
    """上报追加三元组并递增点数；尾点即最新上报位置；时间为 naive UTC ISO 文本。"""
    _, token = _setup_user(client)
    order_id = _unlock(client, token, _insert_bike()).json()["order_id"]

    resp = client.post(
        f"/api/v1/orders/{order_id}/track",
        headers=bearer_headers(token),
        json={"x": 121.502, "y": 31.302},
    )
    assert resp.status_code == 200
    assert resp.json() == {"points": 1, "appended": True}

    resp = client.post(
        f"/api/v1/orders/{order_id}/track",
        headers=bearer_headers(token),
        json={"x": 121.503, "y": 31.303},
    )
    assert resp.status_code == 200
    assert resp.json() == {"points": 2, "appended": True}

    # asyncpg 直连取 jsonb 得到文本，需反序列化
    track = json.loads(db_fetch("SELECT track FROM orders WHERE order_id = $1", order_id)[0]["track"])
    assert len(track) == 2
    assert track[0][0] == pytest.approx(121.502)
    assert track[0][1] == pytest.approx(31.302)
    assert track[1][:2] == [pytest.approx(121.503), pytest.approx(31.303)]
    # 服务端时间格式：naive UTC 的 %Y-%m-%dT%H:%M:%S
    assert re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$", track[1][2])
    # 尾点即实时位置
    assert track[-1][0] == pytest.approx(121.503)


def test_track_report_forbidden_for_other_user(client: TestClient) -> None:
    """非本人订单上报轨迹返回 403。"""
    _, alice_token = _setup_user(client)
    _, bob_token = _setup_user(client, "bob")
    order_id = _unlock(client, alice_token, _insert_bike()).json()["order_id"]

    resp = client.post(
        f"/api/v1/orders/{order_id}/track",
        headers=bearer_headers(bob_token),
        json={"x": 121.5, "y": 31.3},
    )
    assert resp.status_code == 403


def test_track_report_404_for_missing_order(client: TestClient) -> None:
    """订单不存在返回 404。"""
    _, token = _setup_user(client)
    resp = client.post(
        "/api/v1/orders/999999/track", headers=bearer_headers(token), json={"x": 121.5, "y": 31.3}
    )
    assert resp.status_code == 404


def test_track_report_conflict_when_not_inprogress(client: TestClient) -> None:
    """订单非进行中（直改已完成）再上报返回 409。"""
    _, token = _setup_user(client)
    order_id = _unlock(client, token, _insert_bike()).json()["order_id"]
    db_execute("UPDATE orders SET status = 1 WHERE order_id = $1", order_id)

    resp = client.post(
        f"/api/v1/orders/{order_id}/track",
        headers=bearer_headers(token),
        json={"x": 121.5, "y": 31.3},
    )
    assert resp.status_code == 409


def test_track_report_stops_at_2000_points(client: TestClient) -> None:
    """2000 点上限：先灌满 2000 点再上报，点数不增、appended=False。"""
    _, token = _setup_user(client)
    order_id = _unlock(client, token, _insert_bike()).json()["order_id"]
    full_track = json.dumps([[121.5, 31.3, "2026-01-01T00:00:00"]] * 2000)
    db_execute("UPDATE orders SET track = $2::jsonb WHERE order_id = $1", order_id, full_track)

    resp = client.post(
        f"/api/v1/orders/{order_id}/track",
        headers=bearer_headers(token),
        json={"x": 121.506, "y": 31.306},
    )
    assert resp.status_code == 200
    assert resp.json() == {"points": 2000, "appended": False}

    track = json.loads(db_fetch("SELECT track FROM orders WHERE order_id = $1", order_id)[0]["track"])
    assert len(track) == 2000
    assert track[-1][0] == pytest.approx(121.5)  # 尾点仍是灌入的旧点


# ============================================================
# 进行中订单恢复（重进界面）
# ============================================================
def test_current_order_none_then_unlocked(client: TestClient) -> None:
    """无进行中订单返回 null；开锁后返回该订单。"""
    _, token = _setup_user(client)

    resp = client.get("/api/v1/orders/me/current", headers=bearer_headers(token))
    assert resp.status_code == 200
    assert resp.json() is None

    bike = _insert_bike()
    unlock_body = _unlock(client, token, bike).json()
    resp = client.get("/api/v1/orders/me/current", headers=bearer_headers(token))
    assert resp.status_code == 200
    body = resp.json()
    assert body["order_id"] == unlock_body["order_id"]
    assert body["bike_id"] == bike
    assert body["status"] == 0


# ============================================================
# 登录态
# ============================================================
def test_ride_endpoints_require_login(client: TestClient) -> None:
    """未登录访问检索/详情/开锁/进行中订单/轨迹上报一律 401。"""
    assert client.get("/api/v1/bikes/nearby", params={"x": 121.5, "y": 31.3}).status_code == 401
    assert client.get("/api/v1/bikes/1").status_code == 401
    assert (
        client.post("/api/v1/orders/unlock", json={"bike_id": 1, "x": 121.5, "y": 31.3}).status_code
        == 401
    )
    assert client.get("/api/v1/orders/me/current").status_code == 401
    assert (
        client.post("/api/v1/orders/1/track", json={"x": 121.5, "y": 31.3}).status_code == 401
    )
