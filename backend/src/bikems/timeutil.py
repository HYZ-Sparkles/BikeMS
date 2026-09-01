"""时间约定：全库统一使用 naive UTC。

JWT 的 iat/exp 是 UTC 时间戳；pwd_changed_at 等落库时间一律由应用层写入
naive UTC（数据库服务器时区为 +08，若用 DB now() 默认值与 iat 比对会差 8 小时）。
"""

from datetime import UTC, datetime


def utcnow_naive() -> datetime:
    """当前时刻的 naive UTC 表示（用于落库与比较）。"""
    return datetime.now(UTC).replace(tzinfo=None)
