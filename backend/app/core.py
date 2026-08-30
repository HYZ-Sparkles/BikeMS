"""基础设施：JWT / 密码哈希 / 当前用户依赖。

暴露：
- ``hash_password`` / ``verify_password``（使用 bcrypt 原生 API，不依赖 passlib）
- ``create_access_token``
- ``get_current_user``（解析 Bearer Token，从 DB 取 User）
- ``require_admin``（role == 1 才放行）
"""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

import bcrypt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import get_db
from app.models import User

settings = get_settings()
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")

# bcrypt rounds（默认 12，未来可放 Settings）
_BCRYPT_ROUNDS: int = 12


def hash_password(plain: str) -> str:
    """使用 bcrypt 对明文密码进行哈希（rounds=12）。"""
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt(rounds=_BCRYPT_ROUNDS)).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    """校验明文与哈希是否匹配。"""
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except (ValueError, TypeError):
        # 哈希格式异常视为不通过
        return False


def create_access_token(subject: str) -> str:
    """生成 JWT，``subject`` 字段填用户 ID（字符串形式）。"""
    expire = datetime.now(UTC) + timedelta(minutes=settings.jwt_expire_minutes)
    payload: dict[str, Any] = {"sub": subject, "exp": expire}
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


async def get_current_user(
    token: Annotated[str, Depends(oauth2_scheme)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> User:
    """解析 Bearer Token 后从 DB 取 User；失败统一抛 401。"""
    cred_exc = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="无效的认证凭据",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
        )
        sub = payload.get("sub")
        if not sub:
            raise cred_exc
        user_id = int(sub)
    except (JWTError, ValueError, TypeError):
        raise cred_exc from None

    user = await db.get(User, user_id)
    if user is None:
        raise cred_exc
    return user


async def require_admin(
    user: Annotated[User, Depends(get_current_user)],
) -> User:
    """要求 ``user.role == 1``，否则 403。"""
    if user.role != 1:
        raise HTTPException(status_code=403, detail="需要管理员权限")
    return user
