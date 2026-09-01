"""模拟模式路由：``/sim`` 全局模式切换与状态查询（工单 04，ADR 0008）。

任意登录用户可切、全局生效——演示专用设计，产品化前必须收紧为管理员专有。
刻度生效值统一由数据库函数 ``get_config`` 解析（本路由与后续工单的触发器 /
存储过程共用同一条取值路径，不在 Python 侧复制模式判断逻辑）。

app_config / app_state 不建 ORM 模型：读写都走 SQL（get_config / 单行 upsert）。
"""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from bikems.core import get_current_user
from bikems.database import get_db
from bikems.models import User
from bikems.schemas import SimScales, SimStatusResponse

router = APIRouter(prefix="/sim", tags=["sim"])

# 模式 + 四项刻度一次往返取回（前端轮询接口）；app_state 行缺失按正常模式回退，
# 与 get_config 的防御口径一致
_STATUS_SQL = text(
    "SELECT COALESCE((SELECT sim_mode FROM app_state WHERE id = 1), FALSE) AS sim_mode,"
    " get_config('free_duration') AS free_duration,"
    " get_config('billing_unit') AS billing_unit,"
    " get_config('stationary_timeout') AS stationary_timeout,"
    " get_config('watchdog_interval') AS watchdog_interval"
)

# 单行 upsert 原子翻转：行缺失时按隐含 FALSE 翻转为 TRUE 并补行（自愈）
_TOGGLE_SQL = text(
    "INSERT INTO app_state (id, sim_mode) VALUES (1, TRUE)"
    " ON CONFLICT (id) DO UPDATE SET sim_mode = NOT app_state.sim_mode"
)


async def _current_status(db: AsyncSession) -> SimStatusResponse:
    row = dict((await db.execute(_STATUS_SQL)).mappings().one())
    sim_mode = row.pop("sim_mode")
    return SimStatusResponse(sim_mode=sim_mode, scales=SimScales(**row))


@router.get("/status", response_model=SimStatusResponse)
async def sim_status(
    _: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> SimStatusResponse:
    """查询全局模拟模式与当前生效刻度（各界面顶部轮询的数据源）。"""
    return await _current_status(db)


@router.post("/toggle", response_model=SimStatusResponse)
async def toggle_sim_mode(
    _: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> SimStatusResponse:
    """翻转全局模拟模式，返回翻转后的模式与刻度（任意登录用户可切、全局生效）。"""
    await db.execute(_TOGGLE_SQL)
    await db.commit()
    return await _current_status(db)
