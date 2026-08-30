"""API 路由汇总：main.py 通过 ``api_router`` 一次性挂载。"""

from fastapi import APIRouter

from app.routers import auth, bikes, orders, stats, users

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(bikes.router)
api_router.include_router(orders.router)
api_router.include_router(stats.router)

__all__ = ["api_router"]
