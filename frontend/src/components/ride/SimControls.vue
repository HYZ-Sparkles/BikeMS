<script setup>
import { useSimStore } from '../../stores/sim'
import { formatDistance } from '../../utils/format'
import { SIM_SPEED_MAX, SIM_SPEED_MIN } from '../../utils/ride'

// 模拟模式控件（工单 10）：全局开关 + 速度滑杆 + 选点/移动状态提示。
// 开关只翻全局模式（store.toggle，其他在线窗口经 AppHeader 轮询同步标识）；
// 插值引擎与地图状态归 RideView（useSimMovement），本组件纯展示 + 事件上抛。
defineProps({
  // 是否骑行中：决定提示口径（未骑行选当前位置 / 骑行中设目的地）
  riding: { type: Boolean, default: false },
  // 已选模拟位置
  hasPosition: { type: Boolean, default: false },
  // 目的地插值移动中 / 已到达（两者皆假 = 未设目的地或已停止）
  moving: { type: Boolean, default: false },
  arrived: { type: Boolean, default: false },
  // 骑行路线规划中（ADR 0009）：已设目的地、等路线就绪即起步
  planning: { type: Boolean, default: false },
  // 距目的地剩余米数（移动中展示进度，按路线剩余弧长）
  remainingM: { type: Number, default: null },
  // 模拟速度 m/s（v-model:speed，引擎在 RideView 读取）
  speed: { type: Number, required: true },
})
const emit = defineEmits(['update:speed', 'stop'])

const sim = useSimStore()

// 一键开关全局模拟模式：before-change 持 promise，等待期间开关自带 loading，
// 失败时拦截器已弹错、开关留在原状态（store 状态轮询自愈）
function onToggle() {
  return sim
    .toggle()
    .then(() => true)
    .catch(() => false)
}
</script>

<template>
  <div class="sim-controls">
    <div class="switch-row">
      <span class="title">模拟模式</span>
      <el-switch :model-value="sim.simMode" :before-change="onToggle" />
    </div>
    <template v-if="sim.simMode">
      <div class="speed-row">
        <span class="speed-label">速度</span>
        <el-slider
          class="speed-slider"
          :model-value="speed"
          :min="SIM_SPEED_MIN"
          :max="SIM_SPEED_MAX"
          :show-tooltip="false"
          @update:model-value="emit('update:speed', $event)"
        />
        <span class="speed-value">{{ speed }} m/s</span>
      </div>
      <div class="scales-hint">
        演示刻度已全局生效：免费 {{ sim.scales.free_duration }} 秒 · 计费单位
        {{ sim.scales.billing_unit }} 秒 · 静止超时
        {{ sim.scales.stationary_timeout }} 秒
      </div>
      <div class="state-hint">
        <template v-if="planning">正在规划骑行路线，稍候即沿道路前进……</template>
        <template v-else-if="moving">
          模拟移动中，距目的地剩 {{ formatDistance(remainingM ?? 0) }}；点击地图更换目的地。
          <el-button size="small" text type="primary" @click="emit('stop')">停止移动</el-button>
        </template>
        <template v-else-if="arrived">
          已到达目的地：保持静止即可演示自动锁车（静止超时后系统自动结算）。
        </template>
        <template v-else-if="riding && hasPosition">骑行中：点击地图设定目的地开始模拟移动。</template>
        <template v-else-if="riding">先点击地图设定当前位置，再点击设定目的地。</template>
        <template v-else-if="hasPosition">当前位置已设定，点击地图可重新选点。</template>
        <template v-else>点击地图设定当前位置，附近检索与开锁将以该点为圆心。</template>
      </div>
    </template>
  </div>
</template>

<style scoped>
.sim-controls {
  margin-bottom: 12px;
}
.switch-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.title {
  font-size: 16px;
  font-weight: 700;
}
.speed-row {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 12px;
}
.speed-label {
  color: var(--el-text-color-secondary);
  font-size: 13px;
}
.speed-slider {
  flex: 1;
}
.speed-value {
  width: 52px;
  text-align: right;
  font-size: 13px;
  font-variant-numeric: tabular-nums;
}
.scales-hint {
  margin-top: 8px;
  color: var(--el-text-color-secondary);
  font-size: 12px;
  line-height: 1.5;
}
.state-hint {
  margin-top: 6px;
  color: var(--el-color-warning);
  font-size: 12px;
  line-height: 1.5;
}
</style>
