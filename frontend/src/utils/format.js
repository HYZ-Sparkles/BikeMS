// 展示格式化与业务枚举的展示口径（工单 05/13 起多视图共用，单一事实源）。

// 后端时间戳（ISO 文本）→ 'YYYY-MM-DD HH:mm:ss'（缺省 '—'）
export function formatTime(t) {
  return t ? String(t).replace('T', ' ').slice(0, 19) : '—'
}

// 米 → 'x m' / 'x.xx km'（附近检索列表等地图场景）
export function formatDistance(m) {
  return m < 1000 ? `${m} m` : `${(m / 1000).toFixed(2)} km`
}

// 秒 → 'x 小时 y 分'（统计表格口径：不足 1 小时只显分钟；骑行面板的跳动
// 计时是另一套 H:MM:SS 展示，不在此）
export function formatDurationMinutes(totalSeconds) {
  const totalMin = Math.round(Number(totalSeconds) / 60)
  const h = Math.floor(totalMin / 60)
  const m = totalMin % 60
  return h > 0 ? `${h} 小时 ${m} 分` : `${m} 分`
}

// 后端时间戳是 naive UTC：补 Z 按 UTC 解析，避免被浏览器当作本地时区
// （骑行面板已骑时长、管理端进行中订单的跳动计时共用）
export function parseNaiveUtc(text) {
  return new Date(text.endsWith('Z') ? text : `${text}Z`)
}

// 秒 → 'H:MM:SS'（不足 1 小时 'MM:SS'）：骑行中跳动计时展示
// （统计表格的「x 小时 y 分」是另一套口径 formatDurationMinutes，不在此）
export function formatClock(totalSeconds) {
  const s = Math.max(0, Math.floor(totalSeconds))
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const sec = s % 60
  const two = (n) => String(n).padStart(2, '0')
  return h > 0 ? `${h}:${two(m)}:${two(sec)}` : `${two(m)}:${two(sec)}`
}

// 车辆状态四态 → 标签文案与 tag 配色（语义同 bikes.status，schema.sql）
export const BIKE_STATUS_META = {
  0: { label: '正常', tag: 'success' },
  1: { label: '骑行中', tag: 'primary' },
  2: { label: '故障', tag: 'warning' },
  3: { label: '报废', tag: 'info' },
}

// 交易流水类型 → 标签文案与 tag 配色（type 0 充值 / 1 消费）
export const TX_TYPE_META = {
  0: { label: '充值', tag: 'success' },
  1: { label: '消费', tag: 'warning' },
}

// 故障类型四类 → 标签文案（语义同 faults.fault_type，schema.sql：
// 0 刹车 / 1 轮胎 / 2 车锁 / 3 其他）
export const FAULT_TYPE_META = {
  0: { label: '刹车' },
  1: { label: '轮胎' },
  2: { label: '车锁' },
  3: { label: '其他' },
}

// 报修处理状态 → 标签文案与 tag 配色（status 0 待处理 / 1 已处理）
export const FAULT_STATUS_META = {
  0: { label: '待处理', tag: 'warning' },
  1: { label: '已处理', tag: 'success' },
}
