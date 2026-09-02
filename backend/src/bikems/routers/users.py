"""用户路由：``/users`` 余额充值 / 我的交易流水 / 我的报修记录（工单 08）。

充值走存储过程 ``recharge``（业务规则落在数据库层）；时间由应用层传
naive UTC（见 bikems.timeutil），流水查询的日期区间同样按 naive UTC 理解。
"""

from datetime import date, datetime, time, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from bikems.core import get_current_user
from bikems.database import get_db
from bikems.models import Transaction, User
from bikems.schemas import (
    FaultPublic,
    RechargeRequest,
    TransactionPageResponse,
    UserPublic,
)
from bikems.timeutil import utcnow_naive

router = APIRouter(prefix="/users", tags=["users"])


async def paginate_transactions(
    db: AsyncSession,
    *,
    user_id: int,
    type_: int | None,
    start_date: date | None,
    end_date: date | None,
    page: int,
    page_size: int,
) -> TransactionPageResponse:
    """交易流水分页查询（「我的流水」与管理员对账共用同一口径）。

    固定时间倒序、同刻按 id 倒序兜底；type / 日期区间筛选；日期按 naive UTC
    理解：下界当日零点（左闭）、上界次日零点（右开，含 end_date 当天全天）。
    """
    conds = [Transaction.user_id == user_id]
    if type_ is not None:
        conds.append(Transaction.type == type_)
    if start_date is not None:
        conds.append(Transaction.create_time >= datetime.combine(start_date, time.min))
    if end_date is not None:
        conds.append(
            Transaction.create_time
            < datetime.combine(end_date + timedelta(days=1), time.min)
        )

    total = (
        await db.execute(select(func.count()).select_from(Transaction).where(*conds))
    ).scalar_one()

    rows = (
        await db.execute(
            select(Transaction)
            .where(*conds)
            .order_by(Transaction.create_time.desc(), Transaction.transaction_id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars()
    return TransactionPageResponse(
        items=list(rows), total=total, page=page, page_size=page_size
    )


@router.post("/me/recharge", response_model=UserPublic)
async def recharge(
    req: RechargeRequest,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> User:
    """充值（模拟支付、即时到账）：存储过程更新余额并记一笔充值流水。"""
    try:
        await db.execute(
            text("CALL recharge(:uid, :amt, :ts)"),
            {"uid": user.user_id, "amt": req.amount, "ts": utcnow_naive()},
        )
    except DBAPIError as exc:
        # 单笔校验只约束位数，余额累加后仍可能超出 DECIMAL(10,2) 量程。
        # 新版 asyncpg 把溢出映射为方言通用 Error 而非 DataError，原始 SQLSTATE
        # 挂在 orig 上（22003 = numeric_value_out_of_range），据此判定跨版本稳定
        if getattr(exc.orig, "sqlstate", None) != "22003":
            raise
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="充值金额过大"
        ) from None
    await db.commit()
    # expire_on_commit=False：提交后不刷新会把旧余额返回给前端
    await db.refresh(user)
    return user


@router.get("/me/transactions", response_model=TransactionPageResponse)
async def my_transactions(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    page: int = Query(default=1, ge=1, description="页码，从 1 开始"),
    page_size: int = Query(default=10, ge=1, le=100, description="每页条数"),
    # type 是 Python 保留字，外部参数名仍叫 type
    type_: int | None = Query(default=None, alias="type", ge=0, le=1),
    start_date: date | None = Query(default=None, description="起始日期（含）"),
    end_date: date | None = Query(default=None, description="结束日期（含）"),
) -> TransactionPageResponse:
    """我的交易流水：时间倒序分页，支持类型与日期区间筛选（只看自己）。"""
    return await paginate_transactions(
        db,
        user_id=user.user_id,
        type_=type_,
        start_date=start_date,
        end_date=end_date,
        page=page,
        page_size=page_size,
    )


@router.get("/me/faults", response_model=list[FaultPublic])
async def my_faults(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[FaultPublic]:
    """我的报修记录（工单 08）：车辆、故障类型、描述、提交时间、处理状态。

    与信用分加分一一对应（ADR 0001：报修记录即加分流水，不另建变动表），按
    提交时间倒序；不分页——加分来源唯一，单人报修量天然有限（对比流水 / 骑行
    记录的海量行）。管理员不骑行，正常无数据。
    """
    rows = (
        await db.execute(
            text(
                "SELECT fault_id, bike_id, fault_type, description, create_time,"
                " status, handled_time FROM faults WHERE user_id = :uid"
                " ORDER BY create_time DESC, fault_id DESC"
            ),
            {"uid": user.user_id},
        )
    ).mappings().all()
    return [FaultPublic.model_validate(dict(r)) for r in rows]
