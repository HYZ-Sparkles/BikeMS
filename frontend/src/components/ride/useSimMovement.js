import { computed, ref } from 'vue'

import { SIM_REPORT_INTERVAL_MS, SIM_SPEED_DEFAULT } from '../../utils/ride'

// 模拟移动插值引擎（工单 10）：只管「模拟位置在哪、往哪走、走多快」，
// 地图标记与轨迹上报的编排归 RideView。坐标全链路 GCJ-02，均为 [lng, lat]。
export function useSimMovement(onArrive) {
  // 模拟位置：地图选点设定；null = 未选点（位置源回退高德定位）
  const position = ref(null)
  // 移动速度 m/s：控件滑杆 v-model，移动中途可调（下一 tick 生效）
  const speed = ref(SIM_SPEED_DEFAULT)
  const destination = ref(null) // 目的地；null = 未设定
  const arrived = ref(false) // 到达后定格原地继续静止上报（演示自动锁车）

  const moving = computed(() => !!(destination.value && !arrived.value))

  // 距目的地剩余米数（移动中给控件展示进度，其余时刻 null）
  const remainingM = computed(() =>
    moving.value && position.value
      ? Math.round(distanceMeters(position.value, destination.value))
      : null,
  )

  function setPosition(pos) {
    position.value = [pos[0], pos[1]]
  }

  // 设定 / 更换目的地：再次点击地图即从当前位置重新规划直线
  function setDestination(pos) {
    destination.value = [pos[0], pos[1]]
    arrived.value = false
  }

  // 清除目的地（停止移动 / 结束骑行）：停在当前位置
  function clearDestination() {
    destination.value = null
    arrived.value = false
  }

  // 关闭模拟模式：模拟位置与目的地全部作废，位置源回到高德定位
  function reset() {
    clearDestination()
    position.value = null
  }

  // 每个上报 tick 调一次（与上报节奏同频，模拟模式 1 秒一步）：沿当前位置 →
  // 目的地的直线推进 speed × 上报间隔 米；步幅覆盖剩余距离即定格目的地并
  // 回调 onArrive（RideView 弹到达提示）。此后静止持续上报同一位置，正好
  // 演示静止超时自动锁车
  function tick() {
    if (!moving.value || !position.value) return
    const total = distanceMeters(position.value, destination.value)
    const stepM = speed.value * (SIM_REPORT_INTERVAL_MS / 1000)
    if (total <= stepM) {
      position.value = [...destination.value]
      arrived.value = true
      onArrive?.()
      return
    }
    const ratio = stepM / total
    position.value = [
      position.value[0] + (destination.value[0] - position.value[0]) * ratio,
      position.value[1] + (destination.value[1] - position.value[1]) * ratio,
    ]
  }

  return {
    position,
    speed,
    destination,
    arrived,
    moving,
    remainingM,
    setPosition,
    setDestination,
    clearDestination,
    reset,
    tick,
  }
}

// 两点直线距离（米）：演示插值用短距平面近似——经度按纬度余弦收缩，与后端
// haversine（watchdog 位移判定）在演示尺度（公里级）下误差可忽略
function distanceMeters(a, b) {
  const dx = (b[0] - a[0]) * Math.cos((a[1] * Math.PI) / 180) * 111320
  const dy = (b[1] - a[1]) * 110540
  return Math.hypot(dx, dy)
}
