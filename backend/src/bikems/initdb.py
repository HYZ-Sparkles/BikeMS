"""数据库初始化与历史数据导入（工单 03）。

一键重建：按 schema → 触发器 → 存储过程 → 视图顺序执行 sql/ 脚本（脚本自身
DROP+CREATE，天然幂等）；随后全量导入仓库随附的摩拜采样 CSV 为历史订单，
并派生 users / bikes 主数据。供 scripts/init_db.py（运维入口）与
tests/test_init_db.py（导入回归）复用。

导入口径（spec「初始化与历史数据导入」，ADR 0003 / 0005）：

- 清洗：丢弃「终点哨兵」行与「起终点直线速度 > 35 km/h」行，不改动原始 CSV
- 时间：CSV 是上海本地(+08) naive 时间，落库统一 naive UTC（bikems/timeutil 铁律）
- orders：status=1 已完成、track 一律 NULL（点云非轨迹）、distance=起终点
  直线距离米数（结算产物）
- users / bikes 由清洗后订单派生；派生用户共用同一个随机占位口令的 bcrypt 哈希
  （明文随机不可知故不可登录；只哈希一次——逐用户 bcrypt 在十万行规模下不可接受）
- 导入期间禁用业务触发器：优先 SET session_replication_role = replica（触发器与
  FK 即时校验一次全关，结束后恢复 origin）；业务账号无该权限时降级为对 orders
  逐个 ALTER TABLE ... DISABLE TRIGGER（表 owner 可行）——开锁五项校验触发器
  （triggers.sql）会以「余额不足」拒绝历史订单（派生用户余额为 0），必须禁用
  才能导入；两者都不可用时告警降级继续
- 显式主键导入后推进序列，避免后续自增主键撞号
"""

import csv
import math
import secrets
import warnings
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from pathlib import Path

import asyncpg

from bikems.core import hash_password
from bikems.sql_scripts import apply_all
from bikems.timeutil import utcnow_naive

# 坏行判据（数据画像核实）：未知终点用该坐标附近的哨兵值填充
_SENTINEL_X = 120.487
_SENTINEL_Y = 31.477
_SENTINEL_TOL = 0.01  # 度
_MAX_STRAIGHT_SPEED_KMH = 35.0

# CSV 时间为上海本地(+08) naive，减 8 小时得 naive UTC
_CSV_TZ_OFFSET = timedelta(hours=8)
_CSV_TIME_FMT = "%Y-%m-%d %H:%M"

_EARTH_RADIUS_M = 6371000.0

# 历史导入需要按名禁用的业务触发器（sql/triggers.sql；随工单充实）。
# 导入期间未被禁用的开锁校验会拒绝全部历史订单（派生用户余额为 0）
_ORDER_TRIGGER_NAMES = ("trg_orders_before_insert",)


class _TriggerMode(StrEnum):
    """导入期间业务触发器的禁用方式（决定结束后的恢复动作）。"""

    REPLICA = "replica"  # SET session_replication_role=replica（超级用户参数，连 FK 校验一次全关）
    ALTER = "alter"      # 逐个 ALTER TABLE orders DISABLE TRIGGER（表 owner 可行）
    NONE = "none"        # 两者都不可用：告警降级继续（见 _try_disable_triggers 注释）


@dataclass
class _BikeStat:
    """单辆派生车辆的累计：订单数与最后一单信息（初始位置取该车最后一单终点）。"""

    rides: int
    last_key: tuple[datetime, int]  # (end_time, order_id)，元组比较即 DESC 双键
    end_x: float
    end_y: float


async def rebuild_database(conn: asyncpg.Connection) -> None:
    """按固定顺序执行现存 SQL 脚本，幂等重建全部业务对象。"""
    await apply_all(conn)


def _haversine_m(x1: float, y1: float, x2: float, y2: float) -> float:
    """两经纬度点（度，GCJ-02）之间的球面直线距离（米）。"""
    lon1, lat1, lon2, lat2 = map(math.radians, (x1, y1, x2, y2))
    a = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * _EARTH_RADIUS_M * math.asin(math.sqrt(a))


async def _try_disable_triggers(conn: asyncpg.Connection) -> _TriggerMode:
    """尝试禁用业务触发器（与 FK 即时校验），返回禁用方式。

    REPLICA：SET session_replication_role=replica 成功（超级用户参数，触发器与
    FK 即时校验一次全关）；ALTER：无该权限，降级为对 orders 逐个
    ALTER TABLE ... DISABLE TRIGGER（bikemanager 是表 owner，可行——开锁五项
    校验触发器会把历史订单全部拦下，必须禁用导入才能走通）；NONE：两者都不可用，
    告警降级继续而不是让一键初始化整体失败——数据本身满足 FK，且按
    users → bikes → orders 顺序落库，但必须告警提醒运维提权。
    """
    try:
        await conn.execute("SET session_replication_role = replica")
        return _TriggerMode.REPLICA
    except asyncpg.exceptions.InsufficientPrivilegeError:
        pass
    try:
        for name in _ORDER_TRIGGER_NAMES:
            await conn.execute(f"ALTER TABLE orders DISABLE TRIGGER {name}")
        return _TriggerMode.ALTER
    except asyncpg.exceptions.InsufficientPrivilegeError:
        warnings.warn(
            "无权限禁用业务触发器（SET session_replication_role=replica 与"
            " ALTER TABLE ... DISABLE TRIGGER 均失败），本次导入未禁用业务触发器",
            stacklevel=2,
        )
        return _TriggerMode.NONE


async def _restore_triggers(conn: asyncpg.Connection, mode: _TriggerMode) -> None:
    """按 _try_disable_triggers 返回的方式恢复触发器与 FK 即时校验。"""
    if mode is _TriggerMode.REPLICA:
        await conn.execute("SET session_replication_role = origin")
    elif mode is _TriggerMode.ALTER:
        for name in _ORDER_TRIGGER_NAMES:
            await conn.execute(f"ALTER TABLE orders ENABLE TRIGGER {name}")


async def import_history(conn: asyncpg.Connection, csv_path: Path) -> dict:
    """解析 CSV 并全量导入历史订单、派生 users / bikes，返回摘要计数。

    摘要键：rows_read 读入行数 / dropped_sentinel 哨兵命中 / dropped_overspeed
    超速命中 / dropped_overlap 两规则重叠 / orders / users / bikes（导入计数）。
    """
    rows_read = dropped_sentinel = dropped_overspeed = dropped_overlap = 0

    now = utcnow_naive()
    # 占位口令：整次导入只生成一个随机明文并哈希一次，全部派生用户共用
    placeholder_hash = hash_password(secrets.token_hex(32))

    order_rows: list[tuple] = []
    user_ids: set[int] = set()
    bike_stats: dict[int, _BikeStat] = {}

    with open(csv_path, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if not row.get("orderid"):
                continue
            rows_read += 1

            order_id = int(row["orderid"])
            bike_id = int(row["bikeid"])
            user_id = int(row["userid"])
            sx, sy = float(row["start_location_x"]), float(row["start_location_y"])
            ex, ey = float(row["end_location_x"]), float(row["end_location_y"])
            start = datetime.strptime(row["start_time"], _CSV_TIME_FMT) - _CSV_TZ_OFFSET
            end = datetime.strptime(row["end_time"], _CSV_TIME_FMT) - _CSV_TZ_OFFSET

            # 清洗谓词独立计数（含两规则重叠行），丢弃取并集
            is_sentinel = (
                abs(ex - _SENTINEL_X) <= _SENTINEL_TOL
                and abs(ey - _SENTINEL_Y) <= _SENTINEL_TOL
            )
            hours = (end - start).total_seconds() / 3600
            # 时长 ≤ 0 的行起终点同样不可信，按超速口径处理
            speed_kmh = (
                _haversine_m(sx, sy, ex, ey) / 1000 / hours if hours > 0 else math.inf
            )
            is_overspeed = speed_kmh > _MAX_STRAIGHT_SPEED_KMH

            dropped_sentinel += is_sentinel
            dropped_overspeed += is_overspeed
            dropped_overlap += is_sentinel and is_overspeed
            if is_sentinel or is_overspeed:
                continue

            order_rows.append(
                (
                    order_id,
                    user_id,
                    bike_id,
                    1,  # 历史订单一律已完成
                    start,
                    sx,
                    sy,
                    end,
                    ex,
                    ey,
                    None,  # track：点云非轨迹，一律 NULL（ADR 0003）
                    round(_haversine_m(sx, sy, ex, ey)),  # 直线距离米数（ADR 0005）
                )
            )
            user_ids.add(user_id)

            # 最后一单 = (end_time, order_id) 最大者，元组比较天然实现 DESC 双键
            stat = bike_stats.get(bike_id)
            if stat is None:
                bike_stats[bike_id] = _BikeStat(1, (end, order_id), ex, ey)
            else:
                stat.rides += 1
                if (end, order_id) > stat.last_key:
                    stat.last_key = (end, order_id)
                    stat.end_x, stat.end_y = ex, ey

    trigger_mode = await _try_disable_triggers(conn)
    try:
        async with conn.transaction():
            await conn.copy_records_to_table(
                "users",
                records=[
                    (uid, f"u_{uid}", placeholder_hash, Decimal("0.00"), 100, 0, now, now, None)
                    for uid in user_ids
                ],
                columns=(
                    "user_id",
                    "username",
                    "password",
                    "balance",
                    "credit",
                    "role",
                    "pwd_changed_at",
                    "created_at",
                    "last_login",
                ),
            )
            await conn.copy_records_to_table(
                "bikes",
                records=[
                    (bid, 0, stat.end_x, stat.end_y, stat.rides, None, now)
                    for bid, stat in bike_stats.items()
                ],
                columns=(
                    "bike_id",
                    "status",
                    "current_x",
                    "current_y",
                    "total_rides",
                    "last_maintenance",
                    "created_at",
                ),
            )
            await conn.copy_records_to_table(
                "orders",
                records=order_rows,
                columns=(
                    "order_id",
                    "user_id",
                    "bike_id",
                    "status",
                    "start_time",
                    "start_location_x",
                    "start_location_y",
                    "end_time",
                    "end_location_x",
                    "end_location_y",
                    "track",
                    "distance",
                ),
            )
            # 显式主键导入后把序列推进到 MAX(id)，后续自增不与历史数据撞号
            for table, column in (("users", "user_id"), ("bikes", "bike_id"), ("orders", "order_id")):
                await conn.execute(
                    f"SELECT setval(pg_get_serial_sequence('{table}', '{column}'),"
                    f" (SELECT MAX({column}) FROM {table}), true)"
                )
    finally:
        await _restore_triggers(conn, trigger_mode)

    return {
        "rows_read": rows_read,
        "dropped_sentinel": dropped_sentinel,
        "dropped_overspeed": dropped_overspeed,
        "dropped_overlap": dropped_overlap,
        "orders": len(order_rows),
        "users": len(user_ids),
        "bikes": len(bike_stats),
    }


async def register_admin(conn: asyncpg.Connection, username: str, password: str) -> None:
    """重建后的空库直接插入管理员（role=1），语义同 scripts/register_admin.py。"""
    now = utcnow_naive()
    await conn.execute(
        "INSERT INTO users (username, password, role, pwd_changed_at, created_at)"
        " VALUES ($1, $2, 1, $3, $3)",
        username,
        hash_password(password),
        now,
    )
