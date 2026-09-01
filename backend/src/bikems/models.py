"""SQLModel 表模型，对应 sql/schema.sql 中的表（随工单逐步充实）。

命名约定：
- 整型主键自增用 ``int | None = Field(default=None, primary_key=True)``
- 落库时间由应用层写 naive UTC（见 bikems.timeutil）
- DECIMAL 字段通过 ``sa_column=Column(DECIMAL(...))`` 显式声明
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import DECIMAL, Column, SmallInteger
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
