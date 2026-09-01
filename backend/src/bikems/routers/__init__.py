"""路由聚合：所有业务路由挂载到 ``/api/v1``（随工单逐步充实）。"""

from fastapi import APIRouter

from bikems.routers import admin, auth, bikes, orders, sim, stats, users

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(sim.router)
api_router.include_router(bikes.router)
api_router.include_router(orders.router)
api_router.include_router(stats.router)
api_router.include_router(admin.router)
