<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'

import { useSimStore } from '../../stores/sim'
import { REPORT_INTERVAL_MS, SIM_REPORT_INTERVAL_MS, TRACK_MAX_POINTS } from '../../utils/ride'

// 骑行面板（工单 05）：已骑时长 / 本地费用估算 / 轨迹上报状态。
// 「结束骑行」按钮（工单 06）：位置与地图归 RideView 管，点击只向上发 end 事件。
// 模拟移动控件由工单 10 接入。
const props = defineProps({
  // 进行中订单（开锁返回体或 GET /orders/me/current）：start_time / order_id 等
  order: { type: Object, required: true },
  // 已上报轨迹点数
  points: { type: Number, default: 0 },
  // 关锁请求进行中（按钮 loading）
  ending: { type: Boolean, default: false },
})
const emit = defineEmits(['end'])

const sim = useSimStore()

// 服务端时间是 naive UTC：补 Z 按 UTC 解析，避免被浏览器当作本地时区
function parseNaiveUtc(text) {
  return new Date(text.endsWith('Z') ? text : `${text}Z`)
}

// 时长每秒跳动
const now = ref(Date.now())
let tickTimer = null
onMounted(() => {
  tickTimer = setInterval(() => {
    now.value = Date.now()
  }, 1000)
})
onBeforeUnmount(() => clearInterval(tickTimer))

const elapsedSeconds = computed(() => {
  const started = parseNaiveUtc(props.order.start_time)
  return Math.max(0, Math.floor((now.value - started.getTime()) / 1000))
})

function formatDuration(totalSeconds) {
  const h = Math.floor(totalSeconds / 3600)
  const m = Math.floor((totalSeconds % 3600) / 60)
  const s = totalSeconds % 60
  const two = (n) => String(n).padStart(2, '0')
  return h > 0 ? `${h}:${two(m)}:${two(s)}` : `${two(m)}:${two(s)}`
}

// 本地费用估算（与后端计费规则一致）：时长 <= 免费时长 → 免费；
// 否则 ceil(时长秒 / 计费单位秒) × 1 元（单价 1 元/计费单位是代码字面量）
const fee = computed(() => {
  const { free_duration, billing_unit } = sim.scales
  if (elapsedSeconds.value <= free_duration) return null
  return Math.ceil(elapsedSeconds.value / billing_unit) * 1
})

// 上报节奏文案与 RideView 的定时器共用 utils/ride.js 常量（改节奏只动一处）
const reportIntervalText = computed(() =>
  sim.simMode
    ? `每 ${SIM_REPORT_INTERVAL_MS / 1000} 秒`
    : `每 ${REPORT_INTERVAL_MS / 1000} 秒`,
)
</script>

<template>
  <div class="ride-panel">
    <div class="title-row">
      <span class="title">骑行中</span>
      <el-tag type="success" size="small">订单 #{{ order.order_id }}</el-tag>
    </div>
    <div class="metrics">
      <div class="metric">
        <span class="label">已骑时长</span>
        <span class="value">{{ formatDuration(elapsedSeconds) }}</span>
      </div>
      <div class="metric">
        <span class="label">当前费用（估算）</span>
        <span class="value">{{ fee === null ? '免费' : `${fee} 元` }}</span>
      </div>
      <div class="metric">
        <span class="label">轨迹点数</span>
        <span class="value">{{ points }}</span>
      </div>
    </div>
    <div class="hint">轨迹{{ reportIntervalText }}上报一点，上限 {{ TRACK_MAX_POINTS }} 点后停止追加。</div>
    <div class="end-slot">
      <el-button type="danger" :loading="ending" @click="emit('end')">结束骑行</el-button>
    </div>
  </div>
</template>

<style scoped>
.ride-panel {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.title-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.title {
  font-size: 16px;
  font-weight: 700;
  color: var(--el-color-success);
}
.metrics {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.metric {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
}
.label {
  color: var(--el-text-color-secondary);
  font-size: 13px;
}
.value {
  font-size: 20px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}
.hint {
  color: var(--el-text-color-secondary);
  font-size: 12px;
  line-height: 1.5;
}
.end-slot {
  padding-top: 14px;
  border-top: 1px dashed var(--el-border-color-lighter);
}
</style>
