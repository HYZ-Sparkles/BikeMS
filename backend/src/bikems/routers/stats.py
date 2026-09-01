"""统计分析路由：``/stats`` 运营总览 / 每日订单统计 / 骑行热力图（工单 11）。

统计口径：
- 时间边界一律 Python 侧按 naive UTC 算好日期再传参（DB 会话时区 +08，在 SQL
  里取当前日期会漂 8 小时；全库禁用 now()，见 bikems.timeutil）。
- 收入 = 消费流水（transactions.type=1，-SUM；含异常订单后续结清，不含充值），
  与 sql/views.sql / procedures.sql 的注释同源。
- 历史订单无轨迹（ADR 0003），热力图基于起终点坐标而非轨迹。
"""

from datetime import date, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from bikems.core import require_admin
from bikems.database import get_db
from bikems.models import User
from bikems.schemas import (
    BikeStatusBreakdown,
    DailyStatItem,
    DailyStatsResponse,
    HeatmapPoint,
    HeatmapResponse,
    OverviewResponse,
)
from bikems.timeutil import utcnow_naive

router = APIRouter(prefix="/stats", tags=["stats"])

# 车辆四态字段映射（与 schema.sql 的 CHECK 约束同源）；视图只输出实际存在的
# 状态，缺的状态在这里补 0（视图不补零的原因见 sql/views.sql 注释）
_BIKE_STATUS_FIELDS = {0: "normal", 1: "riding", 2: "fault", 3: "scrapped"}

# 总览各项一次往返取回（标量子查询聚合）；「今日」边界由 Python 算好传入，
# SQL 内不出现任何当前时间
_OVERVIEW_SQL = text(
    "SELECT"
    " (SELECT COUNT(*) FROM users) AS user_count,"
    " (SELECT COUNT(*) FROM bikes) AS bike_total,"
    " (SELECT COUNT(*) FROM orders"
    "   WHERE start_time >= :today0 AND start_time < :tomorrow0) AS today_order_count,"
    " (SELECT COUNT(*) FROM orders) AS total_order_count,"
    " (SELECT COALESCE(SUM(amount), 0) FROM transactions WHERE type = 0) AS total_recharge,"
    " (SELECT COALESCE(-SUM(amount), 0) FROM transactions WHERE type = 1) AS total_consumption,"
    " (SELECT COUNT(*) FROM faults WHERE status = 0) AS pending_fault_count"
)


@router.get("/overview", response_model=OverviewResponse)
async def overview(
    _: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> OverviewResponse:
    """运营总览卡片：用户 / 车辆（含四态分布）/ 订单 / 资金 / 待处理报修汇总。"""
    today0 = utcnow_naive().date()
    row = (
        await db.execute(
            _OVERVIEW_SQL, {"today0": today0, "tomorrow0": today0 + timedelta(days=1)}
        )
    ).mappings().one()

    counts = dict.fromkeys(_BIKE_STATUS_FIELDS.values(), 0)
    for status, count in await db.execute(
        text("SELECT status, count FROM v_bike_status_summary")
    ):
        counts[_BIKE_STATUS_FIELDS[status]] = count

    return OverviewResponse(
        user_count=row["user_count"],
        bike_total=row["bike_total"],
        bike_status=BikeStatusBreakdown(**counts),
        today_order_count=row["today_order_count"],
        total_order_count=row["total_order_count"],
        total_recharge=row["total_recharge"],
        total_consumption=row["total_consumption"],
        pending_fault_count=row["pending_fault_count"],
    )


@router.get("/daily", response_model=DailyStatsResponse)
async def daily_stats(
    _: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    start_date: date | None = Query(default=None, description="起始日期（含）"),
    end_date: date | None = Query(default=None, description="结束日期（含）"),
) -> DailyStatsResponse:
    """每日订单统计（视图 v_daily_stats，day 升序）：订单量 + 收入双指标。"""
    # 筛选值走绑定参数，SQL 片段是固定字符串拼接，无注入面
    conds: list[str] = []
    params: dict[str, date] = {}
    if start_date is not None:
        conds.append("day >= :start_date")
        params["start_date"] = start_date
    if end_date is not None:
        conds.append("day <= :end_date")
        params["end_date"] = end_date

    sql = "SELECT day, order_count, income FROM v_daily_stats"
    if conds:
        sql += " WHERE " + " AND ".join(conds)
    sql += " ORDER BY day"

    rows = (await db.execute(text(sql), params)).mappings().all()
    return DailyStatsResponse(items=[DailyStatItem(**row) for row in rows])


@router.get("/heatmap", response_model=HeatmapResponse)
async def heatmap(
    _: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    kind: Literal["start", "end"] = Query(description="聚合订单起点或终点"),
    start_date: date | None = Query(
        default=None, description="起始日期（含，按订单 start_time）"
    ),
    end_date: date | None = Query(
        default=None, description="结束日期（含，按订单 start_time）"
    ),
) -> HeatmapResponse:
    """骑行热力图数据（过程 heatmap_data）：约百米网格的起/终点计数。"""
    rows = (
        await db.execute(
            text("SELECT x, y, weight FROM heatmap_data(:kind, :start_date, :end_date)"),
            {"kind": kind, "start_date": start_date, "end_date": end_date},
        )
    ).mappings().all()
    return HeatmapResponse(items=[HeatmapPoint(**row) for row in rows])
