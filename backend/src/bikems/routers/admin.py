"""管理后台路由：``/admin`` 用户/车辆统计、任意用户流水查询（工单 13）。"""

from fastapi import APIRouter

router = APIRouter(prefix="/admin", tags=["admin"])
