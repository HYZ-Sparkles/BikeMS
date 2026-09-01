"""认证路由：``/auth`` 注册 / 登录 / 个人信息 / 修改密码。

注册仅开放普通用户（role=0）；管理员由 scripts/register_admin.py 注册。
退出登录为前端清除登录态（JWT 无状态，无服务端登出）。
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from bikems.core import (
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from bikems.database import get_db
from bikems.models import User
from bikems.schemas import (
    ChangePasswordRequest,
    LoginRequest,
    RegisterRequest,
    TokenResponse,
    UserPublic,
)
from bikems.timeutil import utcnow_naive

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=UserPublic, status_code=status.HTTP_201_CREATED)
async def register(
    req: RegisterRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> User:
    """注册新用户（用户名 3~20 字符、全局唯一；并发撞唯一约束同样返回 409）。"""
    exists = (
        await db.execute(select(User).where(User.username == req.username))
    ).scalar_one_or_none()
    if exists:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="用户名已存在")

    user = User(username=req.username, password=hash_password(req.password))
    db.add(user)
    try:
        await db.commit()
    except IntegrityError:
        # 先查后插存在竞态：并发重名注册由 UNIQUE 约束兜底
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="用户名已存在"
        ) from None
    await db.refresh(user)
    return user


@router.post("/login", response_model=TokenResponse)
async def login(
    req: LoginRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TokenResponse:
    """登录校验，返回 JWT；成功时更新 last_login。"""
    user = (
        await db.execute(select(User).where(User.username == req.username))
    ).scalar_one_or_none()
    if not user or not verify_password(req.password, user.password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户名或密码错误")

    user.last_login = utcnow_naive()
    db.add(user)
    await db.commit()
    return TokenResponse(access_token=create_access_token(str(user.user_id)))


@router.get("/profile", response_model=UserPublic)
async def profile(
    user: Annotated[User, Depends(get_current_user)],
) -> User:
    """获取当前登录用户信息（个人信息卡数据源）。"""
    return user


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    req: ChangePasswordRequest,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    """修改密码：验证原密码，更新哈希并推进 pwd_changed_at（吊销全部既有登录态）。"""
    if not verify_password(req.old_password, user.password):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="原密码错误")

    user.password = hash_password(req.new_password)
    user.pwd_changed_at = utcnow_naive()
    db.add(user)
    await db.commit()
    return None
