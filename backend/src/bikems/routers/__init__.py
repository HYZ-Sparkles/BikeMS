"""路由聚合：所有业务路由挂载到 ``/api/v1``（随工单逐步充实）。"""

from fastapi import APIRouter

from bikems.routers import auth

api_router = APIRouter()
api_router.include_router(auth.router)
