"""基础设施：JWT / 密码哈希 / 当前用户依赖。

- ``hash_password`` / ``verify_password``（bcrypt 原生 API）
- ``create_access_token``：JWT 含 iat（签发时刻）与 exp（24 小时）
- ``get_current_user``：解析 Bearer Token，校验签发时刻不早于
  pwd_changed_at——修改密码后全部既有登录态立即失效（ADR 0007）
- ``require_admin``：role == 1 才放行
"""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

import bcrypt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from sqlalchemy.ext.asyncio import AsyncSession

from bikems.config import get_settings
from bikems.database import get_db
from bikems.models import User

settings = get_settings()
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")

_BCRYPT_ROUNDS: int = 12


def hash_password(plain: str) -> str:
    """使用 bcrypt 对明文密码进行哈希（rounds=12）。"""
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt(rounds=_BCRYPT_ROUNDS)).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    """校验明文与哈希是否匹配。"""
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def create_access_token(subject: str) -> str:
    """生成 JWT；iat 为浮点 UTC 时间戳（微秒精度，与 pwd_changed_at 严格可比），exp 24 小时。"""
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": subject,
        "iat": now.timestamp(),
        "exp": now + timedelta(minutes=settings.jwt_expire_minutes),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def _iat_naive_utc(payload: dict[str, Any]) -> datetime | None:
    """从 JWT payload 取 iat 并转为 naive UTC；缺失返回 None。"""
    iat = payload.get("iat")
    if not isinstance(iat, (int, float)):
        return None
    return datetime.fromtimestamp(iat, tz=UTC).replace(tzinfo=None)


async def get_current_user(
    token: Annotated[str, Depends(oauth2_scheme)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> User:
    """解析 Bearer Token 后从 DB 取 User；失败统一抛 401。

    登录态失效条件（除签名/过期外）：签发时刻早于 pwd_changed_at。
    """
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

    iat = _iat_naive_utc(payload)
    if iat is None or iat < user.pwd_changed_at:
        # 改密后签发的旧登录态一律失效
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="登录态已失效，请重新登录",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


async def require_admin(
    user: Annotated[User, Depends(get_current_user)],
) -> User:
    """要求 ``user.role == 1``，否则 403。"""
    if user.role != 1:
        raise HTTPException(status_code=403, detail="需要管理员权限")
    return user
