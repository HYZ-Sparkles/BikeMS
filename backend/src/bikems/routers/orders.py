"""订单路由：``/orders`` 开锁 / 进行中订单恢复 / 轨迹上报（工单 05）。

开锁走存储过程 ``start_ride``（插入进行中订单 + 车辆置骑行中），五项业务校验由
trg_orders_before_insert 触发器在 INSERT 前完成，触发器 RAISE（P0001）翻译为
400 + 异常原文；并发重复开锁（同人/同车）由唯一部分索引兜底（23505），按约束名
映射 409 文案。

轨迹 JSON 结构（ADR 0003，存 orders.track JSONB；models.py 不描述结构）：
    [[x, y, "ts"], ...]
- 三元组数组：经度、纬度（GCJ-02）、上报时刻（服务端 naive UTC，格式
  ``%Y-%m-%dT%H:%M:%S``）
- 按上报顺序追加，尾点即骑行中车辆实时位置；历史订单 track 一律 NULL
- 单订单上限 2000 点（代码字面量，JSONB 追加是整行重写，上限控制行膨胀）：
  已满后不再追加，接口返回 200 + appended=false
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from bikems.core import get_current_user
from bikems.database import get_db
from bikems.models import Order, User
from bikems.schemas import (
    OrderPublic,
    TrackPointRequest,
    TrackReportResponse,
    UnlockRequest,
)
from bikems.timeutil import utcnow_naive

router = APIRouter(prefix="/orders", tags=["orders"])

# 轨迹点数上限（代码字面量，不入 app_config）
_TRACK_MAX_POINTS = 2000
# 上报时刻文本格式（naive UTC）
_TRACK_TS_FORMAT = "%Y-%m-%dT%H:%M:%S"

# 唯一部分索引（schema.sql）→ 409 文案：触发器之外的第二道防线
_UNIQUE_VIOLATION_MESSAGES = {
    "uq_orders_user_inprogress": "已有进行中订单",
    "uq_orders_bike_inprogress": "该车辆已被开锁",
}


def _pg_message(exc: DBAPIError) -> str:
    """取数据库异常的原始消息文本。

    SQLAlchemy 的 asyncpg 适配层会包装原生异常（str 带 ``<class '...'>: `` 前缀），
    原生异常经 __cause__ 链取回其 message；取不到时剥掉前缀兜底。
    """
    message = getattr(getattr(exc.orig, "__cause__", None), "message", None)
    if message:
        return message
    return str(exc.orig).rsplit(">: ", 1)[-1]


def _unique_constraint_name(exc: DBAPIError) -> str:
    """取唯一冲突的约束名：原生 asyncpg 属性优先，包装文本兜底。"""
    name = getattr(getattr(exc.orig, "__cause__", None), "constraint_name", None)
    if name:
        return name
    wrapped = str(exc.orig)
    for candidate in _UNIQUE_VIOLATION_MESSAGES:
        if candidate in wrapped:
            return candidate
    return ""


async def _get_inprogress_order(db: AsyncSession, user_id: int) -> Order | None:
    """取该用户当前进行中订单（status=0，每人至多一单）；无则 None。"""
    return (
        await db.execute(
            select(Order)
            .where(Order.user_id == user_id, Order.status == 0)
            .order_by(Order.order_id.desc())
        )
    ).scalars().first()


@router.post("/unlock", response_model=OrderPublic, status_code=status.HTTP_201_CREATED)
async def unlock(
    req: UnlockRequest,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Order:
    """开锁（开始骑行）：CALL start_ride 插入进行中订单并把车辆置为骑行中。"""
    try:
        await db.execute(
            text("CALL start_ride(:uid, :bid, :x, :y, :ts)"),
            {
                "uid": user.user_id,
                "bid": req.bike_id,
                "x": req.x,
                "y": req.y,
                "ts": utcnow_naive(),
            },
        )
    except DBAPIError as exc:
        sqlstate = getattr(exc.orig, "sqlstate", None)
        await db.rollback()  # 失败即放弃整个事务，连接归还前必须清干净
        if sqlstate == "23505":
            # 并发重复开锁被唯一部分索引兜底：按约束名给可读文案
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=_UNIQUE_VIOLATION_MESSAGES.get(
                    _unique_constraint_name(exc), "订单冲突，请重试"
                ),
            ) from None
        if sqlstate == "P0001":
            # 触发器五项校验拒绝：detail 直接用异常原文（具体中文原因）
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=_pg_message(exc)
            ) from None
        raise
    await db.commit()
    return await _get_inprogress_order(db, user.user_id)


@router.get("/me/current", response_model=OrderPublic | None)
async def my_current_order(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Order | None:
    """当前用户进行中订单（骑行面板重进恢复的数据源）；无则返回 null。"""
    return await _get_inprogress_order(db, user.user_id)


@router.post("/{order_id}/track", response_model=TrackReportResponse)
async def report_track(
    order_id: int,
    req: TrackPointRequest,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TrackReportResponse:
    """轨迹单点上报：JSONB 追加三元组（时间用服务端 naive UTC）。

    仅本人的进行中订单可上报（不存在 404 / 非本人 403 / 非进行中 409）；
    已满 2000 点则不再追加（200 + appended=false），前端不因上限报错断流。
    """
    order = await db.get(Order, order_id)
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="订单不存在")
    if order.user_id != user.user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="仅本人订单可上报轨迹")
    if order.status != 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="订单不在进行中，无法上报轨迹"
        )

    current = (
        await db.execute(
            text(
                "SELECT jsonb_array_length(COALESCE(track, '[]'::jsonb))"
                " FROM orders WHERE order_id = :oid"
            ),
            {"oid": order_id},
        )
    ).scalar_one()
    if current >= _TRACK_MAX_POINTS:
        return TrackReportResponse(points=current, appended=False)

    # COALESCE 兼容 NULL 轨迹（开锁后首点）；jsonb_build_array 是多态函数，
    # 参数必须显式 cast 否则 asyncpg 无法推断类型；点数经 RETURNING 一次往返取回。
    # WHERE 同时复检 status=0 与点数上限：与上方读取之间订单可能被并发结束
    # （watchdog 自动锁车 / 手动关锁）或已被并发上报填满，UPDATE 不命中即无
    # RETURNING 行——回查订单状态区分两种拒绝而不是裸 500
    points = (
        await db.execute(
            text(
                "UPDATE orders SET track = COALESCE(track, '[]'::jsonb)"
                " || jsonb_build_array(jsonb_build_array("
                " CAST(:x AS DOUBLE PRECISION), CAST(:y AS DOUBLE PRECISION), CAST(:ts AS TEXT)))"
                " WHERE order_id = :oid AND status = 0"
                " AND jsonb_array_length(COALESCE(track, '[]'::jsonb)) < :cap"
                " RETURNING jsonb_array_length(track)"
            ),
            {
                "x": req.x,
                "y": req.y,
                "ts": utcnow_naive().strftime(_TRACK_TS_FORMAT),
                "oid": order_id,
                "cap": _TRACK_MAX_POINTS,
            },
        )
    ).scalar_one_or_none()
    if points is None:
        # 回查定原因：仍在进行中 = 并发上报恰好填满上限（按上限语义返回）；
        # 否则订单刚被并发结算，按非进行中拒绝
        status_now = (
            await db.execute(
                text("SELECT status FROM orders WHERE order_id = :oid"), {"oid": order_id}
            )
        ).scalar_one()
        if status_now == 0:
            return TrackReportResponse(points=_TRACK_MAX_POINTS, appended=False)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="订单不在进行中，无法上报轨迹"
        )
    await db.commit()
    return TrackReportResponse(points=points, appended=True)
