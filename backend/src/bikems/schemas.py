"""Pydantic 请求 / 响应模型（随工单逐步充实）。

命名约定：
- 请求体：``XxxRequest``
- 响应体：``XxxResponse`` / ``XxxPublic``
- ORM 转出：``model_config = ConfigDict(from_attributes=True)``
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


# ============================================================
# Auth
# ============================================================
class RegisterRequest(BaseModel):
    """注册请求体（注册仅开放普通用户）。"""

    username: str = Field(min_length=3, max_length=20)
    password: str = Field(min_length=6, max_length=128)


class LoginRequest(BaseModel):
    """登录请求体。"""

    username: str = Field(min_length=3, max_length=20)
    password: str = Field(min_length=1, max_length=128)


class TokenResponse(BaseModel):
    """JWT 令牌响应。"""

    access_token: str
    token_type: str = "bearer"


class ChangePasswordRequest(BaseModel):
    """修改密码请求体。"""

    old_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=6, max_length=128)


class UserPublic(BaseModel):
    """用户公开信息（不含密码哈希）。"""

    model_config = ConfigDict(from_attributes=True)

    user_id: int
    username: str
    balance: Decimal
    credit: int
    role: int
    created_at: datetime
    last_login: datetime | None


# ============================================================
# Users / Transactions
# ============================================================
class RechargeRequest(BaseModel):
    """充值请求体（任意正金额、最多两位小数）。

    max_digits=10 与 DECIMAL(10,2) 量程一致，但「余额累加后」仍可能溢出，
    由路由层把 DataError 翻译成 400（见 routers/users.py）。
    """

    amount: Decimal = Field(gt=0, max_digits=10, decimal_places=2)


class TransactionPublic(BaseModel):
    """单条交易流水（type 0 充值 / 1 消费；amount 正充值负消费）。"""

    model_config = ConfigDict(from_attributes=True)

    transaction_id: int
    type: int
    amount: Decimal
    related_id: int | None
    create_time: datetime


class TransactionPageResponse(BaseModel):
    """交易流水分页响应（固定按 create_time 倒序）。"""

    items: list[TransactionPublic]
    total: int
    page: int
    page_size: int


# ============================================================
# Sim mode（ADR 0008）
# ============================================================
class SimScales(BaseModel):
    """当前生效的四项时间刻度（秒），随全局模式取 normal / sim 值。"""

    free_duration: int = Field(description="免费时长（秒）")
    billing_unit: int = Field(description="计费单位（秒）")
    stationary_timeout: int = Field(description="静止超时（秒）")
    watchdog_interval: int = Field(description="watchdog 扫描间隔（秒）")


class SimStatusResponse(BaseModel):
    """全局模拟模式状态：查询与切换接口共用（切换返回翻转后的状态）。"""

    sim_mode: bool
    scales: SimScales


# ============================================================
# Bikes / Orders（工单 05）
# ============================================================
class NearbyBikePublic(BaseModel):
    """附近车辆检索结果行（distance_m 为到检索圆心的直线距离，米）。"""

    bike_id: int
    x: float = Field(description="车辆位置经度（GCJ-02）")
    y: float = Field(description="车辆位置纬度（GCJ-02）")
    distance_m: int
    total_rides: int


class BikePublic(BaseModel):
    """车辆公开信息（车辆详情弹窗数据源）。

    status 四态语义：0 正常 / 1 骑行中 / 2 故障 / 3 报废。
    """

    model_config = ConfigDict(from_attributes=True)

    bike_id: int
    status: int
    current_x: float | None
    current_y: float | None
    total_rides: int
    last_maintenance: datetime | None
    created_at: datetime


class UnlockRequest(BaseModel):
    """开锁请求体：车辆与开锁位置（GCJ-02，即骑行起点）。"""

    bike_id: int
    x: float
    y: float


class OrderPublic(BaseModel):
    """订单公开信息（骑行面板 / 重进恢复的数据源）。

    track 结构见 routers/orders.py 模块 docstring（[[x, y, "ts"], ...]）。
    """

    model_config = ConfigDict(from_attributes=True)

    order_id: int
    bike_id: int
    status: int
    start_time: datetime
    start_location_x: float
    start_location_y: float
    track: list | None
    distance: int | None


class TrackPointRequest(BaseModel):
    """轨迹单点上报请求体（GCJ-02 坐标）。"""

    x: float
    y: float


class TrackReportResponse(BaseModel):
    """轨迹上报结果：当前总点数与本次是否追加（2000 点上限已满则 appended=False）。"""

    points: int
    appended: bool

# ============================================================
# Settlement（工单 06）
# ============================================================
class FaultReport(BaseModel):
    """关锁附带报修（工单 08）：故障类型必选，描述可选。

    fault_type 四类语义同 faults 表（schema.sql）：0 刹车 / 1 轮胎 / 2 车锁 /
    3 其他；description 上限与列宽一致（VARCHAR(500)）。
    """

    fault_type: int = Field(ge=0, le=3)
    description: str | None = Field(default=None, max_length=500)


class LockRequest(BaseModel):
    """关锁请求体：终点位置（GCJ-02，车辆定格于此）。

    fault 可选：勾选「车辆故障」时报修（工单 08，仅在关锁流程发起）——与结算
    同一事务提交，车辆释放为正常后立即转故障（触发器），免费窗口内零费用。
    """

    x: float
    y: float
    fault: FaultReport | None = None


class SettlementResponse(BaseModel):
    """关锁 / 结清结果。

    status 1 已完成 / 2 异常（余额不足待支付，ADR 0004——fee 即欠费金额）；
    balance 为操作后余额（未扣款则原样）；distance 为结算里程（米）；
    fault_id 为本次关锁附带的报修号（未报修为 None），供前端提示报修结果。
    """

    order_id: int
    status: int
    fee: Decimal
    balance: Decimal
    distance: int | None
    fault_id: int | None = None


class AbnormalOrderPublic(BaseModel):
    """未结清异常订单（地图骑行界面横幅数据源）。

    fee 按当前刻度实时重算（calc_ride_fee(start_time, end_time)）——演示模式
    切换后欠费金额随当前刻度变化，与结清扣款同一事实源。
    """

    order_id: int
    bike_id: int
    start_time: datetime
    end_time: datetime
    fee: Decimal

# ============================================================
# Stats（工单 11）
# ============================================================
class BikeStatusBreakdown(BaseModel):
    """车辆四态分布（OverviewResponse 内嵌，缺的状态由路由层补 0）。"""

    normal: int = Field(description="正常（status=0）")
    riding: int = Field(description="骑行中（status=1）")
    fault: int = Field(description="故障（status=2）")
    scrapped: int = Field(description="报废（status=3）")


class OverviewResponse(BaseModel):
    """运营总览卡片（/stats/overview）。

    金额经 JSON 序列化为字符串由前端直接展示；收入 / 消费口径 = transactions
    聚合（消费含异常订单后续结清，不含充值），见 sql/views.sql 的注释。
    """

    user_count: int = Field(description="用户总数")
    bike_total: int = Field(description="车辆总数")
    bike_status: BikeStatusBreakdown = Field(description="车辆四态分布")
    today_order_count: int = Field(description="今日订单数（naive UTC 当日）")
    total_order_count: int = Field(description="累计订单数")
    total_recharge: Decimal = Field(description="累计充值总额（type=0 流水合计）")
    total_consumption: Decimal = Field(description="累计消费总额（type=1 流水合计取正）")
    pending_fault_count: int = Field(description="待处理报修数（status=0）")


class DailyStatItem(BaseModel):
    """单日统计行（视图 v_daily_stats 的一行）。

    order_count 按订单 start_time 口径；income 为当日消费流水合计（正数，元），
    与订单日期可能不逐日对应（结清流水按流水日计入）。
    """

    day: date
    order_count: int
    income: Decimal


class DailyStatsResponse(BaseModel):
    """每日订单统计响应（day 升序）。"""

    items: list[DailyStatItem]


class HeatmapPoint(BaseModel):
    """热力图格点：约百米网格（坐标 round 3 位小数）内的起/终点计数。

    历史订单无轨迹（ADR 0003），热力图基于起终点坐标而非轨迹。
    """

    x: float = Field(description="格点经度（GCJ-02）")
    y: float = Field(description="格点纬度（GCJ-02）")
    weight: int = Field(description="格点内的订单起/终点数")


class HeatmapResponse(BaseModel):
    """骑行热力图响应。"""

    items: list[HeatmapPoint]

# ============================================================
# Admin（工单 13）
# ============================================================
class UserRideStatItem(BaseModel):
    """用户骑行统计行（视图 v_user_ride_stats 的一行，口径见 sql/views.sql）。

    total_spent 为 Decimal，经 JSON 序列化为字符串由前端直接展示。
    """

    user_id: int
    username: str
    total_rides: int
    total_duration_sec: int
    total_distance_m: int
    total_spent: Decimal


class UserRideStatsResponse(BaseModel):
    """用户骑行统计分页响应（total 为满足筛选条件的用户总数）。"""

    items: list[UserRideStatItem]
    total: int
    page: int
    page_size: int


class AdminBikeItem(BaseModel):
    """管理端车辆行（含使用频率与维护信息）。"""

    model_config = ConfigDict(from_attributes=True)

    bike_id: int
    status: int
    current_x: float | None
    current_y: float | None
    total_rides: int
    last_maintenance: datetime | None
    created_at: datetime


class AdminBikePageResponse(BaseModel):
    """车辆使用频率分页响应（固定按 total_rides 降序、bike_id 降序兜底）。"""

    items: list[AdminBikeItem]
    total: int
    page: int
    page_size: int


# ============================================================
# Watchdog / 进行中订单（工单 07）
# ============================================================
class LastOrderPublic(BaseModel):
    """最近一单（任意状态）：骑行面板发现订单被系统结束后的结算结果数据源。

    fee 口径：已完成 = 实付消费流水金额（含 0 元免费单）；异常 = 按当前刻度
    实时重算的欠费金额（与 /orders/me/abnormal 同口径）；进行中为 None。
    balance 为查询时刻余额（展示用）。
    """

    order_id: int
    bike_id: int
    status: int
    start_time: datetime
    end_time: datetime | None
    fee: Decimal | None
    balance: Decimal
    distance: int | None


class OngoingOrderItem(BaseModel):
    """管理端进行中订单行。

    last_move_time 为最后一次有效位移（≥ 30 米）时刻，无位移回退开锁时刻；
    已持续时长由前端按 start_time 自行跳动展示。
    """

    order_id: int
    user_id: int
    username: str
    bike_id: int
    start_time: datetime
    last_move_time: datetime


class OngoingOrdersResponse(BaseModel):
    """进行中订单列表响应（按 start_time 升序）。"""

    items: list[OngoingOrderItem]


# ============================================================
# Ride history & replay（工单 09）
# ============================================================
class RideHistoryPublic(BaseModel):
    """我的骑行记录行（ProfileView「骑行记录」列表数据源）。

    列表不回传 track——单订单最多 2000 点，列表回传会爆；轨迹经订单详情接口
    按需取。fee 口径：已结束订单（1/2）= calc_ride_fee(start_time, end_time)
    （与 /orders/me/abnormal 实时重算同口径；导入的历史订单无消费流水，这是
    唯一可推导口径）；进行中（0）fee=NULL。
    """

    order_id: int
    bike_id: int
    status: int = Field(description="订单状态：0 进行中 / 1 已完成 / 2 异常待支付")
    start_time: datetime
    end_time: datetime | None
    distance: int | None = Field(description="结算里程（米）；未结算为空")
    fee: Decimal | None = Field(description="费用（元）；进行中为空")


class RideHistoryPageResponse(BaseModel):
    """骑行记录分页响应（固定按 start_time 倒序、order_id 倒序兜底）。"""

    items: list[RideHistoryPublic]
    total: int
    page: int
    page_size: int


class OrderDetailPublic(BaseModel):
    """订单详情（轨迹回放弹窗数据源）：含轨迹与起终点坐标。

    track 结构见 routers/orders.py 模块 docstring（[[x, y, "ts"], ...]）；
    历史导入订单 track 为 NULL（前端按起终点连线展示，ADR 0003）。
    fee 口径同 RideHistoryPublic。
    """

    order_id: int
    user_id: int
    bike_id: int
    status: int
    start_time: datetime
    end_time: datetime | None
    start_location_x: float
    start_location_y: float
    end_location_x: float | None
    end_location_y: float | None
    track: list | None
    distance: int | None
    fee: Decimal | None


class AdminBikeOrderItem(BaseModel):
    """车辆骑行历史行（管理端「骑行历史」弹窗数据源，谁在何时骑过）。

    has_track = track IS NOT NULL，供前端区分回放样式（轨迹回放 / 起终点
    虚线连线）；列表不回传 track 本体，回放时经订单详情接口按需取。
    """

    username: str
    order_id: int
    status: int
    start_time: datetime
    end_time: datetime | None
    distance: int | None
    fee: Decimal | None
    has_track: bool


class AdminBikeOrderPageResponse(BaseModel):
    """车辆骑行历史分页响应（固定按 start_time 倒序、order_id 倒序兜底）。"""

    items: list[AdminBikeOrderItem]
    total: int
    page: int
    page_size: int


# ============================================================
# Faults（工单 08）
# ============================================================
class FaultPublic(BaseModel):
    """我的报修记录行（ProfileView「报修记录」数据源）。

    与信用分加分一一对应（ADR 0001：报修记录即加分流水），供追溯每次 +5。
    """

    fault_id: int
    bike_id: int
    fault_type: int = Field(description="故障类型：0 刹车 / 1 轮胎 / 2 车锁 / 3 其他")
    description: str | None
    create_time: datetime = Field(description="提交时间")
    status: int = Field(description="处理状态：0 待处理 / 1 已处理")
    handled_time: datetime | None = Field(description="处理时间；待处理为空")


class AdminFaultItem(BaseModel):
    """待处理报修行（视图 v_pending_faults 的一行，管理后台「故障处理」数据源）。

    详情弹窗直接用行内字段（类型与描述、报修人、时间、车辆信息），不再单拉
    详情接口；username 可空——报修人被删除后 FK SET NULL 保留故障历史。
    """

    fault_id: int
    bike_id: int
    bike_status: int
    username: str | None
    fault_type: int
    description: str | None
    create_time: datetime


class AdminFaultsResponse(BaseModel):
    """待处理报修列表响应（固定按提交时间升序，先到先处理）。"""

    items: list[AdminFaultItem]


class HandleFaultRequest(BaseModel):
    """处理报修请求体：两个出口二选一。"""

    action: Literal["repair", "scrap"]


class HandleFaultResponse(BaseModel):
    """处理结果：车辆去向（repair → 0 正常 / scrap → 3 报废）与处理时刻。"""

    fault_id: int
    bike_id: int
    action: Literal["repair", "scrap"]
    bike_status: int
    handled_time: datetime


# ============================================================
# Monitor map（工单 12）
# ============================================================
class MonitorBikePoint(BaseModel):
    """监控地图单车辆点位（GET /admin/bikes/monitor 行，字段精简——全量 7.9 万行
    进响应，多一列就多一截传输）。

    x/y 位置口径（见 routers/admin.py 的 monitor_bikes）：骑行中（status=1）=
    进行中订单轨迹尾点；其余状态 = bikes.current_x/current_y。从未骑过且无定格
    位置的车两坐标为 null（导入数据不会出现），前端跳过不渲染。
    """

    bike_id: int
    status: int = Field(description="车辆状态：0 正常 / 1 骑行中 / 2 故障 / 3 报废")
    x: float | None = Field(description="位置经度（GCJ-02）；无位置为 null")
    y: float | None = Field(description="位置纬度（GCJ-02）；无位置为 null")
