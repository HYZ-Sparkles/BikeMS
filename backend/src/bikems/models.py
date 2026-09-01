"""SQLModel 表模型，对应 sql/schema.sql 中的表（随工单逐步充实）。

命名约定：
- 整型主键自增用 ``int | None = Field(default=None, primary_key=True)``
- 落库时间由应用层写 naive UTC（见 bikems.timeutil）
- DECIMAL 字段通过 ``sa_column=Column(DECIMAL(...))`` 显式声明
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import DECIMAL, Column, SmallInteger
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel

from bikems.timeutil import utcnow_naive


class User(SQLModel, table=True):
    """用户表（普通用户 role=0 / 管理员 role=1）。"""

    __tablename__ = "users"

    user_id: int | None = Field(default=None, primary_key=True)
    username: str = Field(unique=True, index=True, max_length=20)
    password: str = Field(max_length=255)
    balance: Decimal = Field(default=Decimal("0"), sa_column=Column(DECIMAL(10, 2), nullable=False))
    credit: int = Field(default=100, sa_column=Column(SmallInteger, nullable=False))
    role: int = Field(default=0, sa_column=Column(SmallInteger, nullable=False))
    pwd_changed_at: datetime = Field(default_factory=utcnow_naive, nullable=False)
    created_at: datetime = Field(default_factory=utcnow_naive, nullable=False)
    last_login: datetime | None = Field(default=None)


class Bike(SQLModel, table=True):
    """车辆表（状态四态：0 正常 / 1 骑行中 / 2 故障 / 3 报废）。"""

    __tablename__ = "bikes"

    bike_id: int | None = Field(default=None, primary_key=True)
    status: int = Field(default=0, sa_column=Column(SmallInteger, nullable=False))
    current_x: float | None = Field(default=None)
    current_y: float | None = Field(default=None)
    total_rides: int = Field(default=0, nullable=False)
    last_maintenance: datetime | None = Field(default=None)
    created_at: datetime = Field(default_factory=utcnow_naive, nullable=False)


class Order(SQLModel, table=True):
    """订单表（状态三态：0 进行中 / 1 已完成 / 2 异常/待支付，ADR 0004）。"""

    __tablename__ = "orders"

    order_id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.user_id", nullable=False)
    bike_id: int = Field(foreign_key="bikes.bike_id", nullable=False)
    status: int = Field(default=0, sa_column=Column(SmallInteger, nullable=False))
    start_time: datetime = Field(nullable=False)
    start_location_x: float = Field(nullable=False)
    start_location_y: float = Field(nullable=False)
    end_time: datetime | None = Field(default=None)
    end_location_x: float | None = Field(default=None)
    end_location_y: float | None = Field(default=None)
    # track 承载轨迹与实时位置（历史订单一律 NULL，ADR 0003）
    track: dict | None = Field(default=None, sa_column=Column(JSONB))
    # distance 为结算产物（米，ADR 0005）
    distance: int | None = Field(default=None)


class Transaction(SQLModel, table=True):
    """交易流水（type 0 充值 / 1 消费；amount 正充值负消费）。"""

    __tablename__ = "transactions"

    transaction_id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.user_id", nullable=False)
    type: int = Field(sa_column=Column(SmallInteger, nullable=False))
    amount: Decimal = Field(sa_column=Column(DECIMAL(10, 2), nullable=False))
    # 消费流水关联的订单；充值为 NULL
    related_id: int | None = Field(default=None, foreign_key="orders.order_id")
    create_time: datetime = Field(default_factory=utcnow_naive, nullable=False)


class Fault(SQLModel, table=True):
    """故障报修（fault_type 0 刹车 / 1 轮胎 / 2 车锁 / 3 其他；status 0 待处理 / 1 已处理）。

    工单 11 只立表承载统计（待处理报修数），业务流与触发器在工单 08 充实。
    user_id 对用户 SET NULL：用户删除后保留故障历史。
    """

    __tablename__ = "faults"

    fault_id: int | None = Field(default=None, primary_key=True)
    bike_id: int = Field(foreign_key="bikes.bike_id", nullable=False)
    user_id: int | None = Field(default=None, foreign_key="users.user_id")
    fault_type: int = Field(sa_column=Column(SmallInteger, nullable=False))
    description: str | None = Field(default=None, max_length=500)
    status: int = Field(default=0, sa_column=Column(SmallInteger, nullable=False))
    # 报修 / 处理时刻由业务写入方显式给定，不给默认值
    create_time: datetime = Field(nullable=False)
    handled_time: datetime | None = Field(default=None)
