"""Pydantic 请求 / 响应模型（随工单逐步充实）。

命名约定：
- 请求体：``XxxRequest``
- 响应体：``XxxResponse`` / ``XxxPublic``
- ORM 转出：``model_config = ConfigDict(from_attributes=True)``
"""

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


# ============================================================
# Auth
# ============================================================
class RegisterRequest(BaseModel):
    """注册请求体（注册仅开放普通用户）。"""

    username: str = Field(min_length=3, max_length=20)
    password: str = Field(min_length=6, max_length=128)


class LoginRequest(BaseModel):
    """登录请求体。"""

    username: str = Field(min_length=3, max_length=20)
    password: str = Field(min_length=1, max_length=128)


class TokenResponse(BaseModel):
    """JWT 令牌响应。"""

    access_token: str
    token_type: str = "bearer"


class ChangePasswordRequest(BaseModel):
    """修改密码请求体。"""

    old_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=6, max_length=128)


class UserPublic(BaseModel):
    """用户公开信息（不含密码哈希）。"""

    model_config = ConfigDict(from_attributes=True)

    user_id: int
    username: str
    balance: Decimal
    credit: int
    role: int
    created_at: datetime
    last_login: datetime | None


# ============================================================
# Users / Transactions
# ============================================================
class RechargeRequest(BaseModel):
    """充值请求体（任意正金额、最多两位小数）。

    max_digits=10 与 DECIMAL(10,2) 量程一致，但「余额累加后」仍可能溢出，
    由路由层把 DataError 翻译成 400（见 routers/users.py）。
    """

    amount: Decimal = Field(gt=0, max_digits=10, decimal_places=2)


class TransactionPublic(BaseModel):
    """单条交易流水（type 0 充值 / 1 消费；amount 正充值负消费）。"""

    model_config = ConfigDict(from_attributes=True)

    transaction_id: int
    type: int
    amount: Decimal
    related_id: int | None
    create_time: datetime


class TransactionPageResponse(BaseModel):
    """交易流水分页响应（固定按 create_time 倒序）。"""

    items: list[TransactionPublic]
    total: int
    page: int
    page_size: int


# ============================================================
# Sim mode（ADR 0008）
# ============================================================
class SimScales(BaseModel):
    """当前生效的四项时间刻度（秒），随全局模式取 normal / sim 值。"""

    free_duration: int = Field(description="免费时长（秒）")
    billing_unit: int = Field(description="计费单位（秒）")
    stationary_timeout: int = Field(description="静止超时（秒）")
    watchdog_interval: int = Field(description="watchdog 扫描间隔（秒）")


class SimStatusResponse(BaseModel):
    """全局模拟模式状态：查询与切换接口共用（切换返回翻转后的状态）。"""

    sim_mode: bool
    scales: SimScales


# ============================================================
# Bikes / Orders（工单 05）
# ============================================================

# ============================================================
# Stats（工单 11）
# ============================================================

# ============================================================
# Admin（工单 13）
# ============================================================
