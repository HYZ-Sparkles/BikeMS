"""车辆路由：``/bikes`` 附近检索 / 车辆详情（工单 05）。"""

from fastapi import APIRouter

router = APIRouter(prefix="/bikes", tags=["bikes"])
