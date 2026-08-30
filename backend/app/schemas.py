"""Pydantic 请求 / 响应模型，按业务域分块（auth / user / bike / order / stats）。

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
    """注册请求体。"""

    username: str = Field(min_length=3, max_length=50)
    password: str = Field(min_length=6, max_length=128)
    phone: str | None = Field(default=None, max_length=20)


class LoginRequest(BaseModel):
    """登录请求体。"""

    username: str = Field(min_length=3, max_length=50)
    password: str = Field(min_length=6, max_length=128)


class TokenResponse(BaseModel):
    """JWT 令牌响应。"""

    access_token: str
    token_type: str = "bearer"


class ChangePasswordRequest(BaseModel):
    """修改密码请求体。"""

    old_password: str = Field(min_length=6, max_length=128)
    new_password: str = Field(min_length=6, max_length=128)


# ============================================================
# User
# ============================================================
class UserPublic(BaseModel):
    """用户公开信息（不含密码哈希）。"""

    model_config = ConfigDict(from_attributes=True)

    user_id: int
    username: str
    phone: str | None
    balance: Decimal
    credit: int
    role: int
    created_at: datetime
    last_login: datetime | None


class BalanceResponse(BaseModel):
    """余额响应。"""

    balance: Decimal


class RechargeRequest(BaseModel):
    """充值请求体（区间 (0, 10000]）。"""

    amount: Decimal = Field(gt=0, le=10000)


class TransactionPublic(BaseModel):
    """单条交易流水。"""

    model_config = ConfigDict(from_attributes=True)

    trans_id: int
    user_id: int
    amount: Decimal
    type: int
    related_id: str | None
    create_time: datetime


class UserOrderStats(BaseModel):
    """用户骑行统计（来自视图 v_user_order_stats）。"""

    user_id: int
    username: str
    total_orders: int
    total_minutes: int
    total_fee: Decimal


# ============================================================
# Bike
# ============================================================
class BikePublic(BaseModel):
    """单车公开信息。"""

    model_config = ConfigDict(from_attributes=True)

    bike_id: str
    status: int
    current_x: float
    current_y: float
    create_time: datetime | None
    last_maintenance: datetime | None
    total_rides: int


class BikeNearby(BaseModel):
    """附近车辆（附带球面距离）。"""

    bike_id: str
    current_x: float
    current_y: float
    status: int
    distance_km: float


class BikeStatusItem(BaseModel):
    """车辆状态汇总（来自 v_bike_status_summary）。"""

    status: int
    cnt: int


# ============================================================
# Order
# ============================================================
class StartOrderRequest(BaseModel):
    """开始骑行请求体。"""

    bike_id: str = Field(min_length=1, max_length=32)


class CompleteOrderRequest(BaseModel):
    """结束骑行请求体。"""

    end_x: float
    end_y: float
    fault_description: str | None = Field(default=None, max_length=255)


class OrderPublic(BaseModel):
    """订单公开信息。"""

    model_config = ConfigDict(from_attributes=True)

    order_id: str
    user_id: int
    bike_id: str
    start_time: datetime
    end_time: datetime | None
    start_x: float
    start_y: float
    end_x: float | None
    end_y: float | None
    status: int


# ============================================================
# Stats
# ============================================================
class HeatmapPoint(BaseModel):
    """热力图网格点。"""

    grid_x: float
    grid_y: float
    order_count: int


class DailyStat(BaseModel):
    """每日订单统计（来自 v_daily_order_stats）。"""

    day: str  # yyyy-mm-dd
    order_count: int
    active_users: int


class OverviewStat(BaseModel):
    """系统总览聚合。"""

    user_count: int
    bike_count: int
    today_order_count: int
    pending_fault_count: int


class TrackPoint(BaseModel):
    """轨迹点：经度 / 纬度。"""

    x: float
    y: float


class TrackResponse(BaseModel):
    """轨迹响应（含起终点与中间点列表）。"""

    order_id: str
    start: TrackPoint | None
    end: TrackPoint | None
    track: list[TrackPoint]
