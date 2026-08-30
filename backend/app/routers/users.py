"""用户路由：``/users`` 余额 / 充值 / 交易 / 管理员用户管理。"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import get_current_user, require_admin
from app.database import get_db
from app.models import Order, Transaction, User
from app.schemas import (
    BalanceResponse,
    OrderPublic,
    RechargeRequest,
    TransactionPublic,
    UserOrderStats,
    UserPublic,
)

router = APIRouter(prefix="/users", tags=["users"])


# ============================================================
# 当前用户相关
# ============================================================
@router.get("/balance", response_model=BalanceResponse)
async def get_balance(
    user: Annotated[User, Depends(get_current_user)],
) -> BalanceResponse:
    """获取当前用户的余额。"""
    return BalanceResponse(balance=user.balance)


@router.post("/recharge", response_model=BalanceResponse, status_code=status.HTTP_201_CREATED)
async def recharge(
    req: RechargeRequest,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> BalanceResponse:
    """当前用户充值（amount ∈ (0, 10000]）。

    调用存储过程 ``sp_user_recharge`` 统一校验区间并写一条 type=1 流水。
    """
    try:
        await db.execute(
            text("CALL sp_user_recharge(:uid, :amt)"),
            {"uid": user.user_id, "amt": req.amount},
        )
        await db.commit()
    except Exception as exc:
        await db.rollback()
        raise HTTPException(status_code=400, detail=f"充值失败：{exc}") from exc

    # 复用 session 中已有的 user，重新从 DB 拉一次（expire_on_commit=False 时这点很重要）
    await db.refresh(user)
    return BalanceResponse(balance=user.balance)


@router.get("/transactions", response_model=list[TransactionPublic])
async def list_my_transactions(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(20, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> list[Transaction]:
    """查询当前用户的交易记录（默认最近 20 条，按 create_time 倒序）。"""
    rows = (
        (
            await db.execute(
                select(Transaction)
                .where(Transaction.user_id == user.user_id)
                .order_by(Transaction.create_time.desc())
                .offset(offset)
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    return list(rows)


@router.get("/me/stats", response_model=UserOrderStats)
async def my_order_stats(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> UserOrderStats:
    """当前用户骑行统计（来自视图 ``v_user_order_stats``）。"""
    row = (
        await db.execute(
            text(
                "SELECT user_id, username, total_orders, total_minutes, total_fee "
                "FROM v_user_order_stats WHERE user_id = :uid"
            ),
            {"uid": user.user_id},
        )
    ).mappings().first()
    if row is None:
        return UserOrderStats(
            user_id=user.user_id,
            username=user.username,
            total_orders=0,
            total_minutes=0,
            total_fee=0,
        )
    return UserOrderStats(**dict(row))


# ============================================================
# 管理员接口
# ============================================================
@router.get(
    "/list",
    response_model=list[UserPublic],
    dependencies=[Depends(require_admin)],
)
async def list_users(
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> list[User]:
    """管理员获取用户列表（分页）。"""
    rows = (await db.execute(select(User).offset(offset).limit(limit))).scalars().all()
    return list(rows)


@router.get(
    "/{user_id}",
    response_model=UserPublic,
    dependencies=[Depends(require_admin)],
)
async def get_user(
    user_id: int,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> User:
    """管理员按 ID 查用户。"""
    target = await db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="用户不存在")
    return target


@router.get(
    "/{user_id}/orders",
    response_model=list[OrderPublic],
    dependencies=[Depends(require_admin)],
)
async def get_user_orders(
    user_id: int,
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> list[Order]:
    """管理员查指定用户订单。"""
    rows = (
        (
            await db.execute(
                select(Order)
                .where(Order.user_id == user_id)
                .order_by(Order.start_time.desc())
                .offset(offset)
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    return list(rows)


@router.get(
    "/{user_id}/stats",
    response_model=UserOrderStats,
    dependencies=[Depends(require_admin)],
)
async def user_order_stats(
    user_id: int,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> UserOrderStats:
    """管理员查指定用户骑行统计。"""
    row = (
        await db.execute(
            text(
                "SELECT user_id, username, total_orders, total_minutes, total_fee "
                "FROM v_user_order_stats WHERE user_id = :uid"
            ),
            {"uid": user_id},
        )
    ).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="该用户暂无骑行记录")
    return UserOrderStats(**dict(row))
