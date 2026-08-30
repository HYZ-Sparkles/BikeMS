"""应用配置（pydantic-settings + .env）。

集中管理数据库 URL / JWT / 高德 Key。单例通过 ``get_settings()`` 提供。
"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """读取 .env 中的强类型配置。"""

    database_url: str
    jwt_secret: str
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 1440
    # 高德 Key 在前端地图展示时使用，后端暂作占位；不做强校验
    amap_key: str = "placeholder"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    """全局唯一 Settings 实例（lru_cache 保证）。"""
    return Settings()
