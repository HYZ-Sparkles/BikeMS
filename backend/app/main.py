"""BikeMS FastAPI 入口。

- 配置 CORS（开发期全放开，生产期应限定 origin）
- lifespan 启动时调用 ``init_db``（仅在表未建时创建）
- 挂载所有路由到 ``/api/v1``
- 提供 ``/health`` 健康检查
- 启动时初始化 loguru：控制台 INFO + 按日期分文件按级别落盘
"""

import sys
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from loguru import logger

from app.config import get_settings
from app.database import init_db
from app.routers import api_router

settings = get_settings()

LOG_DIR = Path(__file__).resolve().parent.parent / "logs"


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
    """启动钩子：日志 + 可选建表。"""
    _configure_logging()
    logger.info(f"BikeMS starting at {datetime.now().isoformat(timespec='seconds')}")
    await init_db()
    yield
    logger.info("BikeMS shutting down")


app = FastAPI(
    title="BikeMS",
    version="0.1.0",
    description="共享单车数据库管理系统 API (FastAPI + PostgreSQL)",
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
