"""SQLModel 表模型，对应 sql/schema.sql 中的 5 张表。

命名约定：
- 整型主键自增用 ``int | None = Field(default=None, primary_key=True)``
- 时间戳 ``created_at`` 等默认用 ``datetime.utcnow``
- DECIMAL 字段通过 ``sa_column=Column(DECIMAL(...))`` 显式声明
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import DECIMAL, Column, SmallInteger, Text
from sqlmodel import Field, SQLModel


class User(SQLModel, table=True):
    """用户表（普通用户 / 管理员 role=0/1）。"""

    __tablename__ = "users"

    user_id: int | None = Field(default=None, primary_key=True)
    username: str = Field(unique=True, index=True, max_length=50)
    password: str = Field(max_length=255)
    phone: str | None = Field(default=None, max_length=20)
    balance: Decimal = Field(default=Decimal("0"), sa_column=Column(DECIMAL(10, 2)))
    credit: int = Field(default=100, ge=0, le=200)
    role: int = Field(default=0, ge=0, le=1)
    created_at: datetime | None = Field(default_factory=datetime.utcnow)
    last_login: datetime | None = None


class Bike(SQLModel, table=True):
    """单车表（状态 0=正常 1=骑行中 2=故障 3=报废）。"""

    __tablename__ = "bikes"

    bike_id: str = Field(primary_key=True, max_length=32)
    status: int = Field(default=0, ge=0, le=3, sa_column=Column(SmallInteger))
    current_x: float
    current_y: float
    create_time: datetime | None = Field(default_factory=datetime.utcnow)
    last_maintenance: datetime | None = None
    total_rides: int = Field(default=0)


class Order(SQLModel, table=True):
    """订单表。duration/fee 不冗余存储，由应用层 / 触发器当场计算。"""

    __tablename__ = "orders"

    order_id: str = Field(primary_key=True, max_length=32)
    user_id: int = Field(foreign_key="users.user_id", index=True)
    bike_id: str = Field(foreign_key="bikes.bike_id", index=True)
    start_time: datetime
    end_time: datetime | None = None
    start_x: float
    start_y: float
    end_x: float | None = None
    end_y: float | None = None
    track: str | None = Field(default=None, sa_column=Column(Text))
    status: int = Field(default=0, ge=0, le=2)  # 0=进行中 1=已完成 2=异常


class Fault(SQLModel, table=True):
    """故障报修表。"""

    __tablename__ = "faults"

    report_id: int | None = Field(default=None, primary_key=True)
    bike_id: str = Field(foreign_key="bikes.bike_id", index=True)
    user_id: int | None = Field(default=None, foreign_key="users.user_id")
    description: str = Field(max_length=255)
    report_time: datetime | None = Field(default_factory=datetime.utcnow)
    status: int = Field(default=0, ge=0, le=1)  # 0=待处理 1=已处理
    handle_time: datetime | None = None


class Transaction(SQLModel, table=True):
    """交易流水（type=1 充值 / type=2 消费）。"""

    __tablename__ = "transactions"

    trans_id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.user_id", index=True)
    amount: Decimal = Field(sa_column=Column(DECIMAL(10, 2)))
    type: int  # 1=充值 2=消费
    related_id: str | None = Field(default=None, max_length=32)
    create_time: datetime | None = Field(default_factory=datetime.utcnow)
