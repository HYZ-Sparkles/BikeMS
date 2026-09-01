"""车辆路由：``/bikes`` 附近检索 / 车辆详情（工单 05）。

附近检索走存储函数 ``nearby_bikes``（bounding box 预过滤 + haversine 精算，业务
口径落在数据库层）；检索半径在路由层钳制到 100~5000 米。车辆状态四态语义：
0 正常 / 1 骑行中 / 2 故障 / 3 报废。
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from bikems.core import get_current_user
from bikems.database import get_db
from bikems.models import Bike, User
from bikems.schemas import BikePublic, NearbyBikePublic

router = APIRouter(prefix="/bikes", tags=["bikes"])

# 检索半径边界（米）：越界一律钳制进边界（而非 422），前端调参更宽容
_RADIUS_MIN_M = 100
_RADIUS_MAX_M = 5000


@router.get("/nearby", response_model=list[NearbyBikePublic])
async def nearby_bikes(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    x: float = Query(description="检索圆心经度（GCJ-02）"),
    y: float = Query(description="检索圆心纬度（GCJ-02）"),
    radius_m: int = Query(default=1000, description="检索半径（米），越界钳制到 100~5000"),
) -> list[NearbyBikePublic]:
    """附近车辆检索：仅正常车辆，按距离升序最多 50 辆。"""
    radius = min(max(radius_m, _RADIUS_MIN_M), _RADIUS_MAX_M)
    rows = (
        await db.execute(
            text("SELECT * FROM nearby_bikes(:x, :y, :r)"),
            {"x": x, "y": y, "r": radius},
        )
    ).mappings().all()
    return [NearbyBikePublic(**row) for row in rows]


@router.get("/{bike_id}", response_model=BikePublic)
async def bike_detail(
    bike_id: int,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Bike:
    """车辆详情（详情弹窗数据源）；不存在返回 404。"""
    bike = await db.get(Bike, bike_id)
    if bike is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="车辆不存在")
    return bike
