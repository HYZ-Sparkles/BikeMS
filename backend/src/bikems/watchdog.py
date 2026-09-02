"""自动锁车 watchdog（工单 07）：随应用 lifespan 启动的后台任务。

按当前模式对应的扫描间隔（``get_config('watchdog_interval')``，每轮重读——
模式切换即时生效）扫描全部进行中订单：最后一次「有效位移」（自上一锚点
累计 ≥ 30 米，spec 规定代码字面量）距今超过静止超时（``stationary_timeout``）
即调用结算存储过程 ``end_ride(auto=TRUE)``——与手动关锁 / 管理员强制结束 /
异常结清同一过程：end_time 取触发时刻（静止等待照常计费）、车辆定格轨迹
尾点、余额不足转异常、total_rides 照常 +1。位移发生则静止计时自该次位移
重新起算。

位移判定用「累计锚点」而不是相邻两点差：模拟移动按 1 秒 / 点上报，
10 m/s 速度下相邻两点位移 ~10 米，逐点判定永远看不到 30 米阈值；锚点法
在车累计挪出 30 米时立即重置计时，与「位移发生则重新计时」语义一致。
「位移」按净位置变化理解（距锚点 ≥30 米），不是路径长度：在锚点 30 米
范围内往返摆动的车视为未离开原地，静止超时照常触发。
"""

import asyncio
import math
from datetime import datetime

from loguru import logger
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from bikems.database import AsyncSessionLocal
from bikems.timeutil import utcnow_naive

# 有效位移阈值（米）与轨迹时间格式：与 routers/orders.py 的字面量约定一致，
# spec 明确不入 app_config
_MOVE_THRESHOLD_M = 30.0
_EARTH_RADIUS_M = 6371000.0  # 与 sql geo_distance_m / initdb 同口径
_TRACK_TS_FORMAT = "%Y-%m-%dT%H:%M:%S"

# 扫描间隔下限：配置调成 0 / 负数时兜底，避免忙转
_MIN_INTERVAL_S = 1
# 睡眠切片粒度：模式切换（60 ↔ 10 秒）或测试改刻度后，1 秒内按新间隔生效
_TICK_S = 0.5


def _haversine_m(x1: float, y1: float, x2: float, y2: float) -> float:
    """球面直线距离（米），与 geo_distance_m 同公式。"""
    lon1, lat1, lon2, lat2 = map(math.radians, (x1, y1, x2, y2))
    a = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * _EARTH_RADIUS_M * math.asin(math.sqrt(a))


def last_movement_time(
    track: list | None, start_x: float, start_y: float, start_time: datetime
) -> datetime:
    """最后一次有效位移（≥ 30 米）时刻；从未位移回退开锁时刻。

    锚点初值 = 开锁位置：开锁到首个上报点之间的位移同样计入。track 结构
    ``[[x, y, "ts"], ...]``（naive UTC 文本，见 routers/orders.py）。
    """
    anchor_x, anchor_y = start_x, start_y
    last_move = start_time
    for point in track or []:
        x, y = float(point[0]), float(point[1])
        if _haversine_m(anchor_x, anchor_y, x, y) >= _MOVE_THRESHOLD_M:
            last_move = datetime.strptime(point[2], _TRACK_TS_FORMAT)
            anchor_x, anchor_y = x, y
    return last_move


async def _settle_stale_orders() -> int:
    """扫描一轮进行中订单，静止超时的逐单调 end_ride(auto=TRUE) 结算。

    返回结算单数（日志用）。单笔失败（扫描与结算之间被手动关锁等并发结算）
    回滚后继续处理其余订单，不使整轮扫描失效。
    """
    async with AsyncSessionLocal() as session:
        rows = (
            await session.execute(
                text(
                    "SELECT order_id, start_time, start_location_x, start_location_y,"
                    " track FROM orders WHERE status = 0"
                )
            )
        ).mappings().all()
        timeout_s = (
            await session.execute(text("SELECT get_config('stationary_timeout')"))
        ).scalar_one()
        now = utcnow_naive()
        settled = 0
        for row in rows:
            last_move = last_movement_time(
                row["track"], row["start_location_x"], row["start_location_y"],
                row["start_time"],
            )
            if (now - last_move).total_seconds() < timeout_s:
                continue
            try:
                await session.execute(
                    text("SELECT fee FROM end_ride(:oid, NULL, NULL, :ts, TRUE)"),
                    {"oid": row["order_id"], "ts": now},
                )
                await session.commit()
                settled += 1
                logger.info(
                    "watchdog 自动锁车：订单 {} 静止超过 {} 秒已结算",
                    row["order_id"],
                    timeout_s,
                )
            except DBAPIError as exc:
                await session.rollback()  # 放弃该单事务，连接复用处理下一单
                logger.warning(
                    "watchdog 结算订单 {} 失败（可能被并发结算）：{}",
                    row["order_id"],
                    getattr(getattr(exc.orig, "__cause__", None), "message", str(exc.orig)),
                )
        return settled


async def _sleep_scan_interval() -> None:
    """睡满当前扫描间隔；期间每秒重读刻度——间隔变短提前醒，变长自动顺延。

    不整段 ``sleep(interval)``：启动时读到的间隔要等到睡醒才失效，模式切换
    或测试调刻度会滞后一个旧间隔（60 秒）才生效。
    """
    elapsed = 0.0
    while True:
        await asyncio.sleep(_TICK_S)
        elapsed += _TICK_S
        async with AsyncSessionLocal() as session:
            interval_s = (
                await session.execute(text("SELECT get_config('watchdog_interval')"))
            ).scalar_one()
        if elapsed >= max(interval_s, _MIN_INTERVAL_S):
            return


async def run_watchdog() -> None:
    """常驻循环：扫描结算 → 按当前间隔睡眠（每秒重读）。

    由 main.py 的 lifespan 创建为后台任务，应用关闭时 cancel。
    """
    logger.info("watchdog 启动（自动锁车扫描任务）")
    while True:
        try:
            await _settle_stale_orders()
        except asyncio.CancelledError:
            raise
        except Exception:
            # 扫描基础故障（配置库不可达等）：记录后继续下一轮，不让任务死亡
            logger.exception("watchdog 扫描轮失败")
        await _sleep_scan_interval()
