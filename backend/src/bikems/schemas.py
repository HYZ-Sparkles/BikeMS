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
