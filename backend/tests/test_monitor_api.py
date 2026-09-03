"""车辆监控接口测试：GET /admin/bikes/monitor（工单 12）。

独立成文件（不并入 test_admin_api.py）：按本仓库一工单一测试模块的既有粒度
（test_stats / test_admin / test_faults…），监控接口是工单 12 的独立验收面，
test_admin_api.py 已承载工单 13 的全部用例，混入会模糊归属。

骑行数据走真实开锁/轨迹上报/关锁流程造出（同一触发器与结算口径），静态车辆
直插 bikes（不触发订单链路）；断言只看 HTTP 响应（位置口径、筛选、权限）。
"""

from decimal import Decimal

from fastapi.testclient import TestClient

from helpers import (
    bearer_headers,
    db_execute,
    insert_bike,
    login_user,
    make_admin,
    register_user,
)


def _fund(uid: int) -> None:
    """直连给用户充值余额（仅为过开锁触发器的余额校验，同 test_admin_api 先例）。"""
    db_execute(
        "UPDATE users SET balance = $2 WHERE user_id = $1", uid, Decimal("100.00")
    )


def _get_monitor(client: TestClient, token: str, params: dict | None = None) -> dict:
    return client.get(
        "/api/v1/admin/bikes/monitor", headers=bearer_headers(token), params=params or {}
    )


def _monitor_ok(client: TestClient, token: str, params: dict | None = None) -> list[dict]:
    resp = _get_monitor(client, token, params)
    assert resp.status_code == 200
    return resp.json()


def _row_of(body: list[dict], bike_id: int) -> dict:
    """按 bike_id 取监控点位行（找不到即断言炸掉）。"""
    return next(row for row in body if row["bike_id"] == bike_id)


def _unlock(client: TestClient, token: str, bike_id: int, x: float, y: float) -> int:
    """经真实 API 开锁并返回订单号（车辆随即转骑行中）。"""
    resp = client.post(
        "/api/v1/orders/unlock", headers=bearer_headers(token), json={"bike_id": bike_id, "x": x, "y": y}
    )
    assert resp.status_code == 201
    return resp.json()["order_id"]


# ============================================================
# 位置口径：骑行中=轨迹尾点，关锁后定格为终点
# ============================================================
def test_riding_position_is_track_tail_then_freezes_on_lock(client: TestClient) -> None:
    """骑行中车辆位置随轨迹尾点实时移动；关锁后定格为终点并回正常态。"""
    admin_token = make_admin(client)[1]
    alice = register_user(client, "alice")
    _fund(alice["user_id"])
    alice_headers = bearer_headers(login_user(client, "alice"))
    bike = insert_bike(x=121.40, y=31.20)  # 正常车，可开锁

    # 开锁（起点 121.41, 31.21）：尚未上报轨迹时回退订单起点
    order_id = _unlock(client, login_user(client, "alice"), bike, 121.41, 31.21)
    row = _row_of(_monitor_ok(client, admin_token), bike)
    assert (row["status"], row["x"], row["y"]) == (1, 121.41, 31.21)

    # 逐点上报轨迹：监控位置 = 尾点（轮询拉到的即最新上报点）
    for x, y in ((121.42, 31.22), (121.43, 31.23)):
        resp = client.post(
            f"/api/v1/orders/{order_id}/track", headers=alice_headers, json={"x": x, "y": y}
        )
        assert resp.status_code == 200 and resp.json()["appended"]
    row = _row_of(_monitor_ok(client, admin_token), bike)
    assert (row["status"], row["x"], row["y"]) == (1, 121.43, 31.23)

    # 关锁提交终点（121.44, 31.24）：车辆即时释放定格终点，监控位置随之定格
    resp = client.post(
        f"/api/v1/orders/{order_id}/lock", headers=alice_headers, json={"x": 121.44, "y": 31.24}
    )
    assert resp.status_code == 200
    row = _row_of(_monitor_ok(client, admin_token), bike)
    assert (row["status"], row["x"], row["y"]) == (0, 121.44, 31.24)


# ============================================================
# 位置口径：非骑行状态 = 定格位置（current_x/current_y）
# ============================================================
def test_non_riding_positions_are_frozen_current_xy(client: TestClient) -> None:
    """空闲/故障/报废车位置一律取 bikes.current_x/current_y（最近一次骑行终点）。

    报废车同时出现在全量数据中（前端默认不渲染、可筛出——验收第一条的前半）。
    """
    admin_token = make_admin(client)[1]
    idle = insert_bike(status=0, x=121.50, y=31.20)
    fault = insert_bike(status=2, x=121.51, y=31.21)
    scrapped = insert_bike(status=3, x=121.52, y=31.22)

    body = _monitor_ok(client, admin_token)
    assert {row["bike_id"] for row in body} == {idle, fault, scrapped}

    idle_row = _row_of(body, idle)
    assert (idle_row["status"], idle_row["x"], idle_row["y"]) == (0, 121.50, 31.20)
    fault_row = _row_of(body, fault)
    assert (fault_row["status"], fault_row["x"], fault_row["y"]) == (2, 121.51, 31.21)
    scrapped_row = _row_of(body, scrapped)
    assert (scrapped_row["status"], scrapped_row["x"], scrapped_row["y"]) == (3, 121.52, 31.22)

    # 字段精简（监控全量响应只带 4 列，7.9 万行不掺冗余字段）
    assert set(idle_row) == {"bike_id", "status", "x", "y"}


# ============================================================
# status 筛选
# ============================================================
def test_status_filter(client: TestClient) -> None:
    """四态各可单筛（骑行中轮询走 status=1、报废可筛出）；越界 422。"""
    admin_token = make_admin(client)[1]
    b0 = insert_bike(status=0, x=121.60, y=31.20)
    # 骑行中但无进行中订单（数据不一致的兜底形态）：位置回退定格坐标，不炸
    b1 = insert_bike(status=1, x=121.61, y=31.21)
    b2 = insert_bike(status=2, x=121.62, y=31.22)
    b3 = insert_bike(status=3, x=121.63, y=31.23)

    for status_value, bike_id in ((0, b0), (1, b1), (2, b2), (3, b3)):
        body = _monitor_ok(client, admin_token, {"status": status_value})
        assert [row["bike_id"] for row in body] == [bike_id]

    # 越界状态值 422
    assert _get_monitor(client, admin_token, {"status": 4}).status_code == 422
    assert _get_monitor(client, admin_token, {"status": -1}).status_code == 422


# ============================================================
# 权限
# ============================================================
def test_monitor_requires_admin(client: TestClient) -> None:
    """未登录 401、普通用户 403、管理员 200（空库返回空列表）。"""
    assert client.get("/api/v1/admin/bikes/monitor").status_code == 401

    register_user(client, "alice")
    user_headers = bearer_headers(login_user(client, "alice"))
    resp = client.get("/api/v1/admin/bikes/monitor", headers=user_headers)
    assert resp.status_code == 403

    admin_token = make_admin(client)[1]
    body = _monitor_ok(client, admin_token)
    assert body == []  # 干净库无车辆，全量拉取返回空列表