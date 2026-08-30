"""单车路由：``/bikes`` 附近车辆 / 详情 / 骑行历史 / 状态汇总。"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import get_current_user
from app.database import get_db
from app.models import Bike, Order, User
from app.schemas import BikeNearby, BikePublic, BikeStatusItem, OrderPublic
from app.services import find_nearby_bikes

router = APIRouter(prefix="/bikes", tags=["bikes"])


@router.get("/nearby", response_model=list[BikeNearby])
async def nearby_bikes(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    lat: float = Query(..., description="纬度"),
    lng: float = Query(..., description="经度"),
    radius: float = Query(2.0, ge=0.1, le=20.0, description="搜索半径（km）"),
    limit: int = Query(50, ge=1, le=200),
) -> list[BikeNearby]:
    """查询 (lat, lng) 附近 status=0 的可用车辆，按距离升序。"""
    rows = await find_nearby_bikes(db, x=lng, y=lat, radius_km=radius, limit=limit)
    return [
        BikeNearby(
            bike_id=r["bike_id"],
            current_x=float(r["current_x"]),
            current_y=float(r["current_y"]),
            status=int(r["status"]),
            distance_km=float(r["distance_km"]),
        )
        for r in rows
    ]


@router.get("/status-summary", response_model=list[BikeStatusItem])
async def status_summary(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[BikeStatusItem]:
    """车辆状态汇总（来自视图 ``v_bike_status_summary``）。"""
    rows = (
        await db.execute(text("SELECT status, cnt FROM v_bike_status_summary ORDER BY status"))
    ).mappings().all()
    return [BikeStatusItem(status=int(r["status"]), cnt=int(r["cnt"])) for r in rows]


@router.get("/{bike_id}", response_model=BikePublic)
async def get_bike(
    bike_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Bike:
    """单车详情。"""
    bike = await db.get(Bike, bike_id)
    if not bike:
        raise HTTPException(status_code=404, detail="单车不存在")
    return bike


@router.get("/{bike_id}/history", response_model=list[OrderPublic])
async def bike_history(
    bike_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> list[Order]:
    """单车骑行历史（按 start_time 倒序）。"""
    rows = (
        (
            await db.execute(
                select(Order)
                .where(Order.bike_id == bike_id)
                .order_by(Order.start_time.desc())
                .offset(offset)
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    return list(rows)
