"""业务逻辑层：跨表 / 跨文件的复用规则集中在此。

提供：
- 费用计算：``calc_fee``
- 球面距离：``haversine_km``
- 附近车辆查询：``find_nearby_bikes``（异步；优先调用存储过程，fallback 用 SQL+Python）
- 热力图聚合：``heatmap_data``
- 轨迹解析：``parse_track``
"""

import math
from datetime import date as date_type, datetime
from decimal import ROUND_CEILING, Decimal

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import DATE as PG_DATE
from sqlalchemy.ext.asyncio import AsyncSession


# ============================================================
# 费用
# ============================================================
def calc_fee(start: datetime, end: datetime) -> Decimal:
    """1 元 / 15 分钟，不足 15 分钟按 15 分钟计。

    Args:
        start: 订单起始时间。
        end: 订单结束时间。

    Returns:
        该订单应付费用（保留两位小数）。

    Raises:
        ValueError: end 早于 start。
    """
    if end < start:
        raise ValueError("结束时间不能早于起始时间")
    seconds = (end - start).total_seconds()
    minutes = math.ceil(seconds / 60)
    units = math.ceil(minutes / 15)
    return Decimal(units).quantize(Decimal("0.01"), rounding=ROUND_CEILING)


# ============================================================
# 球面距离
# ============================================================
def haversine_km(x1: float, y1: float, x2: float, y2: float) -> float:
    """Haversine 球面距离（单位 km）。"""
    radius = 6371.0
    p1, p2 = math.radians(x1), math.radians(x2)
    dp = math.radians(x2 - x1)
    dy = math.radians(y2 - y1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dy / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(a))


# ============================================================
# 附近车辆
# ============================================================
async def find_nearby_bikes(
    db: AsyncSession,
    x: float,
    y: float,
    radius_km: float = 2.0,
    limit: int = 50,
) -> list[dict]:
    """查询 (x, y) 附近 radius_km 范围内 status=0 的车辆。

    策略：调用存储过程 ``sp_get_nearby_bikes``；若缺失则回退到 SQL+Python 精筛。

    Args:
        db: 异步会话。
        x: 当前经度。
        y: 当前纬度。
        radius_km: 半径（km，默认 2）。
        limit: 最多返回多少辆。

    Returns:
        list[dict]: 每项含 ``bike_id, current_x, current_y, status, distance_km``。
    """
    try:
        rows = (
            await db.execute(
                text(
                    "SELECT bike_id, current_x, current_y, status, distance_km "
                    "FROM sp_get_nearby_bikes(:x, :y, :r) "
                    "ORDER BY distance_km LIMIT :lim"
                ),
                {"x": x, "y": y, "r": radius_km, "lim": limit},
            )
        ).mappings().all()
        return [dict(r) for r in rows]
    except Exception:
        # 回退路径：矩形粗筛 + Haversine 精筛（不依赖存储过程）
        deg = radius_km / 111.0
        rows = (
            await db.execute(
                text(
                    """
                    SELECT bike_id, current_x, current_y, status
                    FROM bikes
                    WHERE status = 0
                      AND current_x BETWEEN :x1 AND :x2
                      AND current_y BETWEEN :y1 AND :y2
                    LIMIT :lim
                    """
                ),
                {
                    "x1": x - deg,
                    "x2": x + deg,
                    "y1": y - deg,
                    "y2": y + deg,
                    "lim": max(limit * 4, 200),
                },
            )
        ).mappings().all()
        result: list[dict] = []
        for r in rows:
            d = haversine_km(x, y, r["current_x"], r["current_y"])
            if d <= radius_km:
                row = dict(r)
                row["distance_km"] = round(d, 4)
                result.append(row)
        result.sort(key=lambda b: b["distance_km"])
        return result[:limit]


# ============================================================
# 热力图
# ============================================================
async def heatmap_data(
    db: AsyncSession,
    date_str: str,
    grid_size: float = 0.01,
) -> list[dict]:
    """对某日的已完成订单起点按 grid_size 度网格聚合。

    Args:
        db: 异步会话。
        date_str: ``YYYY-MM-DD``。
        grid_size: 网格大小（度），默认 0.01 ≈ 1.1 km。

    Returns:
        list[dict]: 每项含 ``grid_x, grid_y, order_count``。
    """
    try:
        rows = (
            await db.execute(
                text(
                    "SELECT grid_x, grid_y, order_count "
                    "FROM sp_get_heatmap_data(:d, :gs)"
                ).bindparams(bindparam("d", value=_parse_date(date_str), type_=PG_DATE)),
                {"d": _parse_date(date_str), "gs": grid_size},
            )
        ).mappings().all()
        return [
            {
                "grid_x": float(r["grid_x"]),
                "grid_y": float(r["grid_y"]),
                "order_count": int(r["order_count"]),
            }
            for r in rows
        ]
    except Exception:
        rows = (
            await db.execute(
                text(
                    """
                    SELECT
                        FLOOR(start_x / :gs) * :gs AS grid_x,
                        FLOOR(start_y / :gs) * :gs AS grid_y,
                        COUNT(*) AS order_count
                    FROM orders
                    WHERE DATE(start_time) = CAST(:d AS date) AND status = 1
                    GROUP BY 1, 2
                    """
                ),
                {"gs": grid_size, "d": date_str},
            )
        ).mappings().all()
        return [dict(r) for r in rows]  # placeholder to make code reachable; replace on next lines


# ============================================================
# 轨迹解析
# ============================================================
def parse_track(raw: str | None) -> list[tuple[float, float]]:
    """解析 ``track`` 字段（格式：``"x1,y1#x2,y2#..."``）为点列表。

    返回 ``list[tuple[float, float]]``，每个元组为 ``(x, y)``。
    """
    if not raw:
        return []
    points: list[tuple[float, float]] = []
    for segment in raw.split("#"):
        if "," not in segment:
            continue
        try:
            xs, ys = segment.split(",", 1)
            points.append((float(xs.strip()), float(ys.strip())))
        except (ValueError, TypeError):
            continue
    return points


def _parse_date(s: str) -> date_type:
    """``YYYY-MM-DD`` → ``datetime.date``。"""
    return datetime.strptime(s, "%Y-%m-%d").date()
