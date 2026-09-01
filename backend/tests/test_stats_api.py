"""统计分析接缝测试：运营总览 / 每日订单统计 / 骑行热力图（工单 11）。

口径提醒：
- 「今日」边界由服务端按 naive UTC 计算；测试造数同样用 utcnow_naive() 取
  「今天」，保证两侧一致（DB 会话时区 +08，日期一律 Python 侧算好再传）。
- 收入口径 = 消费流水（type=1，-SUM）；热力图基于起终点坐标而非轨迹。
- 直插订单会经过开锁触发器（工单 05：无进行中 / 无未结清异常 / 信用分 /
  余额 >= 1 / 车辆正常），造数顺序须与其兼容：先垫余额、先插历史单、
  进行中单最后插、插单后再改车辆终态。
"""

from datetime import datetime, time, timedelta
from decimal import Decimal

from fastapi.testclient import TestClient

from bikems.timeutil import utcnow_naive
from helpers import (
    bearer_headers,
    db_execute,
    db_fetch,
    db_fetchval,
    login_user,
    register_user,
)


def _make_admin(client: TestClient, username: str = "boss") -> tuple[int, str]:
    """真实注册流程造普通用户，直连升 role=1 后登录（管理员无注册入口）。"""
    body = register_user(client, username)
    db_execute("UPDATE users SET role = 1 WHERE user_id = $1", body["user_id"])
    return body["user_id"], login_user(client, username)


def _insert_bike(status: int = 0) -> int:
    """直插一辆车，返回 bike_id。"""
    return db_fetch(
        "INSERT INTO bikes (status, created_at) VALUES ($1, $2) RETURNING bike_id",
        status,
        datetime(2025, 12, 1, 0, 0, 0),
    )[0]["bike_id"]


def _set_bike_status(bike_id: int, status: int) -> None:
    """订单插入后再改车辆终态（开锁触发器要求插单时车辆为正常态）。"""
    db_execute("UPDATE bikes SET status = $1 WHERE bike_id = $2", status, bike_id)


def _grant_riding(uid: int) -> None:
    """垫余额绕开开锁触发器的余额门槛（统计只认流水，不认余额）。"""
    db_execute("UPDATE users SET balance = 50 WHERE user_id = $1", uid)


def _insert_order(
    uid: int,
    bike_id: int,
    start_time: datetime,
    sx: float,
    sy: float,
    *,
    status_: int = 1,
    end_time: datetime | None = None,
    ex: float | None = None,
    ey: float | None = None,
) -> int:
    """直插订单（默认 status=1 历史型已完成；status=0 进行中则无终点）。

    经开锁触发器校验，调用方保证顺序：同一用户先插历史单、进行中单最后插。
    """
    return db_fetch(
        "INSERT INTO orders (user_id, bike_id, status, start_time, start_location_x,"
        " start_location_y, end_time, end_location_x, end_location_y)"
        " VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9) RETURNING order_id",
        uid,
        bike_id,
        status_,
        start_time,
        sx,
        sy,
        end_time,
        ex,
        ey,
    )[0]["order_id"]


def _insert_tx(uid: int, type_: int, amount: str, create_time: datetime) -> None:
    """直插一笔流水（amount 为字符串字面量，保持两位小数语义）。"""
    db_execute(
        "INSERT INTO transactions (user_id, type, amount, create_time)"
        " VALUES ($1, $2, $3, $4)",
        uid,
        type_,
        Decimal(amount),
        create_time,
    )


def _insert_fault(bike_id: int, uid: int, status: int = 0) -> None:
    """直插一条故障报修（fault_type 固定 0 刹车，统计只关心 status）。"""
    db_execute(
        "INSERT INTO faults (bike_id, user_id, fault_type, status, create_time, handled_time)"
        " VALUES ($1, $2, 0, $3, $4, NULL)",
        bike_id,
        uid,
        status,
        datetime(2026, 1, 1, 0, 0, 0),
    )


def _get_overview(client: TestClient, token: str) -> dict:
    resp = client.get("/api/v1/stats/overview", headers=bearer_headers(token))
    assert resp.status_code == 200
    return resp.json()


def _get_daily(client: TestClient, token: str, params: dict | None = None) -> dict:
    resp = client.get(
        "/api/v1/stats/daily", headers=bearer_headers(token), params=params or {}
    )
    assert resp.status_code == 200
    return resp.json()


def _get_heatmap(client: TestClient, token: str, params: dict) -> dict:
    resp = client.get(
        "/api/v1/stats/heatmap", headers=bearer_headers(token), params=params
    )
    assert resp.status_code == 200
    return resp.json()


def _as_cells(items: list[dict]) -> dict[tuple[float, float], int]:
    """热力响应转 {(x, y): weight}（key round 3 位吸收浮点尾差，权重精确比对）。"""
    return {(round(p["x"], 3), round(p["y"], 3)): p["weight"] for p in items}


# ============================================================
# 运营总览
# ============================================================
def test_overview_every_field_matches_seed(client: TestClient) -> None:
    """总览逐字段与库中数据一致：用户/车辆数、四态分布、今日/累计订单、
    充值/消费总额、待处理报修数。"""
    admin_uid, admin_token = _make_admin(client, "boss")
    alice = register_user(client, "alice")  # 普通用户同样计入 user_count
    register_user(client, "bob")

    # 车辆先全部按正常态落地（触发器要求插单时车辆可用），插单后再改四态终态：
    # 目标分布 3 正常 / 2 骑行中 / 1 故障 / 1 报废（bike_total = 7）
    b1, b2, b3, b4, b5, b6, b7 = (_insert_bike() for _ in range(7))
    for bike_id, status_ in ((b4, 1), (b5, 1), (b6, 2), (b7, 3)):
        _set_bike_status(bike_id, status_)

    # 订单跨 3 天（「今日」按 naive UTC，与服务端口径同源）：昨日 23:59:59 一单、
    # 3 天前 08:00 一单（异常）、今日 12:00 一单进行中（无终点）。
    # 按触发器兼容顺序插：先历史单、异常单，进行中单最后。
    now = utcnow_naive()
    today_noon = datetime.combine(now.date(), time(12, 0))
    yesterday_late = datetime.combine(now.date() - timedelta(days=1), time(23, 59, 59))
    three_days_ago = datetime.combine(now.date() - timedelta(days=3), time(8, 0))
    _grant_riding(admin_uid)
    _grant_riding(alice["user_id"])
    _insert_order(
        alice["user_id"],
        b1,
        yesterday_late,
        121.4736,
        31.2301,
        end_time=yesterday_late + timedelta(hours=1),
        ex=121.4902,
        ey=31.2508,
    )
    _insert_order(
        alice["user_id"],
        b2,
        three_days_ago,
        121.5007,
        31.2106,
        status_=2,
        end_time=three_days_ago + timedelta(hours=1),
        ex=121.4904,
        ey=31.2506,
    )
    _insert_order(admin_uid, b3, today_noon, 121.4737, 31.2304, status_=0)

    # 流水：充值 50 + 20.5；消费 3.5（今日）+ 2（3 天前）+ 0（免费窗口的 0 元流水）
    _insert_tx(admin_uid, 0, "50.00", three_days_ago)
    _insert_tx(admin_uid, 0, "20.50", today_noon)
    _insert_tx(admin_uid, 1, "-3.50", today_noon)
    _insert_tx(admin_uid, 1, "-2.00", three_days_ago)
    _insert_tx(admin_uid, 1, "0.00", today_noon)

    # 故障：b6 两条待处理、一条已处理
    _insert_fault(b6, admin_uid, status=0)
    _insert_fault(b6, admin_uid, status=0)
    _insert_fault(b6, admin_uid, status=1)

    body = _get_overview(client, admin_token)
    assert body["user_count"] == 3  # boss / alice / bob
    assert body["bike_total"] == 7
    assert body["bike_status"] == {"normal": 3, "riding": 2, "fault": 1, "scrapped": 1}
    assert body["today_order_count"] == 1  # 只有今日 12:00 那单
    assert body["total_order_count"] == 3
    assert Decimal(body["total_recharge"]) == Decimal("70.50")
    assert Decimal(body["total_consumption"]) == Decimal("5.50")  # 3.5 + 2 + 0
    assert body["pending_fault_count"] == 2

    # 关键计数与直连聚合对账（防种子漂移导致断言失真）
    assert body["total_order_count"] == db_fetchval("SELECT COUNT(*) FROM orders")
    assert body["pending_fault_count"] == db_fetchval(
        "SELECT COUNT(*) FROM faults WHERE status = 0"
    )


def test_overview_empty_business_tables_zero_filled(client: TestClient) -> None:
    """空库（仅登录的管理员自己）：车辆四态缺态补 0，各项计数为 0。"""
    register_user(client, "alice")
    _, admin_token = _make_admin(client, "boss")

    body = _get_overview(client, admin_token)
    assert body["user_count"] == 2  # alice + boss
    assert body["bike_total"] == 0
    assert body["bike_status"] == {"normal": 0, "riding": 0, "fault": 0, "scrapped": 0}
    assert body["today_order_count"] == 0
    assert body["total_order_count"] == 0
    assert Decimal(body["total_recharge"]) == Decimal("0")
    assert Decimal(body["total_consumption"]) == Decimal("0")
    assert body["pending_fault_count"] == 0


# ============================================================
# 每日订单统计
# ============================================================
def test_daily_aggregation_matches_seed(client: TestClient) -> None:
    """按日聚合：订单量按 start_time 口径、收入按 type=1 流水口径；day 升序，
    只有订单没有消费 / 只有消费没有订单的日子都保留（FULL OUTER JOIN 补零）。"""
    admin_uid, admin_token = _make_admin(client, "boss")
    bike_id = _insert_bike()
    _grant_riding(admin_uid)

    # 01-01 两单、01-02 一单；01-03 无订单
    _insert_order(
        admin_uid, bike_id, datetime(2026, 1, 1, 8, 0), 121.47, 31.23,
        end_time=datetime(2026, 1, 1, 9, 0), ex=121.48, ey=31.24,
    )
    _insert_order(
        admin_uid, bike_id, datetime(2026, 1, 1, 20, 0), 121.50, 31.25,
        end_time=datetime(2026, 1, 1, 21, 0), ex=121.51, ey=31.26,
    )
    _insert_order(admin_uid, bike_id, datetime(2026, 1, 2, 12, 0), 121.47, 31.23)

    # 消费流水：01-01 两笔、01-03 一笔（当日无订单也保留该日）；充值不计收入
    _insert_tx(admin_uid, 1, "-2.00", datetime(2026, 1, 1, 9, 0))
    _insert_tx(admin_uid, 1, "-1.50", datetime(2026, 1, 1, 21, 0))
    _insert_tx(admin_uid, 1, "-3.00", datetime(2026, 1, 3, 10, 0))
    _insert_tx(admin_uid, 0, "100.00", datetime(2026, 1, 3, 10, 0))

    body = _get_daily(client, admin_token)
    assert [(i["day"], i["order_count"], Decimal(i["income"])) for i in body["items"]] == [
        ("2026-01-01", 2, Decimal("3.50")),
        ("2026-01-02", 1, Decimal("0.00")),  # 只有订单：收入补 0
        ("2026-01-03", 0, Decimal("3.00")),  # 只有消费：订单量补 0
    ]


def test_daily_date_range_filter(client: TestClient) -> None:
    """日期范围筛选（含两端）生效；空区间返回空列表。"""
    admin_uid, admin_token = _make_admin(client, "boss")
    bike_id = _insert_bike()
    _grant_riding(admin_uid)
    _insert_order(admin_uid, bike_id, datetime(2026, 1, 1, 8, 0), 121.47, 31.23)
    _insert_order(admin_uid, bike_id, datetime(2026, 1, 2, 8, 0), 121.47, 31.23)
    _insert_order(admin_uid, bike_id, datetime(2026, 1, 3, 8, 0), 121.47, 31.23)

    body = _get_daily(
        client, admin_token, {"start_date": "2026-01-02", "end_date": "2026-01-02"}
    )
    assert [i["day"] for i in body["items"]] == ["2026-01-02"]

    # 只给单边：start_date 起 / end_date 止
    body = _get_daily(client, admin_token, {"start_date": "2026-01-02"})
    assert [i["day"] for i in body["items"]] == ["2026-01-02", "2026-01-03"]
    body = _get_daily(client, admin_token, {"end_date": "2026-01-01"})
    assert [i["day"] for i in body["items"]] == ["2026-01-01"]

    # 区间外：空
    body = _get_daily(
        client, admin_token, {"start_date": "2027-01-01", "end_date": "2027-12-31"}
    )
    assert body["items"] == []


def test_daily_empty_db_returns_empty_list(client: TestClient) -> None:
    """空库返回空列表而非报错。"""
    _, admin_token = _make_admin(client, "boss")
    assert _get_daily(client, admin_token) == {"items": []}


# ============================================================
# 骑行热力图
# ============================================================
def test_heatmap_start_and_end_kinds(client: TestClient) -> None:
    """kind=start / end 各自按起/终点聚合到约百米格；终点为空的订单不计入 end。"""
    admin_uid, admin_token = _make_admin(client, "boss")
    bike_id = _insert_bike()
    _grant_riding(admin_uid)

    # o1/o2 起点落入同格 (121.474, 31.230)、终点同格 (121.490, 31.251)；
    # o3 进行中无终点：计入 start、不计入 end（进行中单按触发器顺序最后插）
    _insert_order(
        admin_uid, bike_id, datetime(2026, 1, 1, 8, 0), 121.4737, 31.2304,
        end_time=datetime(2026, 1, 1, 9, 0), ex=121.4904, ey=31.2506,
    )
    _insert_order(
        admin_uid, bike_id, datetime(2026, 1, 2, 8, 0), 121.4736, 31.2301,
        end_time=datetime(2026, 1, 2, 9, 0), ex=121.4902, ey=31.2508,
    )
    _insert_order(admin_uid, bike_id, datetime(2026, 1, 3, 8, 0), 121.5007, 31.2106, status_=0)

    start_body = _get_heatmap(client, admin_token, {"kind": "start"})
    assert _as_cells(start_body["items"]) == {
        (121.474, 31.230): 2,  # o1 + o2 同格合并
        (121.501, 31.211): 1,  # o3
    }
    # weight 总和 = 范围内订单数
    assert sum(_as_cells(start_body["items"]).values()) == 3

    end_body = _get_heatmap(client, admin_token, {"kind": "end"})
    assert _as_cells(end_body["items"]) == {(121.490, 31.251): 2}  # o3 无终点不计入
    assert sum(_as_cells(end_body["items"]).values()) == 2


def test_heatmap_date_range_filter(client: TestClient) -> None:
    """日期范围按 start_time::date 过滤（含两端）。"""
    admin_uid, admin_token = _make_admin(client, "boss")
    bike_id = _insert_bike()
    _grant_riding(admin_uid)
    _insert_order(admin_uid, bike_id, datetime(2026, 1, 1, 8, 0), 121.4737, 31.2304)
    _insert_order(admin_uid, bike_id, datetime(2026, 1, 2, 8, 0), 121.5007, 31.2106)

    body = _get_heatmap(
        client,
        admin_token,
        {"kind": "start", "start_date": "2026-01-02", "end_date": "2026-01-02"},
    )
    assert _as_cells(body["items"]) == {(121.501, 31.211): 1}


def test_heatmap_invalid_kind_rejected(client: TestClient) -> None:
    """kind 非法（Literal 校验）返回 422。"""
    _, admin_token = _make_admin(client, "boss")
    for kind in ("middle", "", "START"):
        resp = client.get(
            "/api/v1/stats/heatmap", headers=bearer_headers(admin_token), params={"kind": kind}
        )
        assert resp.status_code == 422, kind


# ============================================================
# 权限
# ============================================================
def test_stats_require_admin(client: TestClient) -> None:
    """未登录 401、普通用户 403、管理员 200。"""
    paths = ("/api/v1/stats/overview", "/api/v1/stats/daily")
    for path in paths:
        assert client.get(path).status_code == 401, path
    assert client.get("/api/v1/stats/heatmap", params={"kind": "start"}).status_code == 401

    register_user(client, "alice")
    user_token = login_user(client, "alice")
    for path in paths:
        assert (
            client.get(path, headers=bearer_headers(user_token)).status_code == 403
        ), path
    assert (
        client.get(
            "/api/v1/stats/heatmap",
            headers=bearer_headers(user_token),
            params={"kind": "start"},
        ).status_code
        == 403
    )

    # 管理员 200（带数据场景由其余用例覆盖）
    _, admin_token = _make_admin(client, "boss")
    assert client.get(
        "/api/v1/stats/overview", headers=bearer_headers(admin_token)
    ).status_code == 200
    assert client.get(
        "/api/v1/stats/daily", headers=bearer_headers(admin_token)
    ).status_code == 200
    assert client.get(
        "/api/v1/stats/heatmap",
        headers=bearer_headers(admin_token),
        params={"kind": "end"},
    ).status_code == 200
