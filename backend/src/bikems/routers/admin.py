"""管理后台路由：``/admin`` 用户/车辆统计、任意用户流水查询（工单 13）。

统计口径：
- 用户骑行统计读视图 ``v_user_ride_stats``（四项指标的详细口径见 sql/views.sql：
  总次数=全部订单、总时长=有结束时间订单之和、总距离=distance 和、总消费=消费流水绝对值和）；
- 车辆使用频率直接查 bikes 表（total_rides 由关锁结算与历史导入维护，表即口径）；
- 任意用户流水复用 /users/me/transactions 的筛选口径（日期按 naive UTC 理解：
  下界当日零点含、上界次日零点开），供对账与争议处理。

排序安全：排序字段经白名单映射校验后才拼进 SQL 文本（视图聚合无法用 ORM
表达式干净表达，故用户统计走 text()），杜绝注入。
"""

from datetime import date, datetime, time, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from bikems.core import require_admin
from bikems.database import get_db
from bikems.models import Bike, Transaction, User
from bikems.schemas import (
    AdminBikePageResponse,
    TransactionPageResponse,
    UserRideStatItem,
    UserRideStatsResponse,
)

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

    conds = [Transaction.user_id == user_id]
    if type_ is not None:
        conds.append(Transaction.type == type_)
    if start_date is not None:
        # 日期区间按 naive UTC 理解：下界取当日零点（左闭）
        conds.append(Transaction.create_time >= datetime.combine(start_date, time.min))
    if end_date is not None:
        # 含 end_date 当天：上界取次日零点（右开），避免漏掉当日内任意时刻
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
            # 同一时刻的流水按 id 倒序兜底，保证翻页稳定
            .order_by(Transaction.create_time.desc(), Transaction.transaction_id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars()
    return TransactionPageResponse(
        items=list(rows), total=total, page=page, page_size=page_size
    )
