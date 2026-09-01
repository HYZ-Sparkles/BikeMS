"""管理后台接缝测试：用户骑行统计 / 车辆使用频率 / 任意用户流水查询（工单 13）。

统计口径对账基准直接由基表（orders / transactions）聚合得出，与视图互为印证。
"""

from datetime import datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from helpers import bearer_headers, db_execute, db_fetch, db_fetchval, login_user, register_user

_ADMIN = "boss"  # 每测统一的管理员用户名（注册后直连升 role=1）

# 造数须过开锁触发器（sql/triggers.sql：余额 >= 1、车辆正常、无进行中/未结清异常订单），
# 统计测试只关心聚合口径，先给下单用户充值余额再插订单
_SEED_BALANCE = "100.00"


def _fund(uid: int) -> None:
    """直连给用户充值余额（绕过 recharge 存储过程，仅为过开锁校验）。"""
    db_execute("UPDATE users SET balance = $2 WHERE user_id = $1", uid, Decimal(_SEED_BALANCE))


def _make_admin(client: TestClient) -> str:
    """注册普通用户后 db_execute 升 role=1 再登录，返回管理员 token（工单固定套路）。"""
    register_user(client, _ADMIN)
    db_execute("UPDATE users SET role = 1 WHERE username = $1", _ADMIN)
    return login_user(client, _ADMIN)


def _get_user_stats(client: TestClient, token: str, params: dict | None = None) -> dict:
    resp = client.get(
        "/api/v1/admin/stats/users", headers=bearer_headers(token), params=params or {}
    )
    assert resp.status_code == 200
    return resp.json()


def _get_bike_stats(client: TestClient, token: str, params: dict | None = None) -> dict:
    resp = client.get(
        "/api/v1/admin/stats/bikes", headers=bearer_headers(token), params=params or {}
    )
    assert resp.status_code == 200
    return resp.json()


def _get_user_tx(client: TestClient, token: str, uid: int, params: dict | None = None) -> dict:
    resp = client.get(
        f"/api/v1/admin/users/{uid}/transactions",
        headers=bearer_headers(token),
        params=params or {},
    )
    assert resp.status_code == 200
    return resp.json()


def _insert_bike(
    status: int = 0,
    total_rides: int = 0,
    last_maintenance: datetime | None = None,
) -> int:
    """直插一辆车并返回 bike_id（created_at 非空，给固定时刻）。"""
    return db_fetch(
        "INSERT INTO bikes (status, current_x, current_y, total_rides,"
        " last_maintenance, created_at)"
        " VALUES ($1, 121.5, 31.2, $2, $3, $4) RETURNING bike_id",
        status,
        total_rides,
        last_maintenance,
        datetime(2026, 1, 1, 0, 0, 0),
    )[0]["bike_id"]


def _insert_order(
    uid: int,
    bike_id: int,
    status: int,
    start: datetime,
    end: datetime | None = None,
    distance: int | None = None,
) -> int:
    """直插一笔订单（起终点坐标固定，只关心状态/时间/距离对统计的影响）。"""
    return db_fetch(
        "INSERT INTO orders (user_id, bike_id, status, start_time,"
        " start_location_x, start_location_y, end_time, distance)"
        " VALUES ($1, $2, $3, $4, 121.5, 31.2, $5, $6) RETURNING order_id",
        uid,
        bike_id,
        status,
        start,
        end,
        distance,
    )[0]["order_id"]


def _insert_tx(
    uid: int, type_: int, amount: str, create_time: datetime, related_id: int | None = None
) -> int:
    """直插一条流水并返回 transaction_id。"""
    return db_fetch(
        "INSERT INTO transactions (user_id, type, amount, related_id, create_time)"
        " VALUES ($1, $2, $3, $4, $5) RETURNING transaction_id",
        uid,
        type_,
        Decimal(amount),
        related_id,
        create_time,
    )[0]["transaction_id"]


# ============================================================
# 用户骑行统计：指标正确性
# ============================================================
def test_user_stats_match_base_table_aggregation(client: TestClient) -> None:
    """四项指标与基表直接聚合一致；零单/零消费用户不丢行且各项为 0。

    进行中（alice）与异常待支付（dave）订单分属两用户：开锁触发器的业务规则
    本来就禁止同一用户同时持有进行中与未结清异常订单（结清前不能开新锁）。
    """
    admin_token = _make_admin(client)
    alice = register_user(client, "alice")
    register_user(client, "bob")  # 零单用户：必须出现在统计里且各项为 0
    dave = register_user(client, "dave")
    aid, did = alice["user_id"], dave["user_id"]
    _fund(aid)
    _fund(did)

    # alice：已完成×2 + 进行中（计次数不计时长）
    _insert_order(aid, _insert_bike(), 1, datetime(2026, 1, 1, 10), datetime(2026, 1, 1, 11), 1500)
    _insert_order(aid, _insert_bike(), 1, datetime(2026, 1, 2, 9), datetime(2026, 1, 2, 9, 30), 800)
    _insert_order(aid, _insert_bike(), 0, datetime(2026, 1, 3, 8))
    # dave：已完成 + 异常（已关锁待支付，计入总次数）
    _insert_order(did, _insert_bike(), 1, datetime(2026, 1, 4, 8), datetime(2026, 1, 4, 8, 20), 500)
    _insert_order(did, _insert_bike(), 2, datetime(2026, 1, 5, 8), datetime(2026, 1, 5, 8, 20), 300)

    _insert_tx(aid, 0, "100.00", datetime(2026, 1, 1, 9))  # 充值不计入总消费
    _insert_tx(aid, 1, "-3.50", datetime(2026, 1, 1, 11))
    _insert_tx(aid, 1, "-2.00", datetime(2026, 1, 2, 9, 30))
    _insert_tx(aid, 1, "0.00", datetime(2026, 1, 3, 8, 30))  # 免费窗口 0 元消费
    _insert_tx(aid, 1, "-1.25", datetime(2026, 1, 4, 8, 20))
    _insert_tx(did, 1, "-2.00", datetime(2026, 1, 5, 8, 20))  # 异常订单挂起的消费流水

    # 对账基准：不经视图、直接对基表聚合（口径独立于实现）
    agg = db_fetch(
        "SELECT COUNT(*) AS rides,"
        " COALESCE(SUM(EXTRACT(EPOCH FROM (end_time - start_time))), 0) AS dur,"
        " COALESCE(SUM(COALESCE(distance, 0)), 0) AS dist"
        " FROM orders WHERE user_id = $1",
        aid,
    )[0]
    spent = db_fetchval(
        "SELECT COALESCE(-SUM(amount), 0) FROM transactions"
        " WHERE user_id = $1 AND type = 1",
        aid,
    )

    body = _get_user_stats(client, admin_token, {"page_size": 100})
    assert body["total"] == 4  # alice + bob + dave + 管理员自己（统计面向全体用户）
    rows = {row["username"]: row for row in body["items"]}

    alice_row = rows["alice"]
    # 接口值 == 基表直聚合 == 手工预期（三方核对，防口径漂移）
    assert alice_row["total_rides"] == agg["rides"] == 3  # 进行中也计入
    assert alice_row["total_duration_sec"] == int(agg["dur"]) == 5400  # 进行中不计
    assert alice_row["total_distance_m"] == agg["dist"] == 2300  # 未结算订单按 0
    assert Decimal(alice_row["total_spent"]) == spent == Decimal("6.75")  # 含 0 元消费

    # 异常订单计入 dave 的总次数与时长，其消费流水计入总消费
    dave_row = rows["dave"]
    assert dave_row["total_rides"] == 2
    assert dave_row["total_duration_sec"] == 2400
    assert dave_row["total_distance_m"] == 800
    assert Decimal(dave_row["total_spent"]) == Decimal("2.00")

    bob_row = rows["bob"]
    assert bob_row["total_rides"] == 0
    assert bob_row["total_duration_sec"] == 0
    assert bob_row["total_distance_m"] == 0
    assert Decimal(bob_row["total_spent"]) == Decimal("0")


def _seed_sort_users(client: TestClient) -> None:
    """构造四项指标相对大小互不一致的三个用户（任何一列排序都区分得开）：
    rides:  carol(3) > alice(2) > bob(1)
    dur:    bob(3600) > carol(1200) > alice(600)
    dist:   carol(3000) > alice(1000) > bob(500)
    spent:  bob(20) > alice(5) > carol(1)
    开锁触发器约束插入顺序：carol 的进行中订单必须最后插。
    """
    alice = register_user(client, "alice")
    bob = register_user(client, "bob")
    carol = register_user(client, "carol")
    _fund(alice["user_id"])
    _fund(bob["user_id"])
    _fund(carol["user_id"])

    _insert_order(
        alice["user_id"], _insert_bike(), 1,
        datetime(2026, 1, 1, 10), datetime(2026, 1, 1, 10, 10), 1000,
    )
    _insert_order(alice["user_id"], _insert_bike(), 0, datetime(2026, 1, 2, 10))  # 进行中
    _insert_tx(alice["user_id"], 1, "-5.00", datetime(2026, 1, 1, 10, 10))

    _insert_order(
        bob["user_id"], _insert_bike(), 1,
        datetime(2026, 1, 1, 8), datetime(2026, 1, 1, 9), 500,
    )
    _insert_tx(bob["user_id"], 1, "-20.00", datetime(2026, 1, 1, 9))

    _insert_order(
        carol["user_id"], _insert_bike(), 1,
        datetime(2026, 1, 1, 8), datetime(2026, 1, 1, 8, 20), 3000,
    )
    # 0 秒已完成 + 未结算（distance NULL）：计次数，不加时长与距离
    _insert_order(
        carol["user_id"], _insert_bike(), 1, datetime(2026, 1, 3, 8), datetime(2026, 1, 3, 8), None
    )
    _insert_order(carol["user_id"], _insert_bike(), 0, datetime(2026, 1, 2, 8))  # 进行中
    _insert_tx(carol["user_id"], 1, "-1.00", datetime(2026, 1, 1, 8, 20))


# ============================================================
# 用户骑行统计：排序与搜索
# ============================================================
@pytest.mark.parametrize(
    ("order_by", "order", "expected"),
    [
        ("total_rides", "desc", ["carol", "alice", "bob", "boss"]),
        ("total_rides", "asc", ["boss", "bob", "alice", "carol"]),
        ("total_duration", "desc", ["bob", "carol", "alice", "boss"]),
        ("total_duration", "asc", ["boss", "alice", "carol", "bob"]),
        ("total_distance", "desc", ["carol", "alice", "bob", "boss"]),
        ("total_distance", "asc", ["boss", "bob", "alice", "carol"]),
        ("total_spent", "desc", ["bob", "alice", "carol", "boss"]),
        ("total_spent", "asc", ["boss", "carol", "alice", "bob"]),
    ],
)
def test_user_stats_sorting(
    client: TestClient, order_by: str, order: str, expected: list[str]
) -> None:
    """order_by 四个枚举 × asc/desc 均生效；管理员 boss 是零单兜底行。"""
    admin_token = _make_admin(client)
    _seed_sort_users(client)
    body = _get_user_stats(
        client, admin_token, {"order_by": order_by, "order": order, "page_size": 100}
    )
    assert [row["username"] for row in body["items"]] == expected


def test_user_stats_default_sort(client: TestClient) -> None:
    """缺省按 total_rides 降序（默认排序口径）。"""
    admin_token = _make_admin(client)
    _seed_sort_users(client)
    body = _get_user_stats(client, admin_token, {"page_size": 100})
    assert [row["username"] for row in body["items"]] == ["carol", "alice", "bob", "boss"]


def test_user_stats_invalid_order_params_rejected(client: TestClient) -> None:
    """order_by / order 超出枚举（含注入形态文本）一律 422，不进 SQL。"""
    admin_token = _make_admin(client)
    for params in (
        {"order_by": "total_duration_sec"},  # 视图列名不是接口枚举（映射刻意不收）
        {"order_by": "username"},
        {"order_by": "1; DROP TABLE users"},
        {"order": "DESC"},  # 仅接受小写 asc/desc
        {"order": "ascending"},
    ):
        resp = client.get(
            "/api/v1/admin/stats/users", headers=bearer_headers(admin_token), params=params
        )
        assert resp.status_code == 422, params


def test_user_stats_username_search(client: TestClient) -> None:
    """用户名模糊搜索：包含匹配、大小写不敏感、通配符按字面理解。"""
    admin_token = _make_admin(client)
    register_user(client, "alice")
    register_user(client, "bob")
    register_user(client, "carol")
    register_user(client, "a_c")  # 下划线：验证 LIKE 通配符转义

    # 包含匹配
    body = _get_user_stats(client, admin_token, {"username": "li", "page_size": 100})
    assert [row["username"] for row in body["items"]] == ["alice"]

    # ILIKE 不区分大小写（"ob" 不会误命中 boss）
    body = _get_user_stats(client, admin_token, {"username": "OB", "page_size": 100})
    assert [row["username"] for row in body["items"]] == ["bob"]

    # 未命中
    body = _get_user_stats(client, admin_token, {"username": "zzz"})
    assert body["total"] == 0 and body["items"] == []

    # '_' 按字面匹配：只命中 a_c，而不是像未转义时那样命中任意单字符
    body = _get_user_stats(client, admin_token, {"username": "_", "page_size": 100})
    assert body["total"] == 1
    assert [row["username"] for row in body["items"]] == ["a_c"]


# ============================================================
# 车辆使用频率
# ============================================================
def test_bike_stats_order_status_filter_and_pagination(client: TestClient) -> None:
    """默认 total_rides 降序（同次数 bike_id 降序兜底）；状态筛选与分页生效。"""
    admin_token = _make_admin(client)
    b1 = _insert_bike(status=1, total_rides=5)  # 骑行中
    b2 = _insert_bike(status=0, total_rides=3)
    b3 = _insert_bike(status=2, total_rides=3, last_maintenance=datetime(2026, 2, 1, 12))
    b4 = _insert_bike(status=3, total_rides=0)  # 报废僵尸车

    body = _get_bike_stats(client, admin_token, {"page_size": 10})
    assert body["total"] == 4
    assert [row["bike_id"] for row in body["items"]] == [b1, b3, b2, b4]
    # 字段完整：状态、位置、总次数、最后维护、录入时间
    assert set(body["items"][0]) == {
        "bike_id", "status", "current_x", "current_y",
        "total_rides", "last_maintenance", "created_at",
    }

    # 状态筛选：故障车带最后维护时间
    body = _get_bike_stats(client, admin_token, {"status": 2})
    assert body["total"] == 1
    assert body["items"][0]["bike_id"] == b3
    assert body["items"][0]["last_maintenance"] == "2026-02-01T12:00:00"

    body = _get_bike_stats(client, admin_token, {"status": 3})
    assert [row["bike_id"] for row in body["items"]] == [b4]

    # 状态值越界 422
    resp = client.get(
        "/api/v1/admin/stats/bikes", headers=bearer_headers(admin_token), params={"status": 9}
    )
    assert resp.status_code == 422

    # 分页：page_size=2 切两页
    page1 = _get_bike_stats(client, admin_token, {"page_size": 2})
    page2 = _get_bike_stats(client, admin_token, {"page_size": 2, "page": 2})
    assert [row["bike_id"] for row in page1["items"]] == [b1, b3]
    assert [row["bike_id"] for row in page2["items"]] == [b2, b4]
    assert page2["total"] == 4 and page2["page"] == 2


# ============================================================
# 任意用户流水查询（对账）
# ============================================================
def test_admin_can_query_any_user_transactions(client: TestClient) -> None:
    """管理员可查任意用户全量流水（含他人）：倒序 / 类型 / 日期 / 分页 / 404。"""
    admin_token = _make_admin(client)
    alice = register_user(client, "alice")
    aid = alice["user_id"]
    bob = register_user(client, "bob")
    bid = bob["user_id"]

    _fund(aid)  # alice 要下一笔已完成订单（过开锁触发器的余额校验）
    order_id = _insert_order(
        aid, _insert_bike(), 1, datetime(2026, 1, 2, 11), datetime(2026, 1, 2, 12), 1200
    )
    t1 = _insert_tx(aid, 0, "50.00", datetime(2026, 1, 1, 10))
    t2 = _insert_tx(aid, 1, "-3.50", datetime(2026, 1, 2, 12), related_id=order_id)
    t3 = _insert_tx(aid, 0, "20.00", datetime(2026, 1, 3, 9))
    t4 = _insert_tx(aid, 1, "-4.00", datetime(2026, 1, 3, 15))
    _insert_tx(bid, 0, "999.00", datetime(2026, 1, 4, 10))  # bob 的流水不得混入 alice 的结果

    # 全量：create_time 倒序，含关联订单
    body = _get_user_tx(client, admin_token, aid)
    assert body["total"] == 4
    assert [i["transaction_id"] for i in body["items"]] == [t4, t3, t2, t1]
    assert Decimal(body["items"][0]["amount"]) == Decimal("-4.00")
    assert body["items"][2]["related_id"] == order_id
    assert body["items"][3]["related_id"] is None  # 充值流水不关联订单

    # 类型筛选
    body = _get_user_tx(client, admin_token, aid, {"type": 0})
    assert body["total"] == 2
    assert {Decimal(i["amount"]) for i in body["items"]} == {Decimal("50.00"), Decimal("20.00")}

    # 日期区间：恰好框住 1-02 当天一条
    body = _get_user_tx(
        client, admin_token, aid, {"start_date": "2026-01-02", "end_date": "2026-01-02"}
    )
    assert [i["transaction_id"] for i in body["items"]] == [t2]

    # 分页
    p1 = _get_user_tx(client, admin_token, aid, {"page": 1, "page_size": 2})
    p2 = _get_user_tx(client, admin_token, aid, {"page": 2, "page_size": 2})
    assert [i["transaction_id"] for i in p1["items"]] == [t4, t3]
    assert [i["transaction_id"] for i in p2["items"]] == [t2, t1]

    # 对账场景核心：查的不是管理员自己（bob 的流水同样可达）
    body = _get_user_tx(client, admin_token, bid)
    assert body["total"] == 1
    assert Decimal(body["items"][0]["amount"]) == Decimal("999.00")

    # 目标用户不存在 → 404
    resp = client.get(
        "/api/v1/admin/users/99999/transactions", headers=bearer_headers(admin_token)
    )
    assert resp.status_code == 404
    assert resp.json()["detail"] == "用户不存在"


# ============================================================
# 权限
# ============================================================
def test_admin_endpoints_require_admin(client: TestClient) -> None:
    """三个接口：未登录 401，普通用户 403。"""
    # 未登录
    assert client.get("/api/v1/admin/stats/users").status_code == 401
    assert client.get("/api/v1/admin/stats/bikes").status_code == 401
    assert client.get("/api/v1/admin/users/1/transactions").status_code == 401

    # 普通用户（含查他人流水被拒）
    register_user(client, "alice")
    user_headers = bearer_headers(login_user(client, "alice"))
    assert client.get("/api/v1/admin/stats/users", headers=user_headers).status_code == 403
    assert client.get("/api/v1/admin/stats/bikes", headers=user_headers).status_code == 403
    assert (
        client.get("/api/v1/admin/users/1/transactions", headers=user_headers).status_code
        == 403
    )
