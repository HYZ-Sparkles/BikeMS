"""BikeMS FastAPI 入口。

- 配置 CORS（开发期全放开，生产期应限定 origin）
- 启动时初始化 loguru：控制台 INFO + 按日期分文件按级别落盘（仓库根 logs/）
- 挂载所有路由到 ``/api/v1``；提供 ``/health`` 健康检查
- lifespan 挂载自动锁车 watchdog 后台任务（工单 07）
"""

import asyncio
import sys
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from loguru import logger

from bikems.routers import api_router
from bikems.watchdog import run_watchdog

_REPO_ROOT = Path(__file__).resolve().parents[3]
LOG_DIR = _REPO_ROOT / "logs"


def _configure_logging() -> None:
    """初始化 loguru：stderr (INFO+) + 按日期目录分级别文件。"""
    logger.remove()
    logger.add(
        sys.stderr,
        level="INFO",
        enqueue=True,
        format="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | "
        "<level>{level:<8}</level> | "
        "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> | "
        "{message}",
    )
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    for level in ("DEBUG", "INFO", "WARNING", "ERROR"):
        logger.add(
            str(LOG_DIR / "{time:YYYY-MM-DD}" / f"{level}.log"),
            level=level,
            rotation="00:00",
            retention="14 days",
            encoding="utf-8",
            enqueue=True,
            filter=lambda record, lvl=level: record["level"].name == lvl,
            format="{time:YYYY-MM-DD HH:mm:ss} | {level:<8} | {name}:{function}:{line} | {message}",
        )


@asynccontextmanager
async def lifespan(_: FastAPI):
    """启动钩子（表结构由 sql/ 脚本管理，启动不建表）。

    自动锁车 watchdog 随应用启动（扫描间隔随模式经 get_config 每轮重读），
    关闭时取消任务并等待收尾（测试中每个 TestClient 生命周期都会走一遍）。
    """
    _configure_logging()
    watchdog_task = asyncio.create_task(run_watchdog(), name="watchdog")
    logger.info("BikeMS starting")
    try:
        yield
    finally:
        watchdog_task.cancel()
        with suppress(asyncio.CancelledError):
            await watchdog_task
        logger.info("BikeMS shutting down")


app = FastAPI(
    title="BikeMS",
    version="0.1.0",
    description="共享单车管理系统 API (FastAPI + PostgreSQL)",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # 生产环境应限定域名
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix="/api/v1")


@app.get("/health")
async def health() -> dict[str, str]:
    """健康检查。"""
    return {"status": "ok", "service": "BikeMS"}
