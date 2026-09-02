// 订单展示口径（工单 09 起骑行记录 / 车辆历史 / 回放弹窗共用）。
// 时间解析与 H:MM:SS 计时格式复用 utils/format.js 的共享事实源，避免漂移。

import { formatClock, parseNaiveUtc } from './format'

// 订单状态三态 → 标签文案与 tag 配色（语义同 orders.status，schema.sql：
// 0 进行中 / 1 已完成 / 2 异常待支付）
export const ORDER_STATUS_META = {
  0: { label: '进行中', tag: 'primary' },
  1: { label: '已完成', tag: 'success' },
  2: { label: '异常', tag: 'danger' },
}

// 订单行时长文本：起止时间差；后端时间是 naive UTC（parseNaiveUtc 补 Z 解析），
// 未结束（缺起止任一）显 '—'
export function orderDurationText(row) {
  if (!row?.start_time || !row?.end_time) return '—'
  return formatClock(
    (parseNaiveUtc(row.end_time) - parseNaiveUtc(row.start_time)) / 1000,
  )
}
