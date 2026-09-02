"""骑行记录与轨迹回放接缝测试（工单 09）。

覆盖三类接口：
- GET /orders/me/history：我的骑行记录（倒序 / 日期筛选 / 分页 / fee 口径）；
- GET /orders/{order_id}：订单详情（轨迹回放数据源，本人或管理员）；
- GET /admin/bikes/{bike_id}/orders：车辆骑行历史（仅管理员，含导入历史订单风格）。

时间不真实等待：列表行直插 orders（先充值过开锁触发器；同人先插已完成后插
进行中/异常——触发器禁止二者并存）；fee 断言与 calc_ride_fee 直查互证。
"""

import json
import re
from datetime import datetime
from decimal import Decimal

from fastapi.testclient import TestClient

from helpers import (
    bearer_headers,
    db_execute,
    db_fetch,
    db_fetchval,
    insert_bike,
    login_user,
    make_admin,
    register_user,
)

_START_X, _START_Y = 121.5, 31.2


def _fund(uid: int, amount: str = "100.00") -> None:
    """直连给用户充值余额（绕过 recharge 存储过程，仅为过开锁触发器校验）。"""
    db_execute("UPDATE users SET balance = $2 WHERE user_id = $1", uid, Decimal(amount))


def _insert_order(
    uid: int,
    bike_id: int,
    status: int = 1,
    start: datetime = datetime(2026, 3, 1, 10, 0, 0),
    end: datetime | None = None,
    distance: int | None = None,
    track: list | None = None,
) -> int:
    """直插一笔订单并返回 order_id（起终点坐标固定，只关心状态/时间/费用口径）。

    track 传点列表模拟运行期轨迹（[[x, y, "ts"], ...]，ADR 0003）；缺省 NULL
    即导入历史订单风格（init_db 导入口径：track 一律 NULL）。
    """
    return db_fetch(
        "INSERT INTO orders (user_id, bike_id, status, start_time,"
        " start_location_x, start_location_y, end_time, end_location_x, end_location_y,"
        " track, distance)"
        " VALUES ($1, $2, $3, $4, 121.5, 31.2, $5, $6, $7, CAST($8 AS JSONB), $9)"
        " RETURNING order_id",
        uid,
        bike_id,
        status,
        start,
        end,
        121.51 if end is not None else None,
        31.21 if end is not None else None,
        json.dumps(track) if track is not None else None,
        distance,
    )[0]["order_id"]


def _get_history(client: TestClient, token: str, params: dict | None = None) -> dict:
    resp = client.get(
        "/api/v1/orders/me/history", headers=bearer_headers(token), params=params or {}
    )
    assert resp.status_code == 200
    return resp.json()


def _get_detail(client: TestClient, token: str, order_id: int):
    return client.get(f"/api/v1/orders/{order_id}", headers=bearer_headers(token))


def _get_bike_orders(client: TestClient, token: str, bike_id: int, params: dict | None = None):
    return client.get(
        f"/api/v1/admin/bikes/{bike_id}/orders",
        headers=bearer_headers(token),
        params=params or {},
    )


def _unlock(client: TestClient, token: str, bike_id: int) -> int:
    """经真实开锁接口创建一笔进行中订单并返回 order_id。"""
    resp = client.post(
        "/api/v1/orders/unlock",
        headers=bearer_headers(token),
        json={"bike_id": bike_id, "x": _START_X, "y": _START_Y},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["order_id"]


# ============================================================
# 我的骑行记录：倒序 / 分页 / 字段
# ============================================================
def test_my_history_desc_order_pagination_and_fields(client: TestClient) -> None:
    """按 start_time 倒序（同刻按 order_id 倒序兜底）分页，只含本人订单。"""
    alice = register_user(client, "alice")
    bob = register_user(client, "bob")
    aid, bid_ = alice["user_id"], bob["user_id"]
    _fund(aid)
    _fund(bid_)
    bike = insert_bike(x=_START_X, y=_START_Y, created_at=datetime(2026, 1, 1))

    o1 = _insert_order(aid, bike, 1, datetime(2026, 3, 1, 10), datetime(2026, 3, 1, 10, 15), 1200)
    o2 = _insert_order(aid, bike, 1, datetime(2026, 3, 2, 9), datetime(2026, 3, 2, 9, 5), 500)
    o3 = _insert_order(aid, bike, 1, datetime(2026, 3, 3, 8), datetime(2026, 3, 3, 9), 3000)
    # 与 o3 同一时刻：order_id 更大者排前（倒序兜底口径）
    o4 = _insert_order(aid, bike, 1, datetime(2026, 3, 3, 8), datetime(2026, 3, 3, 8, 1), 300)
    bob_o = _insert_order(bid_, bike, 1, datetime(2026, 3, 4, 8), datetime(2026, 3, 4, 9), 4000)

    alice_token = login_user(client, "alice")
    page1 = _get_history(client, alice_token, {"page_size": 2})
    assert page1["total"] == 4
    assert page1["page"] == 1 and page1["page_size"] == 2
    assert [i["order_id"] for i in page1["items"]] == [o4, o3]

    page2 = _get_history(client, alice_token, {"page": 2, "page_size": 2})
    assert [i["order_id"] for i in page2["items"]] == [o2, o1]

    # 翻过界：空页但 total 仍准确
    page3 = _get_history(client, alice_token, {"page": 3, "page_size": 2})
    assert page3["items"] == [] and page3["total"] == 4

    # 行字段完整（列表不带轨迹）
    assert set(page1["items"][0]) == {
        "order_id", "bike_id", "status", "start_time", "end_time", "distance", "fee",
    }
    row = page1["items"][0]
    assert row["status"] == 1
    assert row["bike_id"] == bike
    assert row["start_time"] == "2026-03-03T08:00:00"
    assert row["end_time"] == "2026-03-03T08:01:00"
    assert row["distance"] == 300

    # bob 只看到自己那笔
    bob_body = _get_history(client, login_user(client, "bob"))
    assert bob_body["total"] == 1
    assert [i["order_id"] for i in bob_body["items"]] == [bob_o]


def test_my_history_date_filter(client: TestClient) -> None:
    """日期区间筛选口径与交易流水一致：naive UTC，含 end_date 当天全天。"""
    alice = register_user(client, "alice")
    uid = alice["user_id"]
    _fund(uid)
    bike = insert_bike(x=_START_X, y=_START_Y, created_at=datetime(2026, 1, 1))

    _insert_order(uid, bike, 1, datetime(2026, 3, 1, 23, 59, 59), datetime(2026, 3, 2, 0, 5), 500)
    mid1 = _insert_order(uid, bike, 1, datetime(2026, 3, 2, 0, 0, 0), datetime(2026, 3, 2, 0, 10), 600)
    mid2 = _insert_order(uid, bike, 1, datetime(2026, 3, 2, 12, 0, 0), datetime(2026, 3, 2, 12, 20), 1500)
    _insert_order(uid, bike, 1, datetime(2026, 3, 3, 0, 0, 1), datetime(2026, 3, 3, 0, 10), 500)

    token = login_user(client, "alice")
    # 闭区间 [3-02, 3-02]：恰好框住 3-2 当天两条
    body = _get_history(client, token, {"start_date": "2026-03-02", "end_date": "2026-03-02"})
    assert body["total"] == 2
    assert [i["order_id"] for i in body["items"]] == [mid2, mid1]

    # 只给 start_date：从当天零点（含）起
    assert _get_history(client, token, {"start_date": "2026-03-02"})["total"] == 3
    # 只给 end_date：到当天末尾（含）为止
    assert _get_history(client, token, {"end_date": "2026-03-01"})["total"] == 1
    # 空区间
    empty = _get_history(client, token, {"start_date": "2027-01-01", "end_date": "2027-12-31"})
    assert empty["total"] == 0 and empty["items"] == []


def test_my_history_invalid_page_rejected(client: TestClient) -> None:
    """分页参数越界（page<1、page_size>100）返回 422。"""
    register_user(client, "alice")
    token = login_user(client, "alice")
    for params in ({"page": 0}, {"page": -1}, {"page_size": 0}, {"page_size": 101}):
        resp = client.get(
            "/api/v1/orders/me/history", headers=bearer_headers(token), params=params
        )
        assert resp.status_code == 422, params


# ============================================================
# 我的骑行记录：fee 口径
# ============================================================
def test_my_history_fee_matches_calc_ride_fee(client: TestClient) -> None:
    """已结束订单 fee = calc_ride_fee(start, end)（与异常实时重算同口径）；进行中 fee=null。

    进行中与异常订单不能并存（开锁触发器），分属三个用户验证三种状态。
    """
    bike = insert_bike(x=_START_X, y=_START_Y, created_at=datetime(2026, 1, 1))

    # 已完成：900 秒恰满一个计费单位
    done = register_user(client, "done")
    _fund(done["user_id"])
    d1 = _insert_order(
        done["user_id"], bike, 1,
        datetime(2026, 3, 1, 10), datetime(2026, 3, 1, 10, 15), 1200,
    )
    # 进行中：end_time/fee 均空
    riding = register_user(client, "riding")
    _fund(riding["user_id"])
    r1 = _insert_order(riding["user_id"], bike, 0, datetime(2026, 3, 2, 10))
    # 异常待支付：已关锁但未扣款，fee 即欠费金额
    debt = register_user(client, "debt")
    _fund(debt["user_id"])
    a1 = _insert_order(
        debt["user_id"], bike, 2,
        datetime(2026, 3, 3, 10), datetime(2026, 3, 3, 10, 1, 5), 300,
    )

    done_row = _get_history(client, login_user(client, "done"))["items"][0]
    expected = db_fetchval(
        "SELECT calc_ride_fee($1, $2)",
        datetime(2026, 3, 1, 10), datetime(2026, 3, 1, 10, 15),
    )
    assert Decimal(done_row["fee"]) == expected == Decimal("1.00")
    assert done_row["order_id"] == d1

    riding_row = _get_history(client, login_user(client, "riding"))["items"][0]
    assert riding_row["order_id"] == r1
    assert riding_row["status"] == 0
    assert riding_row["end_time"] is None
    assert riding_row["fee"] is None

    debt_row = _get_history(client, login_user(client, "debt"))["items"][0]
    expected = db_fetchval(
        "SELECT calc_ride_fee($1, $2)",
        datetime(2026, 3, 3, 10), datetime(2026, 3, 3, 10, 1, 5),
    )
    assert debt_row["order_id"] == a1
    assert debt_row["status"] == 2
    assert Decimal(debt_row["fee"]) == expected == Decimal("1.00")


# ============================================================
# 订单详情（回放数据源）：轨迹结构 / 权限
# ============================================================
def test_order_detail_track_structure_and_settled_state(client: TestClient) -> None:
    """本人详情含 track 三元组与起终点坐标；结算后带终点与费用，轨迹保留。"""
    body = register_user(client, "alice")
    _fund(body["user_id"])
    token = login_user(client, "alice")
    bike_id = insert_bike(x=_START_X, y=_START_Y, created_at=datetime(2026, 1, 1))
    order_id = _unlock(client, token, bike_id)

    points = [(121.501, 31.2), (121.502, 31.201)]
    for x, y in points:
        resp = client.post(
            f"/api/v1/orders/{order_id}/track", headers=bearer_headers(token), json={"x": x, "y": y}
        )
        assert resp.status_code == 200

    resp = _get_detail(client, token, order_id)
    assert resp.status_code == 200
    detail = resp.json()
    assert detail["order_id"] == order_id
    assert detail["bike_id"] == bike_id
    assert detail["status"] == 0
    assert detail["start_location_x"] == _START_X
    assert detail["start_location_y"] == _START_Y
    assert detail["end_location_x"] is None  # 进行中无终点
    assert detail["fee"] is None
    track = detail["track"]
    assert len(track) == 2
    for (x, y), point in zip(points, track):
        assert point[0] == x
        assert point[1] == y
        assert isinstance(point[2], str)
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", point[2]), point[2]

    # 关锁结算（免费窗口内 0 元）后再看详情：终点坐标与费用出现、轨迹保留
    db_execute(
        "UPDATE orders SET start_time = start_time - make_interval(secs => 55)"
        " WHERE order_id = $1",
        order_id,
    )
    lock = client.post(
        f"/api/v1/orders/{order_id}/lock", headers=bearer_headers(token), json={"x": 121.503, "y": 31.2}
    )
    assert lock.status_code == 200

    detail = _get_detail(client, token, order_id).json()
    assert detail["status"] == 1
    assert detail["end_location_x"] == 121.503
    assert detail["end_location_y"] == 31.2
    assert detail["end_time"] is not None
    assert Decimal(detail["fee"]) == Decimal("0.00")
    assert len(detail["track"]) == 2


def test_order_detail_permissions(client: TestClient) -> None:
    """详情权限：本人 200、他人 403、管理员 200、不存在 404、未登录 401。"""
    body = register_user(client, "alice")
    _fund(body["user_id"])
    alice = login_user(client, "alice")
    order_id = _unlock(client, alice, insert_bike(x=_START_X, y=_START_Y, created_at=datetime(2026, 1, 1)))

    register_user(client, "bob")
    bob = login_user(client, "bob")
    assert _get_detail(client, bob, order_id).status_code == 403

    _, admin = make_admin(client)
    resp = _get_detail(client, admin, order_id)
    assert resp.status_code == 200
    assert resp.json()["order_id"] == order_id

    assert _get_detail(client, admin, 999999).status_code == 404
    assert _get_detail(client, alice, 999999).status_code == 404
    assert client.get(f"/api/v1/orders/{order_id}").status_code == 401


# ============================================================
# 车辆骑行历史（管理员）
# ============================================================
def test_admin_bike_orders_mixed_orders_and_pagination(client: TestClient) -> None:
    """车辆历史含导入风格订单（track=NULL）与运行期订单（有轨迹）：倒序、username、has_track。"""
    _, admin = make_admin(client)
    alice = register_user(client, "alice")
    bob = register_user(client, "bob")
    aid, bid_ = alice["user_id"], bob["user_id"]
    _fund(aid)
    _fund(bid_)
    bike = insert_bike(x=_START_X, y=_START_Y, created_at=datetime(2026, 1, 1))

    # 导入历史订单风格：track=NULL、status=1、end_time/distance 齐备
    o1 = _insert_order(aid, bike, 1, datetime(2026, 3, 1, 8), datetime(2026, 3, 1, 9), 4000)
    # bob 也骑过这辆车
    o2 = _insert_order(bid_, bike, 1, datetime(2026, 3, 2, 9), datetime(2026, 3, 2, 9, 20), 1500)
    # 运行期订单：有轨迹、进行中（触发器限制同人只能有一种未完成态，alice 最后插）
    o3 = _insert_order(
        aid, bike, 0, datetime(2026, 3, 3, 10),
        track=[[_START_X, _START_Y, "2026-03-03T10:00:00"], [121.501, 31.2, "2026-03-03T10:00:05"]],
    )

    resp = _get_bike_orders(client, admin, bike)
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 3
    assert [i["order_id"] for i in body["items"]] == [o3, o2, o1]

    # 行字段完整：谁在骑（username）+ has_track 区分回放样式（不回传 track 本体）
    assert set(body["items"][0]) == {
        "username", "order_id", "status", "start_time", "end_time", "distance", "fee", "has_track",
    }
    running, bob_row, imported = body["items"]
    assert running["username"] == "alice"
    assert running["has_track"] is True
    assert running["fee"] is None  # 进行中
    assert bob_row["username"] == "bob"
    assert bob_row["has_track"] is False
    assert Decimal(bob_row["fee"]) == Decimal("2.00")  # 1200 秒 = 2 个计费单位
    assert imported["has_track"] is False
    assert Decimal(imported["fee"]) == Decimal("4.00")  # 3600 秒 = 4 个计费单位
    assert "track" not in imported

    # 分页
    page1 = _get_bike_orders(client, admin, bike, {"page": 1, "page_size": 2}).json()
    page2 = _get_bike_orders(client, admin, bike, {"page": 2, "page_size": 2}).json()
    assert [i["order_id"] for i in page1["items"]] == [o3, o2]
    assert [i["order_id"] for i in page2["items"]] == [o1]
    assert page2["total"] == 3

    # 无订单车辆：空页
    empty = _get_bike_orders(client, admin, insert_bike(created_at=datetime(2026, 1, 1))).json()
    assert empty["total"] == 0 and empty["items"] == []


def test_admin_bike_orders_permission_and_404(client: TestClient) -> None:
    """车辆历史：仅管理员（未登录 401、普通用户 403）；车辆不存在 404。"""
    assert client.get("/api/v1/admin/bikes/1/orders").status_code == 401

    register_user(client, "alice")
    user = login_user(client, "alice")
    assert _get_bike_orders(client, user, 1).status_code == 403

    _, admin = make_admin(client)
    resp = _get_bike_orders(client, admin, 999999)
    assert resp.status_code == 404
    assert resp.json()["detail"] == "车辆不存在"


# ============================================================
# 我的骑行记录：登录态
# ============================================================
def test_history_endpoints_require_login(client: TestClient) -> None:
    """未登录访问我的骑行记录与订单详情一律 401。"""
    assert client.get("/api/v1/orders/me/history").status_code == 401
    assert client.get("/api/v1/orders/1").status_code == 401
