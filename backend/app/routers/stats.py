"""统计路由：``/stats`` 热力图 / 每日统计 / 系统总览 / 轨迹。"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import get_current_user
from app.database import get_db
from app.models import User
from app.schemas import (
    DailyStat,
    HeatmapPoint,
    OverviewStat,
    TrackPoint,
    TrackResponse,
)
from app.services import heatmap_data, parse_track

router = APIRouter(prefix="/stats", tags=["stats"])


@router.get("/heatmap", response_model=list[HeatmapPoint])
async def get_heatmap(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    date: str = Query(..., description="日期 YYYY-MM-DD"),
    grid_size: float = Query(0.01, ge=0.001, le=1.0, description="网格大小（度）"),
) -> list[HeatmapPoint]:
    """指定日期的热力图聚合（来自 ``sp_get_heatmap_data``）。"""
    rows = await heatmap_data(db, date_str=date, grid_size=grid_size)
    return [
        HeatmapPoint(
            grid_x=float(r["grid_x"]),
            grid_y=float(r["grid_y"]),
            order_count=int(r["order_count"]),
        )
        for r in rows
    ]


@router.get("/daily", response_model=list[DailyStat])
async def get_daily(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    days: int = Query(30, ge=1, le=365, description="返回最近 N 天"),
) -> list[DailyStat]:
    """每日订单统计（来自视图 ``v_daily_order_stats``）。"""
    rows = (
        await db.execute(
            text(
                "SELECT TO_CHAR(day, 'YYYY-MM-DD') AS day, order_count, active_users "
                "FROM v_daily_order_stats "
                "WHERE day >= CURRENT_DATE - make_interval(days => :days) "
                "ORDER BY day DESC"
            ),
            {"days": days - 1},
        )
    ).mappings().all()
    return [
        DailyStat(
            day=r["day"], order_count=int(r["order_count"]), active_users=int(r["active_users"])
        )
        for r in rows
    ]


@router.get("/overview", response_model=OverviewStat)
async def get_overview(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> OverviewStat:
    """系统总览：用户 / 车辆 / 今日订单 / 待处理故障。"""
    summary = (
        await db.execute(
            text(
                """
                SELECT
                    (SELECT COUNT(*) FROM users) AS user_count,
                    (SELECT COUNT(*) FROM bikes) AS bike_count,
                    (SELECT COUNT(*) FROM orders WHERE DATE(start_time) = CURRENT_DATE) AS today_order_count,
                    (SELECT COUNT(*) FROM faults WHERE status = 0) AS pending_fault_count
                """
            )
        )
    ).mappings().first()
    assert summary is not None
    return OverviewStat(
        user_count=int(summary["user_count"]),
        bike_count=int(summary["bike_count"]),
        today_order_count=int(summary["today_order_count"]),
        pending_fault_count=int(summary["pending_fault_count"]),
    )


@router.get("/user-tracks", response_model=list[TrackResponse])
async def user_tracks(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(10, ge=1, le=100),
) -> list[TrackResponse]:
    """当前用户最近 N 个已完成订单的起 / 终 / 轨迹点列表（供高德地图可视化）。"""
    rows = (
        await db.execute(
            text(
                """
                SELECT order_id, start_x, start_y, end_x, end_y, track
                FROM orders
                WHERE user_id = :uid AND status = 1 AND end_x IS NOT NULL AND end_y IS NOT NULL
                ORDER BY start_time DESC
                LIMIT :lim
                """
            ),
            {"uid": user.user_id, "lim": limit},
        )
    ).mappings().all()
    return [
        TrackResponse(
            order_id=r["order_id"],
            start=TrackPoint(x=float(r["start_x"]), y=float(r["start_y"])),
            end=TrackPoint(x=float(r["end_x"]), y=float(r["end_y"])),
            track=[TrackPoint(x=p[0], y=p[1]) for p in parse_track(r["track"])],
        )
        for r in rows
    ]


@router.get("/bike-tracks/{bike_id}", response_model=list[TrackResponse])
async def bike_tracks(
    bike_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(20, ge=1, le=200),
) -> list[TrackResponse]:
    """单车最近 N 个已完成订单的起 / 终 / 轨迹点列表（供高德地图可视化）。"""
    rows = (
        await db.execute(
            text(
                """
                SELECT order_id, start_x, start_y, end_x, end_y, track
                FROM orders
                WHERE bike_id = :bid AND status = 1
                  AND end_x IS NOT NULL AND end_y IS NOT NULL
                ORDER BY start_time DESC
                LIMIT :lim
                """
            ),
            {"bid": bike_id, "lim": limit},
        )
    ).mappings().all()
    return [
        TrackResponse(
            order_id=r["order_id"],
            start=TrackPoint(x=float(r["start_x"]), y=float(r["start_y"])),
            end=TrackPoint(x=float(r["end_x"]), y=float(r["end_y"])),
            track=[TrackPoint(x=p[0], y=p[1]) for p in parse_track(r["track"])],
        )
        for r in rows
    ]
