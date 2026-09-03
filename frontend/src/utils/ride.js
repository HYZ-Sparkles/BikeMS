// 骑行上报节奏与上限（工单 05 起地图骑行界面共用；与后端 orders.py 的
// _TRACK_MAX_POINTS 是同一契约，后端为权威，前端仅用于展示文案）
export const REPORT_INTERVAL_MS = 5000 // 默认每 5 秒一点（spec：上报节奏）
export const SIM_REPORT_INTERVAL_MS = 1000 // 模拟模式每 1 秒一点（演示节奏）
export const TRACK_MAX_POINTS = 2000 // 单订单轨迹点数上限，超限停止追加

// 模拟移动速度（工单 10）：滑杆范围与默认值（m/s，spec：默认约 10），
// 每个上报 tick 前进 speed × 上报间隔 米（useSimMovement 插值用）
export const SIM_SPEED_MIN = 5
export const SIM_SPEED_MAX = 20
export const SIM_SPEED_DEFAULT = 10
