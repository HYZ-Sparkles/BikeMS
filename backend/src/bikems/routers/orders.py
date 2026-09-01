"""订单路由：``/orders`` 开锁 / 进行中订单恢复 / 轨迹上报（工单 05 起）。"""

from fastapi import APIRouter

router = APIRouter(prefix="/orders", tags=["orders"])
