"""应用配置（pydantic-settings + .env）。

.env 位于仓库根目录（backend 上一级）；CWD 下的 .env 优先级更高以便本地覆盖。
"""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

_REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """读取 .env 中的强类型配置。"""

    database_url: str
    jwt_secret: str
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 1440  # 24 小时登录态

    model_config = SettingsConfigDict(
        env_file=(_REPO_ROOT / ".env", ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    """全局唯一 Settings 实例（lru_cache 保证）。"""
    return Settings()
