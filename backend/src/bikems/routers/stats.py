"""统计分析路由：``/stats`` 运营总览 / 每日订单统计 / 骑行热力图（工单 11）。"""

from fastapi import APIRouter

router = APIRouter(prefix="/stats", tags=["stats"])
