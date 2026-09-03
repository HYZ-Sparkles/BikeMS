"""管理后台路由：``/admin`` 用户/车辆统计、任意用户流水查询（工单 13）；
进行中订单与强制结束（工单 07）；待处理报修列表与处理闭环（工单 08）；
车辆监控点位（工单 12）。

统计口径：
- 用户骑行统计读视图 ``v_user_ride_stats``（四项指标的详细口径见 sql/views.sql：
  总次数=全部订单、总时长=有结束时间订单之和、总距离=distance 和、总消费=消费流水绝对值和）；
- 车辆使用频率直接查 bikes 表（total_rides 由关锁结算与历史导入维护，表即口径）；
- 任意用户流水复用 /users/me/transactions 的筛选口径（日期按 naive UTC 理解：
  下界当日零点含、上界次日零点开），供对账与争议处理。

排序安全：排序字段经白名单映射校验后才拼进 SQL 文本（视图聚合无法用 ORM
表达式干净表达，故用户统计走 text()），杜绝注入。
"""

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from bikems.core import require_admin
from bikems.database import get_db
from bikems.models import Bike, Fault, Order, User
from bikems.routers.orders import FEE_ENDED_SQL, execute_end_ride, raise_pg_business_error
from bikems.routers.users import paginate_transactions
from bikems.schemas import (
    AdminBikeOrderItem,
    AdminBikeOrderPageResponse,
    AdminBikePageResponse,
    AdminFaultItem,
    AdminFaultsResponse,
    HandleFaultRequest,
    HandleFaultResponse,
    MonitorBikePoint,
    OngoingOrderItem,
    OngoingOrdersResponse,
    SettlementResponse,
    TransactionPageResponse,
    UserRideStatItem,
    UserRideStatsResponse,
)
from bikems.timeutil import utcnow_naive
from bikems.watchdog import last_movement_time

router = APIRouter(prefix="/admin", tags=["admin"])


def _like_pattern(keyword: str) -> str:
    """转义 LIKE 通配符后拼包含匹配模式（用户名含 % / _ 时按字面字符理解）。"""
    escaped = keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


# ============================================================
# 用户骑行统计
# ============================================================
# 接口排序枚举 → 视图列名映射：total_duration 对应视图列 total_duration_sec
# （接口层用业务名「时长」，视图列名带单位后缀），其余枚举与列同名。
# 排序列必须先过这层白名单再进 SQL 文本，order 方向同理只允许 asc/desc。
_STAT_ORDER_COLUMNS: dict[str, str] = {
    "total_rides": "total_rides",
    "total_duration": "total_duration_sec",
    "total_distance": "total_distance_m",
    "total_spent": "total_spent",
}

OrderBy = Literal["total_rides", "total_duration", "total_distance", "total_spent"]
OrderDir = Literal["asc", "desc"]


@router.get("/stats/users", response_model=UserRideStatsResponse)
async def user_ride_stats(
    _: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    order_by: OrderBy = Query(default="total_rides", description="排序指标枚举"),
    order: OrderDir = Query(default="desc", description="排序方向"),
    username: str | None = Query(
        default=None, max_length=20, description="用户名模糊搜索（包含匹配）"
    ),
    page: int = Query(default=1, ge=1, description="页码，从 1 开始"),
    page_size: int = Query(default=10, ge=1, le=100, description="每页条数"),
) -> UserRideStatsResponse:
    """用户骑行统计：总次数 / 总时长 / 总距离 / 总消费，支持排序与用户名搜索。

    排序在 SQL 里做（白名单列名拼接）；同值行按 user_id 升序兜底，翻页稳定。
    """
    column = _STAT_ORDER_COLUMNS[order_by]  # Literal 校验后必命中
    direction = "ASC" if order == "asc" else "DESC"

    where_clause = ""
    params: dict[str, object] = {}
    if username:
        where_clause = "WHERE username ILIKE :pattern"
        params["pattern"] = _like_pattern(username)

    total = (
        await db.execute(
            text(f"SELECT COUNT(*) FROM v_user_ride_stats {where_clause}"), params
        )
    ).scalar_one()

    rows = (
        await db.execute(
            text(
                "SELECT user_id, username, total_rides, total_duration_sec,"
                "       total_distance_m, total_spent"
                " FROM v_user_ride_stats"
                f" {where_clause}"
                f" ORDER BY {column} {direction}, user_id ASC"
                " LIMIT :limit OFFSET :offset"
            ),
            {**params, "limit": page_size, "offset": (page - 1) * page_size},
        )
    ).mappings()
    return UserRideStatsResponse(
        items=[UserRideStatItem(**row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


# ============================================================
# 车辆使用频率
# ============================================================
@router.get("/stats/bikes", response_model=AdminBikePageResponse)
async def bike_stats(
    _: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    status_: int | None = Query(
        default=None, alias="status", ge=0, le=3, description="车辆状态（0 正常/1 骑行中/2 故障/3 报废），缺省全部"
    ),
    page: int = Query(default=1, ge=1, description="页码，从 1 开始"),
    page_size: int = Query(default=10, ge=1, le=100, description="每页条数"),
) -> AdminBikePageResponse:
    """车辆使用频率列表：按总骑行次数降序（识别高频车与低频僵尸车）。

    不建视图：total_rides 由关锁结算与历史导入维护，bikes 表即口径；
    同次数按 bike_id 降序兜底，翻页稳定。
    """
    conds = []
    if status_ is not None:
        conds.append(Bike.status == status_)

    total = (
        await db.execute(select(func.count()).select_from(Bike).where(*conds))
    ).scalar_one()

    rows = (
        await db.execute(
            select(Bike)
            .where(*conds)
            .order_by(Bike.total_rides.desc(), Bike.bike_id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars()
    return AdminBikePageResponse(
        items=list(rows), total=total, page=page, page_size=page_size
    )


# ============================================================
# 任意用户流水查询（对账）
# ============================================================
@router.get("/users/{user_id}/transactions", response_model=TransactionPageResponse)
async def user_transactions(
    user_id: int,
    _: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    page: int = Query(default=1, ge=1, description="页码，从 1 开始"),
    page_size: int = Query(default=10, ge=1, le=100, description="每页条数"),
    # type 是 Python 保留字，外部参数名仍叫 type
    type_: int | None = Query(default=None, alias="type", ge=0, le=1),
    start_date: date | None = Query(default=None, description="起始日期（含）"),
    end_date: date | None = Query(default=None, description="结束日期（含）"),
) -> TransactionPageResponse:
    """查任意用户完整流水（对账 / 争议处理）；筛选与排序口径同 my_transactions。"""
    if await db.get(User, user_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="用户不存在"
        )

    return await paginate_transactions(
        db,
        user_id=user_id,
        type_=type_,
        start_date=start_date,
        end_date=end_date,
        page=page,
        page_size=page_size,
    )


# ============================================================
# 进行中订单与强制结束（工单 07）
# ============================================================
@router.get("/orders/ongoing", response_model=OngoingOrdersResponse)
async def ongoing_orders(
    _: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> OngoingOrdersResponse:
    """进行中订单列表（管理后台兜底视图）：用户、车辆、开始时间、最后位移时间。

    最后位移时间与 watchdog 同一判定（last_movement_time：≥ 30 米累计位移
    重新起算，无位移回退开锁时刻），管理端据此识别「停滞」订单；已持续时长
    由前端按 start_time 自行跳动。
    """
    rows = (
        await db.execute(
            text(
                "SELECT o.order_id, o.user_id, u.username, o.bike_id, o.start_time,"
                " o.start_location_x, o.start_location_y, o.track"
                " FROM orders o JOIN users u ON u.user_id = o.user_id"
                " WHERE o.status = 0 ORDER BY o.start_time, o.order_id"
            )
        )
    ).mappings().all()
    items = [
        OngoingOrderItem(
            order_id=row["order_id"],
            user_id=row["user_id"],
            username=row["username"],
            bike_id=row["bike_id"],
            start_time=row["start_time"],
            last_move_time=last_movement_time(
                row["track"],
                row["start_location_x"],
                row["start_location_y"],
                row["start_time"],
            ),
        )
        for row in rows
    ]
    return OngoingOrdersResponse(items=items)


@router.post("/orders/{order_id}/force-end", response_model=SettlementResponse)
async def force_end_order(
    order_id: int,
    _: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> SettlementResponse:
    """强制结束进行中订单：走与自动锁车相同的结算路径（end_ride auto=TRUE）。

    终点取轨迹尾点（无轨迹回退起点）、end_time 取触发时刻、余额不足转异常；
    与手动关锁 / watchdog / 异常结清共用 execute_end_ride 的调用与翻译。
    """
    order = await db.get(Order, order_id)
    if order is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="订单不存在"
        )
    if order.status != 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="订单不在进行中，无法强制结束"
        )
    return await execute_end_ride(db, order_id, None, None, auto=True)


# ============================================================
# 车辆骑行历史（工单 09）
# ============================================================
@router.get("/bikes/{bike_id}/orders", response_model=AdminBikeOrderPageResponse)
async def bike_orders(
    bike_id: int,
    _: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    page: int = Query(default=1, ge=1, description="页码，从 1 开始"),
    page_size: int = Query(default=10, ge=1, le=100, description="每页条数"),
) -> AdminBikeOrderPageResponse:
    """任意车辆的骑行历史（谁在何时骑过）：按开始时间倒序分页。

    行含 username（骑行人）；has_track = track IS NOT NULL 供前端区分回放样式
    （轨迹回放 / 导入历史订单按起终点虚线连线，ADR 0003），列表不回传 track
    本体（单订单最多 2000 点），回放时经 GET /orders/{order_id} 按需取。
    费用口径与我的骑行记录一致：已结束订单 calc_ride_fee 实时算、进行中 NULL。
    """
    if await db.get(Bike, bike_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="车辆不存在"
        )

    total = (
        await db.execute(
            text("SELECT COUNT(*) FROM orders WHERE bike_id = :bid"), {"bid": bike_id}
        )
    ).scalar_one()
    rows = (
        await db.execute(
            text(
                "SELECT u.username, o.order_id, o.status, o.start_time, o.end_time,"
                " o.distance,"
                f" {FEE_ENDED_SQL} AS fee,"
                " (o.track IS NOT NULL) AS has_track"
                " FROM orders o JOIN users u ON u.user_id = o.user_id"
                " WHERE o.bike_id = :bid"
                " ORDER BY o.start_time DESC, o.order_id DESC LIMIT :limit OFFSET :offset"
            ),
            {"bid": bike_id, "limit": page_size, "offset": (page - 1) * page_size},
        )
    ).mappings().all()
    return AdminBikeOrderPageResponse(
        items=[AdminBikeOrderItem.model_validate(dict(r)) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


# ============================================================
# 待处理报修与处理闭环（工单 08）
# ============================================================
@router.get("/faults", response_model=AdminFaultsResponse)
async def pending_faults(
    _: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> AdminFaultsResponse:
    """待处理报修列表（视图 v_pending_faults）：详情弹窗所需字段一视齐全。

    按提交时间升序（先到先处理）；已处理的报修不再出现在此——处理动作本身
    即闭环确认，运营总览的待处理报修数与之同源（status=0 计数）。
    """
    rows = (
        await db.execute(
            text(
                "SELECT fault_id, bike_id, bike_status, username, fault_type,"
                " description, create_time FROM v_pending_faults"
                " ORDER BY create_time, fault_id"
            )
        )
    ).mappings().all()
    return AdminFaultsResponse(items=[AdminFaultItem.model_validate(dict(r)) for r in rows])


@router.post("/faults/{fault_id}/handle", response_model=HandleFaultResponse)
async def handle_fault(
    fault_id: int,
    req: HandleFaultRequest,
    _: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> HandleFaultResponse:
    """处理待处理报修：修复（车辆恢复正常、更新最后维护时间）或报废（车辆转报废）。

    两个出口都把报修标记已处理并记录处理时刻（CALL handle_fault；修复的车辆
    复位由 trg_faults_after_handle 触发器完成，报废在过程内先处置车辆）。
    历史订单与报修记录原样保留。路由层先做存在 / 待处理预检（404 / 409），
    过程内检查只作并发兜底（P0001 → 400 原文）。
    """
    fault = await db.get(Fault, fault_id)
    if fault is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="报修不存在")
    if fault.status != 0:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="报修已处理")

    try:
        await db.execute(
            text("CALL handle_fault(:fid, :action, :ts)"),
            {"fid": fault_id, "action": req.action, "ts": utcnow_naive()},
        )
        row = (
            await db.execute(
                text("SELECT status FROM bikes WHERE bike_id = :bid"), {"bid": fault.bike_id}
            )
        ).scalar_one()
        handled_time = (
            await db.execute(
                text("SELECT handled_time FROM faults WHERE fault_id = :fid"), {"fid": fault_id}
            )
        ).scalar_one()
    except DBAPIError as exc:
        # 过程内业务拒绝（并发已处理等）→ 400 异常原文
        await raise_pg_business_error(db, exc)
    await db.commit()
    return HandleFaultResponse(
        fault_id=fault_id,
        bike_id=fault.bike_id,
        action=req.action,
        bike_status=row,
        handled_time=handled_time,
    )


# ============================================================
# 车辆监控地图（工单 12）
# ============================================================
@router.get("/bikes/monitor", response_model=list[MonitorBikePoint])
async def monitor_bikes(
    _: Annotated[User, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    status_: int | None = Query(
        default=None, alias="status", ge=0, le=3,
        description="车辆状态（0 正常/1 骑行中/2 故障/3 报废），缺省全部",
    ),
) -> list[MonitorBikePoint]:
    """全量车辆监控点位（管理后台地图监控数据源，前端点聚合渲染）。

    位置口径（bikes/orders 表即口径，不建视图）：
    - 骑行中（status=1）= 该车进行中订单（orders.status=0）的轨迹尾点——实时
      位置随上报移动；尚未上报过轨迹（NULL/空数组）回退订单起点，再回退定格
      位置（正常业务下不会走到最后一级，仅数据不一致时兜底不炸）；
    - 其余状态 = bikes.current_x/current_y（关锁结算定格的最近一次骑行终点，
      历史导入车即其最后一单终点）。
    一条 SQL（LEFT JOIN LATERAL）出全量：只取 4 列精简响应体积；LATERAL 子查询
    内带 b.status=1 谓词——非骑行车不碰 orders（79 万行订单表零扫描）；轮询
    ?status=1 走 idx_bikes_status + 进行中订单唯一部分索引，只拉极少量行。
    """
    where = ""
    params: dict[str, object] = {}
    if status_ is not None:
        where = "WHERE b.status = :status"
        params["status"] = status_

    rows = (
        await db.execute(
            text(
                "SELECT b.bike_id, b.status,"
                " CASE WHEN b.status = 1 THEN COALESCE(t.tx, t.sx, b.current_x)"
                "      ELSE b.current_x END AS x,"
                " CASE WHEN b.status = 1 THEN COALESCE(t.ty, t.sy, b.current_y)"
                "      ELSE b.current_y END AS y"
                " FROM bikes b"
                " LEFT JOIN LATERAL ("
                "     SELECT od.start_location_x AS sx, od.start_location_y AS sy,"
                "            (od.track -> -1 ->> 0)::double precision AS tx,"
                "            (od.track -> -1 ->> 1)::double precision AS ty"
                "     FROM orders od"
                "     WHERE od.bike_id = b.bike_id AND od.status = 0 AND b.status = 1"
                "     LIMIT 1"
                " ) t ON TRUE"
                f" {where}"
                " ORDER BY b.bike_id"
            ),
            params,
        )
    ).mappings().all()
    return [MonitorBikePoint.model_validate(dict(r)) for r in rows]
