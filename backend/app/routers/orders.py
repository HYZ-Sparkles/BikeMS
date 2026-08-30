"""订单路由：``/orders`` 开始骑行 / 结束骑行 / 当前订单 / 历史 / 详情。"""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import get_current_user
from app.database import get_db
from app.models import Bike, Fault, Order, User
from app.schemas import CompleteOrderRequest, OrderPublic, StartOrderRequest
from app.services import calc_fee

router = APIRouter(prefix="/orders", tags=["orders"])


def _now() -> datetime:
    """获取当前 UTC 时间（naive）。orders.start_time/end_time 列是 TIMESTAMP WITHOUT TIME ZONE。"""
    return datetime.utcnow()


@router.post("", response_model=OrderPublic, status_code=status.HTTP_201_CREATED)
async def start_order(
    req: StartOrderRequest,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Order:
    """开始骑行：插入订单 + 单车置为骑行中。

    余额与车辆状态由应用层先做一次快速预校验，给出友好中文错误；
    DB 触发器 ``trigger_before_order_insert`` 作为最终防线。
    """
    bike = await db.get(Bike, req.bike_id)
    if not bike:
        raise HTTPException(status_code=404, detail="单车不存在")
    if bike.status != 0:
        raise HTTPException(
            status_code=400,
            detail=f"车辆不可用：当前状态 {bike.status}（0-正常 1-骑行中 2-故障 3-报废）",
        )
    if user.balance < 1:
        raise HTTPException(
            status_code=400,
            detail=f"余额不足：当前 {user.balance} 元，开始骑行至少需要 1 元",
        )

    # 检查当前用户是否已有进行中订单（防御：业务上允许一人一单，未做强约束）
    existing = (
        await db.execute(select(Order).where(Order.user_id == user.user_id, Order.status == 0))
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=400, detail=f"已有进行中订单 {existing.order_id}，请先结束")

    start_time = _now()
    order = Order(
        order_id=uuid.uuid4().hex,
        user_id=user.user_id or 0,
        bike_id=req.bike_id,
        start_time=start_time,
        start_x=bike.current_x,
        start_y=bike.current_y,
        status=0,
    )

    # 关键顺序：先 INSERT order（触发 trigger_before_order_insert 检查 bike.status=0），
    # 再修改 bike.status=1。否则 SQLAlchemy 在 commit 时可能先发 bikes UPDATE，
    # 会让触发器看到 bike=1 而拒绝订单。
    db.add(order)
    await db.flush()

    bike.status = 1  # 骑行中
    db.add(bike)

    await db.commit()
    await db.refresh(order)
    logger.info(f"order start: user={user.user_id} bike={req.bike_id} order={order.order_id}")
    return order


@router.post("/{order_id}/complete", response_model=OrderPublic)
async def complete_order(
    order_id: str,
    req: CompleteOrderRequest,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Order:
    """结束骑行：补齐 end_time/end_x/end_y/status=1，
    触发 ``trigger_after_order_complete`` 自动：扣费 / 写流水 / 车辆复位。

    可选：若 ``fault_description`` 非空，插入 faults 报修（触发 ``trigger_after_fault_report``）。
    """
    order = await db.get(Order, order_id)
    if not order:
        raise HTTPException(status_code=404, detail="订单不存在")
    if order.user_id != user.user_id:
        raise HTTPException(status_code=403, detail="无权操作他人订单")
    if order.status != 0:
        raise HTTPException(status_code=400, detail=f"订单已结束（status={order.status}）")

    end_time = _now()
    fee = calc_fee(order.start_time, end_time)

    order.end_time = end_time
    order.end_x = req.end_x
    order.end_y = req.end_y
    order.status = 1

    bike = await db.get(Bike, order.bike_id)
    if bike is not None:
        bike.current_x = req.end_x
        bike.current_y = req.end_y
        bike.status = 0  # 恢复可借
        bike.total_rides = (bike.total_rides or 0) + 1

    # Python 层同步扣减 + 写流水（与触发器逻辑一致；最终由触发器完成）
    user.balance = (user.balance or Decimal("0")) - fee
    if req.fault_description:
        fault = Fault(
            bike_id=order.bike_id,
            user_id=user.user_id,
            description=req.fault_description,
        )
        db.add(fault)

    db.add_all([order, bike, user])
    await db.commit()
    await db.refresh(order)
    logger.info(f"order complete: order={order_id} fee={fee} fault={bool(req.fault_description)}")
    return order


@router.get("/current", response_model=OrderPublic | None)
async def current_order(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Order | None:
    """当前用户当前进行中的订单（若有）。"""
    return (
        await db.execute(select(Order).where(Order.user_id == user.user_id, Order.status == 0))
    ).scalar_one_or_none()


@router.get("/history", response_model=list[OrderPublic])
async def order_history(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> list[Order]:
    """当前用户订单历史（按 start_time 倒序）。"""
    rows = (
        (
            await db.execute(
                select(Order)
                .where(Order.user_id == user.user_id)
                .order_by(Order.start_time.desc())
                .offset(offset)
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    return list(rows)


@router.get("/{order_id}", response_model=OrderPublic)
async def get_order(
    order_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Order:
    """订单详情。仅订单所属用户可查看。"""
    order = await db.get(Order, order_id)
    if not order:
        raise HTTPException(status_code=404, detail="订单不存在")
    if order.user_id != user.user_id:
        raise HTTPException(status_code=403, detail="无权查看他人订单")
    return order
