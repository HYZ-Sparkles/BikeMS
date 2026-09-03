import { computed, ref, shallowRef } from 'vue'

import { loadAMap } from '../../utils/amap'
import { SIM_REPORT_INTERVAL_MS, SIM_SPEED_DEFAULT } from '../../utils/ride'

// 模拟移动引擎（工单 10 / ADR 0009）：只管「模拟位置在哪、往哪走、走多快」，
// 地图标记与轨迹上报的编排归 RideView。坐标全链路 GCJ-02，均为 [lng, lat]。
// 目的地移动沿高德骑行规划路线的弧长推进（结算距离 = 轨迹折线长度的既有口径
// 自然产出沿路距离）；规划失败回退直线，兜底不中断演示。
export function useSimMovement(onArrive, onRouteFallback) {
  // 模拟位置：地图选点设定；null = 未选点（位置源回退高德定位）
  const position = ref(null)
  // 移动速度 m/s：控件滑杆 v-model，移动中途可调（下一 tick 生效）
  const speed = ref(SIM_SPEED_DEFAULT)
  const destination = ref(null) // 目的地；null = 未设定
  const arrived = ref(false) // 到达后定格原地继续静止上报（演示自动锁车）
  // 骑行路线规划中：此间 tick 不推进（等路线就绪再起步）
  const planning = ref(false)
  // 规划出的路线折线（首点为出发时位置）：null = 未规划 / 规划失败的直线回退态；
  // RideView 据此画引导虚线（与「终点」标记同生命周期，ADR 0009）
  const routePath = shallowRef(null)

  const moving = computed(() => !!(destination.value && !arrived.value))

  // 距目的地剩余米数（移动中给控件展示进度）：有路线按剩余弧长，直线回退按
  // 直线距离；规划期间无意义返回 null
  const remainingM = computed(() => {
    if (!moving.value || !position.value || planning.value) return null
    if (path) return Math.round(totalLen - progressM)
    return Math.round(distanceMeters(position.value, destination.value))
  })

  // 折线弧长推进的簿记（非响应式）：path 顶点数组、cum[i] = path[0..i] 累计
  // 弧长（米）、progressM = 当前已推进弧长、segIdx = 当前所在线段（单调推进缓存）
  let path = null
  let cum = null
  let totalLen = 0
  let progressM = 0
  let segIdx = 0
  let planSeq = 0 // 异步规划代际：换点 / 清除后旧结果作废

  function setPosition(pos) {
    position.value = [pos[0], pos[1]]
  }

  // 设定 / 更换目的地：从当前位置规划骑行路线，再次点击即重新规划
  // （旧异步结果按代际作废）；规划失败回退直线并回调 onRouteFallback 提示
  function setDestination(pos) {
    destination.value = [pos[0], pos[1]]
    arrived.value = false
    clearRoute()
    if (position.value) planFromCurrent()
  }

  async function planFromCurrent() {
    const from = position.value
    const seq = ++planSeq
    planning.value = true
    try {
      const pts = await planRidingRoute(from, destination.value)
      if (seq !== planSeq || !destination.value) return
      buildPath([from, ...pts])
      routePath.value = path ? [...path] : null
      if (!path) onRouteFallback?.() // 路线退化成一点：同失败口径走直线
    } catch {
      if (seq !== planSeq) return
      routePath.value = null
      onRouteFallback?.()
    } finally {
      if (seq === planSeq) planning.value = false
    }
  }

  function buildPath(pts) {
    // 去除相邻重复点，避免零长线段插值除零
    const dedup = [pts[0]]
    for (const p of pts.slice(1)) {
      const last = dedup[dedup.length - 1]
      if (p[0] !== last[0] || p[1] !== last[1]) dedup.push(p)
    }
    if (dedup.length < 2) {
      path = null
      cum = null
      totalLen = 0
      progressM = 0
      segIdx = 0
      return
    }
    path = dedup
    cum = [0]
    for (let i = 1; i < path.length; i++) {
      cum.push(cum[i - 1] + distanceMeters(path[i - 1], path[i]))
    }
    totalLen = cum[cum.length - 1]
    progressM = 0
    segIdx = 0
  }

  function clearRoute() {
    path = null
    cum = null
    totalLen = 0
    progressM = 0
    segIdx = 0
    routePath.value = null
  }

  // 清除目的地（停止移动 / 结束骑行）：停在当前位置
  function clearDestination() {
    planSeq++ // 在途规划作废
    planning.value = false
    destination.value = null
    arrived.value = false
    clearRoute()
  }

  // 关闭模拟模式：模拟位置与目的地全部作废，位置源回到高德定位
  function reset() {
    clearDestination()
    position.value = null
  }

  // 每个上报 tick 调一次（与上报节奏同频，模拟模式 1 秒一步）：沿路线折线
  // （或直线回退）推进 speed × 上报间隔 的弧长；推进覆盖剩余弧长即定格路线
  // 终点并回调 onArrive（RideView 弹到达提示）。此后静止持续上报同一位置，
  // 正好演示静止超时自动锁车
  function tick() {
    if (!moving.value || !position.value || planning.value) return
    const stepM = speed.value * (SIM_REPORT_INTERVAL_MS / 1000)
    if (path) {
      progressM = Math.min(progressM + stepM, totalLen)
      if (progressM >= totalLen) {
        position.value = [...path[path.length - 1]]
        arrived.value = true
        onArrive?.()
        return
      }
      while (cum[segIdx + 1] < progressM) segIdx++
      const segLen = cum[segIdx + 1] - cum[segIdx]
      const ratio = segLen > 0 ? (progressM - cum[segIdx]) / segLen : 0
      const a = path[segIdx]
      const b = path[segIdx + 1]
      position.value = [a[0] + (b[0] - a[0]) * ratio, a[1] + (b[1] - a[1]) * ratio]
      return
    }
    const total = distanceMeters(position.value, destination.value)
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
    planning,
    routePath,
    moving,
    remainingM,
    setPosition,
    setDestination,
    clearDestination,
    reset,
    tick,
  }
}

// 高德骑行路线规划（ADR 0009）：AMap.Riding 插件经共享装载器按需补装，
// 返回途经折线 [[lng, lat], ...]（不含传入起点，首点为道路吸附后的最近起点）。
// JS API 2.0 的路线对象是 { distance, time, rides[] }——折线在分段 rides[].path
// （实测无 route.path / route.steps，按旧结构解析会拿到空数组被误判失败回退直线）。
// status 非 complete / 无路线 / 空路径均按失败处理，由调用方回退直线
async function planRidingRoute(from, to) {
  const AMap = await loadAMap(['AMap.Riding'])
  return new Promise((resolve, reject) => {
    const riding = new AMap.Riding()
    riding.search(from, to, (status, result) => {
      if (status !== 'complete' || !result?.routes?.length) {
        reject(new Error('riding plan failed'))
        return
      }
      const route = result.routes[0]
      let raw = route.path
      if (!raw) {
        const segments = route.rides ?? route.steps ?? []
        raw = segments.flatMap((s) => s.path ?? [])
      }
      const pts = raw.map((p) => [p.lng ?? p[0], p.lat ?? p[1]])
      if (pts.length < 2) {
        reject(new Error('empty riding path'))
        return
      }
      resolve(pts)
    })
  })
}

// 两点直线距离（米）：演示插值用短距平面近似——经度按纬度余弦收缩，与后端
// haversine（watchdog 位移判定）在演示尺度（公里级）下误差可忽略
function distanceMeters(a, b) {
  const dx = (b[0] - a[0]) * Math.cos((a[1] * Math.PI) / 180) * 111320
  const dy = (b[1] - a[1]) * 110540
  return Math.hypot(dx, dy)
}
