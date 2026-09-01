"""历史数据导入回归：直接查库验证工单 03 导入口径。

注意 conftest 的 autouse TRUNCATE 会在每个测试前清空业务表，因此导入后的
全部断言（含幂等重跑）收拢在单个测试函数内，不拆成互相依赖读取导入数据的用例。
"""

import asyncio
from datetime import datetime
from pathlib import Path

import asyncpg

from bikems.config import postgres_dsn
from bikems.initdb import import_history, rebuild_database, register_admin

_DSN = postgres_dsn()
_CSV = Path(__file__).resolve().parents[2] / "data" / "mobike_shanghai_sample_updated.csv"

# 坏行口径（数据画像核实）：工单写的「−9」是把两规则命中数简单相加、没去重；
# 两规则重叠 3 行，并集只丢 6 行，导入订单数 = 102361 − 6 = 102355（见工单评论）
_TOTAL_ROWS = 102361
_SENTINEL_HITS = 4
_OVERSPEED_HITS = 5
_OVERLAP = 3
_IMPORTED = 102355
# 派生量级对仓库 CSV 是数据事实，钉死常量防止派生口径整体漏掉一类
_DERIVED_USERS = 16887
_DERIVED_BIKES = 79060

# 时间/距离抽查的固定样本（CSV 首行 orderid 78387）
_SAMPLE_ORDER = 78387
_SAMPLE_START_UTC = datetime(2016, 8, 19, 22, 57)  # 上海本地 2016-08-20 06:57 − 8h
_SAMPLE_END_UTC = datetime(2016, 8, 19, 23, 4)  # 上海本地 2016-08-20 07:04 − 8h
_SAMPLE_DISTANCE_M = 862  # 起终点 haversine 四舍五入


def test_import_pipeline_invariants_and_idempotency() -> None:
    """导入 → 全部口径断言 → 再跑一次 rebuild+import 验证幂等。"""

    async def scenario() -> None:
        conn = await asyncpg.connect(_DSN)

        async def one(sql: str) -> int:
            return await conn.fetchval(sql)

        try:
            await rebuild_database(conn)
            summary = await import_history(conn, _CSV)
            await register_admin(conn, "admin", "admin123")

            # 清洗口径：读入、两规则命中与重叠、导入数与画像一致
            assert summary["rows_read"] == _TOTAL_ROWS
            assert summary["dropped_sentinel"] == _SENTINEL_HITS
            assert summary["dropped_overspeed"] == _OVERSPEED_HITS
            assert summary["dropped_overlap"] == _OVERLAP
            assert summary["orders"] == _IMPORTED
            assert summary["users"] == _DERIVED_USERS
            assert summary["bikes"] == _DERIVED_BIKES

            # 订单口径：track 全 NULL（ADR 0003）、distance 非空（ADR 0005）、状态已完成
            assert await one("SELECT COUNT(*) FROM orders") == _IMPORTED
            assert await one("SELECT COUNT(*) FROM orders WHERE track IS NOT NULL") == 0
            assert await one("SELECT COUNT(*) FROM orders WHERE distance IS NULL") == 0
            assert await one("SELECT COUNT(*) FROM orders WHERE status <> 1") == 0
            assert await one("SELECT COUNT(*) FROM orders WHERE end_time IS NULL") == 0

            # 对导入结果反查清洗规则：库内无哨兵终点行
            assert await one(
                "SELECT COUNT(*) FROM orders"
                " WHERE abs(end_location_x - 120.487) <= 0.01"
                " AND abs(end_location_y - 31.477) <= 0.01"
            ) == 0

            # 库内无起终点直线速度 > 35 km/h 的行（米 ×3.6 / 秒 = km/h）
            assert await one(
                """
                SELECT COUNT(*) FROM orders WHERE 6371000 * 2 * asin(sqrt(
                           power(sin(radians(end_location_y - start_location_y) / 2), 2)
                           + cos(radians(start_location_y)) * cos(radians(end_location_y))
                             * power(sin(radians(end_location_x - start_location_x) / 2), 2)
                       )) * 3.6 / EXTRACT(EPOCH FROM (end_time - start_time)) > 35
                """
            ) == 0

            # 车辆派生：total_rides = 该车订单数
            assert await one(
                "SELECT COUNT(*) FROM bikes b"
                " JOIN (SELECT bike_id, COUNT(*) AS rides FROM orders GROUP BY bike_id) c"
                " ON c.bike_id = b.bike_id WHERE b.total_rides <> c.rides"
            ) == 0

            # 车辆派生：current 位置 = 最后一单终点（end_time DESC, order_id DESC）
            assert await one(
                """
                SELECT COUNT(*) FROM bikes b JOIN (
                    SELECT DISTINCT ON (bike_id) bike_id, end_location_x, end_location_y
                    FROM orders ORDER BY bike_id, end_time DESC, order_id DESC
                ) last ON last.bike_id = b.bike_id
                WHERE b.current_x IS DISTINCT FROM last.end_location_x
                   OR b.current_y IS DISTINCT FROM last.end_location_y
                """
            ) == 0

            # bikes 数 == 导入订单去重 bikeid 数（双向反查：无孤儿车辆、无悬空订单）
            assert await one("SELECT COUNT(*) FROM bikes") == summary["bikes"]
            assert await one(
                "SELECT COUNT(*) FROM bikes b"
                " WHERE NOT EXISTS (SELECT 1 FROM orders o WHERE o.bike_id = b.bike_id)"
            ) == 0
            assert await one(
                "SELECT COUNT(*) FROM orders o"
                " WHERE NOT EXISTS (SELECT 1 FROM bikes b WHERE b.bike_id = o.bike_id)"
            ) == 0

            # 用户派生：数 = 去重 userid 数 + 1 名管理员；username 形如 u_<user_id>；派生用户全 role=0
            assert await one("SELECT COUNT(*) FROM users") == summary["users"] + 1
            assert await one(
                "SELECT COUNT(*) FROM users WHERE role = 0 AND username <> 'u_' || user_id"
            ) == 0
            assert await one("SELECT COUNT(*) FROM users WHERE role = 0") == summary["users"]
            assert await one("SELECT COUNT(*) FROM users WHERE password IS NULL OR password = ''") == 0
            assert await one(
                "SELECT COUNT(*) FROM orders o"
                " WHERE NOT EXISTS (SELECT 1 FROM users u WHERE u.user_id = o.user_id)"
            ) == 0

            # 管理员存在且唯一（role=1）
            assert await one("SELECT COUNT(*) FROM users WHERE username = 'admin' AND role = 1") == 1

            # 序列推进：nextval 越过显式主键最大值（nextval 消耗一个值，无碍）
            for table, column in (("users", "user_id"), ("bikes", "bike_id"), ("orders", "order_id")):
                advanced = await conn.fetchval(
                    f"SELECT nextval(pg_get_serial_sequence('{table}', '{column}'))"
                    f" > (SELECT MAX({column}) FROM {table})"
                )
                assert advanced, table

            # 真实写入路径不撞号：不带显式主键各插一行（注册 / 新开订单走的就是这条 DEFAULT 路径）
            max_user = await one("SELECT MAX(user_id) FROM users")
            max_order = await one("SELECT MAX(order_id) FROM orders")
            probe_time = datetime(2026, 1, 1)
            # 探针用户带余额直插订单：工单 05 起开锁五项校验触发器对 orders 直插
            # 生效，余额 >= 1 元、信用分默认 100、正常车（MIN(bike_id) 派生车）
            # 才放行——顺带回归了触发器在导入回归库中处于启用状态
            probe_user = await conn.fetchval(
                "INSERT INTO users (username, password, balance, pwd_changed_at, created_at)"
                " VALUES ('probe_seq', 'x', 10.00, $1, $1) RETURNING user_id",
                probe_time,
            )
            probe_bike = await conn.fetchval("SELECT MIN(bike_id) FROM bikes")
            probe_order = await conn.fetchval(
                "INSERT INTO orders (user_id, bike_id, start_time, start_location_x, start_location_y)"
                " VALUES ($1, $2, $3, 121.5, 31.3) RETURNING order_id",
                probe_user,
                probe_bike,
                probe_time,
            )
            assert probe_user > max_user
            assert probe_order > max_order

            # 时间转换抽查：固定订单的起止时间 == CSV 上海本地时间 − 8 小时
            row = await conn.fetchrow(
                "SELECT start_time, end_time, start_location_x, start_location_y,"
                " end_location_x, end_location_y, distance FROM orders WHERE order_id = $1",
                _SAMPLE_ORDER,
            )
            assert row["start_time"] == _SAMPLE_START_UTC
            assert row["end_time"] == _SAMPLE_END_UTC
            assert (row["start_location_x"], row["start_location_y"]) == (121.348, 31.389)
            assert (row["end_location_x"], row["end_location_y"]) == (121.35700000000001, 31.388)
            assert row["distance"] == _SAMPLE_DISTANCE_M

            # 幂等：全量重建再导入，核心计数不变
            await rebuild_database(conn)
            summary2 = await import_history(conn, _CSV)
            await register_admin(conn, "admin", "admin123")
            assert summary2["orders"] == summary["orders"] == _IMPORTED
            assert summary2["users"] == summary["users"]
            assert summary2["bikes"] == summary["bikes"]
            assert await one("SELECT COUNT(*) FROM orders") == _IMPORTED
            assert await one("SELECT COUNT(*) FROM users WHERE username = 'admin' AND role = 1") == 1
        finally:
            await conn.close()

    asyncio.run(scenario())
