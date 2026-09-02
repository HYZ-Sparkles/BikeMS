// 订单展示口径（工单 09 起骑行记录 / 车辆历史 / 回放弹窗共用）。
// utils/format.js 是既有共享文件（只读复用），订单相关口径落在本文件，
// 避免三个组件各自复制一份漂移。

// 订单状态三态 → 标签文案与 tag 配色（语义同 orders.status，schema.sql：
// 0 进行中 / 1 已完成 / 2 异常待支付）
export const ORDER_STATUS_META = {
  0: { label: '进行中', tag: 'primary' },
  1: { label: '已完成', tag: 'success' },
  2: { label: '异常', tag: 'danger' },
}

// 秒 → 'H:MM:SS' / 'MM:SS'（骑行记录时长列与回放弹窗共用）
export function formatDurationHms(totalSeconds) {
  const s = Math.max(0, Math.floor(Number(totalSeconds) || 0))
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const sec = s % 60
  const two = (n) => String(n).padStart(2, '0')
  return h > 0 ? `${h}:${two(m)}:${two(sec)}` : `${two(m)}:${two(sec)}`
}

// 订单行时长文本：起止时间差；后端时间是 naive UTC，补 Z 按 UTC 解析
// （与 RidePanel.parseNaiveUtc 同一口径），未结束（缺起止任一）显 '—'
export function orderDurationText(row) {
  if (!row?.start_time || !row?.end_time) return '—'
  const parse = (t) => new Date(t.endsWith('Z') ? t : `${t}Z`)
  return formatDurationHms((parse(row.end_time) - parse(row.start_time)) / 1000)
}
