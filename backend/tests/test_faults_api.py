"""故障报修与信用分接缝测试（工单 08）。

闭环：关锁附带报修（免费窗口零费用、车辆立即转故障、信用分 +5 上限 200）→
我的报修记录（加分追溯依据，ADR 0001）→ 管理端待处理列表 → 修复 / 报废两个
处理出口（handle_fault 过程 + trg_faults_after_handle 触发器）。
计费时长不真实等待——直改 orders.start_time 回拨秒数模拟（同工单 06 基法）。
"""

from datetime import datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from helpers import bearer_headers, db_execute, db_fetch, db_fetchval, insert_bike, login_user, make_admin, register_user

_START_X, _START_Y = 121.5, 31.3


def _setup_user(
    client: TestClient, username: str = "alice", balance: str = "10.00"
) -> tuple[int, str]:
    """注册 + 登录 + 直连调余额，返回 (user_id, token)。"""
    body = register_user(client, username)
    uid = body["user_id"]
    db_execute(
        "UPDATE users SET balance = $2 WHERE user_id = $1", uid, Decimal(balance)
    )
    return uid, login_user(client, username)


def _unlock(
    client: TestClient, token: str, bike_id: int | None = None
) -> tuple[int, int]:
    """开一辆默认正常的车，返回 (order_id, bike_id)。"""
    if bike_id is None:
        bike_id = insert_bike(x=_START_X, y=_START_Y, created_at=datetime(2026, 1, 1))
    resp = client.post(
        "/api/v1/orders/unlock",
        headers=bearer_headers(token),
        json={"bike_id": bike_id, "x": _START_X, "y": _START_Y},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["order_id"], bike_id


def _backdate(order_id: int, seconds: int) -> None:
    """把订单 start_time 回拨 N 秒，模拟已骑时长。"""
    db_execute(
        "UPDATE orders SET start_time = start_time - make_interval(secs => $2)"
        " WHERE order_id = $1",
        order_id,
        seconds,
    )


def _lock_with_fault(
    client: TestClient,
    token: str,
    order_id: int,
    fault_type: int | None = 0,
    description: str | None = None,
):
    """关锁；fault_type 非 None 时附带报修（description 可空）。"""
    payload: dict = {"x": _START_X, "y": _START_Y}
    if fault_type is not None:
        payload["fault"] = {"fault_type": fault_type, "description": description}
    return client.post(
        f"/api/v1/orders/{order_id}/lock", headers=bearer_headers(token), json=payload
    )


def _nearby_ids(client: TestClient, token: str) -> list[int]:
    resp = client.get(
        "/api/v1/bikes/nearby",
        headers=bearer_headers(token),
        params={"x": _START_X, "y": _START_Y, "radius_m": 500},
    )
    assert resp.status_code == 200
    return [bike["bike_id"] for bike in resp.json()]


# ============================================================
# 关锁报修：车辆转故障 + 信用分奖励 + 免费窗口零费用
# ============================================================
def test_lock_with_fault_report_marks_bike_and_rewards_credit(
    client: TestClient,
) -> None:
    """免费窗口内关锁报修：零费用、记 faults、车辆立即转故障不可检索不可开锁、信用 +5。"""
    uid, token = _setup_user(client)
    order_id, bike_id = _unlock(client, token)
    _backdate(order_id, 55)  # 正常刻度免费 60 秒内

    resp = _lock_with_fault(client, token, order_id, fault_type=0, description="前刹车捏不死")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == 1
    assert Decimal(body["fee"]) == Decimal("0.00")  # 开锁即发现故障即时关锁零费用
    assert body["fault_id"] is not None

    fault = dict(db_fetch("SELECT * FROM faults WHERE fault_id = $1", body["fault_id"])[0])
    assert fault["bike_id"] == bike_id
    assert fault["user_id"] == uid
    assert fault["fault_type"] == 0
    assert fault["description"] == "前刹车捏不死"
    assert fault["status"] == 0  # 待处理
    assert fault["handled_time"] is None

    # 车辆立即转故障（结算先释放为正常，报修触发器再转故障），定格关锁终点
    bike = dict(
        db_fetch("SELECT status, current_x, current_y FROM bikes WHERE bike_id = $1", bike_id)[0]
    )
    assert bike["status"] == 2
    assert bike["current_x"] == pytest.approx(_START_X)
    assert bike["current_y"] == pytest.approx(_START_Y)

    # 报修人信用分 +5（初始 100）
    assert db_fetchval("SELECT credit FROM users WHERE user_id = $1", uid) == 105

    # 故障车不再出现在附近检索（nearby 只取正常车）
    assert bike_id not in _nearby_ids(client, token)

    # 故障车不能被他人开锁（五项校验第 5 项给具体原因）
    _, bob = _setup_user(client, "bob")
    resp = client.post(
        "/api/v1/orders/unlock",
        headers=bearer_headers(bob),
        json={"bike_id": bike_id, "x": _START_X, "y": _START_Y},
    )
    assert resp.status_code == 400
    assert resp.json()["detail"] == "车辆当前不可用"


def test_fault_reward_credit_capped_at_200(client: TestClient) -> None:
    """信用分触顶后报修仍受理（记 faults），但不再加分（上限 200）。"""
    uid, token = _setup_user(client)
    db_execute("UPDATE users SET credit = 198 WHERE user_id = $1", uid)

    order_id, _ = _unlock(client, token)
    _backdate(order_id, 55)
    assert _lock_with_fault(client, token, order_id, fault_type=1).status_code == 200
    assert db_fetchval("SELECT credit FROM users WHERE user_id = $1", uid) == 200

    # 上限后再报修：车辆照转故障、报修照记录，分文不加
    order_id2, bike_id2 = _unlock(client, token)
    _backdate(order_id2, 55)
    assert _lock_with_fault(client, token, order_id2, fault_type=3).status_code == 200
    assert db_fetchval("SELECT credit FROM users WHERE user_id = $1", uid) == 200
    assert db_fetchval("SELECT COUNT(*) FROM faults WHERE user_id = $1", uid) == 2
    assert db_fetchval("SELECT status FROM bikes WHERE bike_id = $1", bike_id2) == 2


def test_fault_report_beyond_free_window_still_charges(client: TestClient) -> None:
    """超免费窗口关锁报修：费用照常结算（报修不减免），车辆转故障、信用 +5 照发。"""
    uid, token = _setup_user(client)
    order_id, bike_id = _unlock(client, token)
    _backdate(order_id, 65)  # 超免费 1 秒 → 全程计费 1 档

    resp = _lock_with_fault(client, token, order_id, fault_type=2, description="锁扣不上")
    assert resp.status_code == 200
    assert Decimal(resp.json()["fee"]) == Decimal("1.00")
    assert Decimal(resp.json()["balance"]) == Decimal("9.00")
    assert db_fetchval("SELECT status FROM bikes WHERE bike_id = $1", bike_id) == 2
    assert db_fetchval("SELECT credit FROM users WHERE user_id = $1", uid) == 105


def test_lock_fault_payload_validation(client: TestClient) -> None:
    """报修字段校验：fault_type 越界、描述超 500 字均 422（Pydantic 先拦）。"""
    _, token = _setup_user(client)
    order_id, _ = _unlock(client, token)
    _backdate(order_id, 55)

    resp = _lock_with_fault(client, token, order_id, fault_type=4)
    assert resp.status_code == 422
    resp = _lock_with_fault(
        client, token, order_id, fault_type=0, description="坏" * 501
    )
    assert resp.status_code == 422
    # 合法边界：描述恰好 500 字可提交
    resp = _lock_with_fault(
        client, token, order_id, fault_type=0, description="坏" * 500
    )
    assert resp.status_code == 200


# ============================================================
# 我的报修记录（信用分加分的追溯依据，ADR 0001）
# ============================================================
def test_my_faults_lists_own_reports_only(client: TestClient) -> None:
    """我的报修记录：字段完整、只见自己的；与信用分加分一一对应。"""
    uid, token = _setup_user(client)
    order_id, bike_id = _unlock(client, token)
    _backdate(order_id, 55)
    assert _lock_with_fault(client, token, order_id, fault_type=2, description="锁扣不上").status_code == 200

    # 他人报修不进我的列表
    _, bob = _setup_user(client, "bob")
    oid2, _ = _unlock(client, bob)
    _backdate(oid2, 55)
    assert _lock_with_fault(client, bob, oid2, fault_type=1).status_code == 200

    resp = client.get("/api/v1/users/me/faults", headers=bearer_headers(token))
    assert resp.status_code == 200
    items = resp.json()
    assert len(items) == 1
    item = items[0]
    assert item["bike_id"] == bike_id
    assert item["fault_type"] == 2
    assert item["description"] == "锁扣不上"
    assert item["status"] == 0
    assert item["handled_time"] is None
    assert item["create_time"] is not None

    # 一一对应：报修条数 × 5 = 信用分超出初始 100 的部分
    credit = db_fetchval("SELECT credit FROM users WHERE user_id = $1", uid)
    assert (credit - 100) == 5 * len(items)


def test_my_faults_requires_login(client: TestClient) -> None:
    """未登录查我的报修记录 401。"""
    assert client.get("/api/v1/users/me/faults").status_code == 401


# ============================================================
# 管理端：待处理列表 + 修复 / 报废处理出口
# ============================================================
def _report_one_fault(client: TestClient, username: str = "alice", fault_type: int = 1, description: str | None = "胎压不足") -> tuple[int, int, int, str]:
    """造一条待处理报修，返回 (user_id, order_id, bike_id, fault_id)。"""
    uid, token = _setup_user(client, username)
    order_id, bike_id = _unlock(client, token)
    _backdate(order_id, 55)
    body = _lock_with_fault(client, token, order_id, fault_type=fault_type, description=description).json()
    return uid, order_id, bike_id, body["fault_id"]


def test_admin_pending_faults_list(client: TestClient) -> None:
    """待处理列表：详情字段一视齐全（车辆信息 / 报修人 / 类型描述 / 时间）；401 / 403 拦截。"""
    uid, order_id, bike_id, fault_id = _report_one_fault(client)

    assert client.get("/api/v1/admin/faults").status_code == 401
    _, normal = _setup_user(client, "rider")
    assert client.get("/api/v1/admin/faults", headers=bearer_headers(normal)).status_code == 403

    _, admin = make_admin(client)
    resp = client.get("/api/v1/admin/faults", headers=bearer_headers(admin))
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert len(items) == 1
    row = items[0]
    assert row["fault_id"] == fault_id
    assert row["bike_id"] == bike_id
    assert row["bike_status"] == 2
    assert row["username"] == "alice"
    assert row["fault_type"] == 1
    assert row["description"] == "胎压不足"
    assert row["create_time"] is not None


def test_admin_handle_fault_repair_restores_bike(client: TestClient) -> None:
    """修复出口：车辆恢复正常、最后维护时间更新、报修已处理、恢复附近可检索。"""
    uid, order_id, bike_id, fault_id = _report_one_fault(client)
    assert db_fetchval("SELECT last_maintenance FROM bikes WHERE bike_id = $1", bike_id) is None

    _, admin = make_admin(client)
    resp = client.post(
        f"/api/v1/admin/faults/{fault_id}/handle",
        headers=bearer_headers(admin),
        json={"action": "repair"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["fault_id"] == fault_id
    assert body["bike_id"] == bike_id
    assert body["action"] == "repair"
    assert body["bike_status"] == 0
    assert body["handled_time"] is not None

    bike = dict(
        db_fetch("SELECT status, last_maintenance FROM bikes WHERE bike_id = $1", bike_id)[0]
    )
    assert bike["status"] == 0
    assert bike["last_maintenance"] is not None  # 处理时刻写入最后维护时间
    fault = dict(db_fetch("SELECT status, handled_time FROM faults WHERE fault_id = $1", fault_id)[0])
    assert fault["status"] == 1
    assert fault["handled_time"] is not None

    # 已处理即出队；修复后的车恢复附近检索
    _, any_token = _setup_user(client, "rider")
    items = client.get("/api/v1/admin/faults", headers=bearer_headers(admin)).json()["items"]
    assert items == []
    assert bike_id in _nearby_ids(client, any_token)


def test_admin_handle_fault_scrap(client: TestClient) -> None:
    """报废出口：车辆转报废（不动维护时间）、历史订单保留、不进附近检索、报修已处理。"""
    uid, order_id, bike_id, fault_id = _report_one_fault(client)

    _, admin = make_admin(client)
    resp = client.post(
        f"/api/v1/admin/faults/{fault_id}/handle",
        headers=bearer_headers(admin),
        json={"action": "scrap"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["action"] == "scrap"
    assert body["bike_status"] == 3

    bike = dict(
        db_fetch("SELECT status, last_maintenance FROM bikes WHERE bike_id = $1", bike_id)[0]
    )
    assert bike["status"] == 3
    assert bike["last_maintenance"] is None  # 报废不是维护，不更新维护时间
    assert db_fetchval("SELECT status FROM faults WHERE fault_id = $1", fault_id) == 1

    # 历史订单保留（含本次报修对应的骑行），报废车不进附近检索
    assert db_fetchval("SELECT COUNT(*) FROM orders WHERE bike_id = $1", bike_id) == 1
    _, any_token = _setup_user(client, "rider")
    assert bike_id not in _nearby_ids(client, any_token)


def test_admin_handle_fault_prechecks(client: TestClient) -> None:
    """处理出口：404 不存在、403 非管理员、409 已处理、422 非法动作。"""
    _, admin = make_admin(client)
    resp = client.post(
        "/api/v1/admin/faults/999999/handle",
        headers=bearer_headers(admin),
        json={"action": "repair"},
    )
    assert resp.status_code == 404

    uid, order_id, bike_id, fault_id = _report_one_fault(client)
    _, normal = _setup_user(client, "rider")
    resp = client.post(
        f"/api/v1/admin/faults/{fault_id}/handle",
        headers=bearer_headers(normal),
        json={"action": "repair"},
    )
    assert resp.status_code == 403

    resp = client.post(
        f"/api/v1/admin/faults/{fault_id}/handle",
        headers=bearer_headers(admin),
        json={"action": "dispose"},
    )
    assert resp.status_code == 422

    assert (
        client.post(
            f"/api/v1/admin/faults/{fault_id}/handle",
            headers=bearer_headers(admin),
            json={"action": "repair"},
        ).status_code
        == 200
    )
    # 已处理的报修不可再处理（两个出口都关）
    for action in ("repair", "scrap"):
        resp = client.post(
            f"/api/v1/admin/faults/{fault_id}/handle",
            headers=bearer_headers(admin),
            json={"action": action},
        )
        assert resp.status_code == 409
