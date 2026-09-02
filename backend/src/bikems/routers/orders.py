"""订单路由：``/orders`` 开锁 / 进行中订单恢复 / 轨迹上报（工单 05）；
关锁结算与异常订单（工单 06）；关锁附带故障报修（工单 08）。

开锁走存储过程 ``start_ride``（插入进行中订单 + 车辆置骑行中），五项业务校验由
trg_orders_before_insert 触发器在 INSERT 前完成，触发器 RAISE（P0001）翻译为
400 + 异常原文；并发重复开锁（同人/同车）由唯一部分索引兜底（23505），按约束名
映射 409 文案。

关锁 / 结清走 ``end_ride``（sql/procedures.sql）：手动关锁 auto=FALSE 提交终点
位置；异常订单结清复用同一过程（忽略位置参数，按已记录终点重算费用）。过程内
业务拒绝（余额不足等）同为 P0001 → 400 原文；路由层先做存在 / 本人 / 状态预检
（404 / 403 / 409），过程内检查只作并发兜底。

轨迹 JSON 结构（ADR 0003，存 orders.track JSONB；models.py 不描述结构）：
    [[x, y, "ts"], ...]
- 三元组数组：经度、纬度（GCJ-02）、上报时刻（服务端 naive UTC，格式
  ``%Y-%m-%dT%H:%M:%S``）
- 按上报顺序追加，尾点即骑行中车辆实时位置；历史订单 track 一律 NULL
- 单订单上限 2000 点（代码字面量，JSONB 追加是整行重写，上限控制行膨胀）：
  已满后不再追加，接口返回 200 + appended=false
"""

from datetime import date, datetime, time, timedelta
from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from bikems.core import get_current_user
from bikems.database import get_db
from bikems.models import Order, User
from bikems.schemas import (
    AbnormalOrderPublic,
    FaultReport,
    LastOrderPublic,
    LockRequest,
    OrderDetailPublic,
    OrderPublic,
    RideHistoryPageResponse,
    RideHistoryPublic,
    SettlementResponse,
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


async def raise_pg_business_error(db: AsyncSession, exc: DBAPIError) -> NoReturn:
    """过程 / 触发器业务拒绝（P0001）的统一翻译：回滚并抛 400（detail 用异常原文）。

    手动关锁 / 结清 / 管理端报修处理共用（unlock 的 23505 并发分支自行处理后
    也落到这里）。其余 SQLSTATE 不是业务拒绝，原样重抛交给上层。
    """
    if getattr(exc.orig, "sqlstate", None) != "P0001":
        raise
    await db.rollback()  # 放弃整个事务，连接归还前必须清干净
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST, detail=_pg_message(exc)
    ) from None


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
        if sqlstate == "23505":
            # 并发重复开锁被唯一部分索引兜底：按约束名给可读文案
            # （回滚后翻译；唯一冲突不是 P0001 业务拒绝，统一翻译会原样重抛）
            await db.rollback()  # 失败即放弃整个事务，连接归还前必须清干净
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=_UNIQUE_VIOLATION_MESSAGES.get(
                    _unique_constraint_name(exc), "订单冲突，请重试"
                ),
            ) from None
        # 触发器五项校验拒绝（P0001）：detail 直接用异常原文（具体中文原因）
        await raise_pg_business_error(db, exc)
    await db.commit()
    return await _get_inprogress_order(db, user.user_id)


@router.get("/me/current", response_model=OrderPublic | None)
async def my_current_order(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Order | None:
    """当前用户进行中订单（骑行面板重进恢复的数据源）；无则返回 null。"""
    return await _get_inprogress_order(db, user.user_id)


@router.get("/me/abnormal", response_model=list[AbnormalOrderPublic])
async def my_abnormal_orders(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[AbnormalOrderPublic]:
    """我的未结清异常订单（地图骑行界面横幅数据源；欠费按当前刻度重算）。"""
    rows = (
        await db.execute(
            text(
                "SELECT order_id, bike_id, start_time, end_time,"
                " calc_ride_fee(start_time, end_time) AS fee"
                " FROM orders WHERE user_id = :uid AND status = 2 ORDER BY order_id"
            ),
            {"uid": user.user_id},
        )
    ).mappings().all()
    return [AbnormalOrderPublic.model_validate(dict(r)) for r in rows]


@router.get("/me/last", response_model=LastOrderPublic | None)
async def my_last_order(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> LastOrderPublic | None:
    """最近一单（任意状态；无订单 null）。

    骑行面板轮询 /me/current 发现订单被系统结束（watchdog 自动锁车 / 管理员
    强制结束）后的结算结果数据源。fee：已完成取实付消费流水（免费单 0 元），
    异常按当前刻度实时重算（同 /me/abnormal 口径），进行中为 null。
    """
    row = (
        await db.execute(
            text(
                "SELECT o.order_id, o.bike_id, o.status, o.start_time, o.end_time,"
                " o.distance, u.balance,"
                " COALESCE(t.paid_fee,"
                "          CASE WHEN o.end_time IS NULL THEN NULL"
                "               ELSE calc_ride_fee(o.start_time, o.end_time) END) AS fee"
                " FROM orders o"
                " JOIN users u ON u.user_id = o.user_id"
                " LEFT JOIN LATERAL ("
                "     SELECT -amount AS paid_fee FROM transactions"
                "     WHERE related_id = o.order_id AND type = 1"
                "     ORDER BY transaction_id DESC LIMIT 1) t ON TRUE"
                " WHERE o.user_id = :uid"
                " ORDER BY o.order_id DESC LIMIT 1"
            ),
            {"uid": user.user_id},
        )
    ).mappings().first()
    return LastOrderPublic.model_validate(dict(row)) if row else None


# ============================================================
# 关锁结算与异常订单（工单 06）
# ============================================================
async def _get_my_order_for_transition(
    db: AsyncSession, order_id: int, user_id: int, expected_status: int, conflict_detail: str
) -> Order:
    """关锁 / 结清前的存在 / 本人 / 状态预检（404 / 403 / 409）。

    过程内的状态检查只作并发兜底（预检与 CALL 之间订单可能被并发结算）。
    """
    order = await db.get(Order, order_id)
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="订单不存在")
    if order.user_id != user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="仅本人订单可操作")
    if order.status != expected_status:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=conflict_detail)
    return order


async def execute_end_ride(
    db: AsyncSession,
    order_id: int,
    end_x: float | None,
    end_y: float | None,
    *,
    auto: bool,
    fault: FaultReport | None = None,
) -> SettlementResponse:
    """调用结算过程并组装响应：fee 取过程返回值，状态 / 余额 / 距离回读一次。

    fault（工单 08，仅手动关锁携带）：结算后同事务插入 faults——end_ride 先把
    车辆释放为正常，报修触发器随即转故障并给报修人信用分 +5（上限 200），
    结算与报修要么都生效要么都不生效；免费窗口内关锁零费用照常成立。
    """
    try:
        fee = (
            await db.execute(
                text("SELECT fee FROM end_ride(:oid, :x, :y, :ts, :auto)"),
                {
                    "oid": order_id,
                    "x": end_x,
                    "y": end_y,
                    "ts": utcnow_naive(),
                    "auto": auto,
                },
            )
        ).scalar_one()
        fault_id = None
        if fault is not None:
            # 报修归属取订单的骑行人 / 车辆（结清 / 强制结束不带 fault，不会走到这）
            target = (
                await db.execute(
                    text("SELECT user_id, bike_id FROM orders WHERE order_id = :oid"),
                    {"oid": order_id},
                )
            ).mappings().one()
            fault_id = (
                await db.execute(
                    text(
                        "INSERT INTO faults (bike_id, user_id, fault_type, description,"
                        " create_time) VALUES (:bid, :uid, :ftype, :descr, :ts)"
                        " RETURNING fault_id"
                    ),
                    {
                        "bid": target["bike_id"],
                        "uid": target["user_id"],
                        "ftype": fault.fault_type,
                        "descr": fault.description,
                        "ts": utcnow_naive(),
                    },
                )
            ).scalar_one()
        row = (
            await db.execute(
                text(
                    "SELECT o.status, o.distance, u.balance FROM orders o"
                    " JOIN users u ON u.user_id = o.user_id WHERE o.order_id = :oid"
                ),
                {"oid": order_id},
            )
        ).mappings().one()
    except DBAPIError as exc:
        # 过程内业务拒绝（余额不足 / 并发已结算等）→ 400 异常原文
        await raise_pg_business_error(db, exc)
    await db.commit()
    return SettlementResponse(order_id=order_id, fee=fee, fault_id=fault_id, **dict(row))


@router.post("/{order_id}/lock", response_model=SettlementResponse)
async def lock(
    order_id: int,
    req: LockRequest,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> SettlementResponse:
    """手动关锁：提交终点位置结束骑行，可附带故障报修（工单 08）。

    余额足够自动扣款、记消费流水、订单已完成；不足则订单转异常挂起、不扣款、
    车辆即时释放（ADR 0004）——fee 字段即欠费金额。勾选「车辆故障」时随关锁
    提交报修：车辆立即转故障、报修人信用分 +5（上限 200），免费窗口内零费用。
    """
    await _get_my_order_for_transition(db, order_id, user.user_id, 0, "订单不在进行中，无法关锁")
    return await execute_end_ride(db, order_id, req.x, req.y, auto=False, fault=req.fault)


@router.post("/{order_id}/settle", response_model=SettlementResponse)
async def settle(
    order_id: int,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> SettlementResponse:
    """主动结算异常订单（充值后）：扣款、记消费流水、订单转已完成。

    复用 end_ride 的 status=2 分支（位置参数忽略，按已记录终点重算费用）；
    余额仍不足由过程拒绝（400 具体原因）。
    """
    await _get_my_order_for_transition(db, order_id, user.user_id, 2, "订单不是待支付状态，无需结算")
    return await execute_end_ride(db, order_id, None, None, auto=False)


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


# ============================================================
# 骑行记录与轨迹回放（工单 09）
# ============================================================
# 已结束订单的费用表达式（工单 09 起本模块与 admin 车辆历史查询共用）：异常
# 待支付与已完成都按 calc_ride_fee(start_time, end_time) 实时算——与
# /me/abnormal 横幅同口径（导入的历史订单没有消费流水，这是唯一可推导口径）；
# 进行中（end_time 为 NULL）不产生费用，直接给 NULL 避免白算。
FEE_ENDED_SQL = (
    "CASE WHEN end_time IS NULL THEN NULL"
    " ELSE calc_ride_fee(start_time, end_time) END"
)


@router.get("/me/history", response_model=RideHistoryPageResponse)
async def my_ride_history(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    page: int = Query(default=1, ge=1, description="页码，从 1 开始"),
    page_size: int = Query(default=10, ge=1, le=100, description="每页条数"),
    start_date: date | None = Query(default=None, description="起始日期（含）"),
    end_date: date | None = Query(default=None, description="结束日期（含）"),
) -> RideHistoryPageResponse:
    """我的骑行记录：按开始时间倒序分页，支持日期区间筛选（ProfileView 数据源）。

    日期口径照抄交易流水（naive UTC：下界当日零点含、上界次日零点开，含
    end_date 当天全天）；同刻按 order_id 倒序兜底，翻页稳定。
    """
    conds = ["user_id = :uid"]
    params: dict[str, object] = {"uid": user.user_id}
    if start_date is not None:
        conds.append("start_time >= :start_ts")
        params["start_ts"] = datetime.combine(start_date, time.min)
    if end_date is not None:
        conds.append("start_time < :end_ts")
        params["end_ts"] = datetime.combine(end_date + timedelta(days=1), time.min)
    where = " AND ".join(conds)

    total = (
        await db.execute(text(f"SELECT COUNT(*) FROM orders WHERE {where}"), params)
    ).scalar_one()
    rows = (
        await db.execute(
            text(
                "SELECT order_id, bike_id, status, start_time, end_time, distance,"
                f" {FEE_ENDED_SQL} AS fee"
                f" FROM orders WHERE {where}"
                " ORDER BY start_time DESC, order_id DESC LIMIT :limit OFFSET :offset"
            ),
            {**params, "limit": page_size, "offset": (page - 1) * page_size},
        )
    ).mappings().all()
    return RideHistoryPageResponse(
        items=[RideHistoryPublic.model_validate(dict(r)) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/{order_id}", response_model=OrderDetailPublic)
async def order_detail(
    order_id: int,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> OrderDetailPublic:
    """订单详情：轨迹与起终点坐标，轨迹回放弹窗数据源。

    权限：本人或管理员（管理端车辆历史回放复用本接口取轨迹）；他人 403、
    不存在 404。SELECT o.* 一次带回全部列（含 user_id 供权限判断）。
    """
    row = (
        await db.execute(
            text(
                "SELECT o.*,"
                f" {FEE_ENDED_SQL} AS fee"
                " FROM orders o WHERE o.order_id = :oid"
            ),
            {"oid": order_id},
        )
    ).mappings().first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="订单不存在")
    if row["user_id"] != user.user_id and user.role != 1:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="仅本人订单或管理员可查看"
        )
    return OrderDetailPublic.model_validate(dict(row))
