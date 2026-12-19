<script setup>
import { onActivated, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'

import AppHeader from '../components/AppHeader.vue'
import RidePanel from '../components/ride/RidePanel.vue'
import SimControls from '../components/ride/SimControls.vue'
import { useSimMovement } from '../components/ride/useSimMovement'
import { ridesApi } from '../api/rides'
import { useSimStore } from '../stores/sim'
import { useUserStore } from '../stores/user'
import { loadAMap, SHANGHAI_CENTER } from '../utils/amap'
import { BIKE_STATUS_META, FAULT_TYPE_META, formatDistance, formatTime } from '../utils/format'
import { REPORT_INTERVAL_MS, SIM_REPORT_INTERVAL_MS } from '../utils/ride'

// 地图骑行界面（工单 05/06/10）：左侧高德地图 + 右侧边栏（模拟模式 / 附近检索 /
// 骑行面板切换；异常订单横幅常驻边栏顶部）。坐标全程 GCJ-02：高德定位原生即
// GCJ-02，与后端车辆 / 轨迹坐标一致，无需转换。
// 本页被 keep-alive 缓存（ADR 0010）：切走不销毁、定时器不停表（骑行人不看
// 手机车也在走），登出才回无痕初始态。
const sim = useSimStore()
const user = useUserStore()
const router = useRouter()

// ============================================================
// 地图与定位
// ============================================================
const mapEl = ref(null)
let AMap = null
let map = null
let geolocation = null
let meMarker = null
let bikeMarkers = []
let trackPolyline = null
let lastPosition = null // 最近已知位置（GCJ-02 [lng, lat]）

async function initMap() {
  AMap = await loadAMap(['AMap.Geolocation', 'AMap.Scale'])
  map = new AMap.Map(mapEl.value, { zoom: 15, center: SHANGHAI_CENTER, viewMode: '2D' })
  map.addControl(new AMap.Scale())
  // 模拟模式（工单 10）：开启时地图点击承担选点定位 / 设定目的地（见 onMapClick）
  map.on('click', onMapClick)
  geolocation = new AMap.Geolocation({ enableHighAccuracy: true, timeout: 8000 })
  locate()
}

function locate() {
  geolocation.getCurrentPosition((status, result) => {
    if (status !== 'complete' || !result.position) return // 定位失败保留默认视野
    lastPosition = [result.position.lng, result.position.lat]
    map.setCenter(lastPosition)
    syncMeMarker(lastPosition)
  })
}

// 创建 / 移动「当前位置」标记：真实定位与模拟位置（工单 10）共用
function syncMeMarker(pos) {
  if (!map) return
  if (!meMarker) {
    meMarker = new AMap.Marker({ position: pos, title: '当前位置', anchor: 'bottom-center' })
    map.add(meMarker)
  } else {
    meMarker.setPosition(pos)
  }
}

// 取「最新位置」：模拟模式已选点时模拟位置即当前位置（选点定位不再走高德）；
// 否则 Geolocation 实测优先，拿不到（超时 / 拒绝授权）回退最近已知
// 位置——骑行上报不因单次定位失败而断流
function currentPosition() {
  if (sim.simMode && simPosition.value) {
    return Promise.resolve(simPosition.value)
  }
  return new Promise((resolve) => {
    if (!geolocation) {
      resolve(lastPosition)
      return
    }
    geolocation.getCurrentPosition((status, result) => {
      if (status === 'complete' && result.position) {
        lastPosition = [result.position.lng, result.position.lat]
      }
      resolve(lastPosition)
    })
  })
}

// ============================================================
// 找车：半径检索 → 列表 → 车辆详情弹窗 → 发起骑行
// ============================================================
const RADIUS_OPTIONS = [500, 1000, 2000]
const radius = ref(1000)
const searching = ref(false)
const nearbyBikes = ref([])

async function searchNearby() {
  searching.value = true
  try {
    const pos = await currentPosition()
    if (!pos) {
      ElMessage.warning('尚未获取到当前位置，请稍后重试')
      return
    }
    const { data } = await ridesApi.nearby(pos[0], pos[1], radius.value)
    nearbyBikes.value = data
    drawBikeMarkers(data)
    if (data.length === 0) ElMessage.info('附近没有可用车辆')
  } finally {
    searching.value = false
  }
}

function drawBikeMarkers(bikes) {
  clearBikeMarkers()
  bikeMarkers = bikes.map((bike) => {
    const marker = new AMap.Marker({
      position: [bike.x, bike.y],
      anchor: 'center',
      // 内联样式：地图容器不受 scoped 样式作用
      content: `<div style="min-width:20px;padding:0 6px;height:20px;line-height:20px;text-align:center;background:#409eff;color:#fff;border-radius:10px;font-size:12px;box-shadow:0 1px 4px rgba(0,0,0,.3);">#${bike.bike_id}</div>`,
    })
    marker.on('click', () => openDetail(bike))
    return marker
  })
  map.add(bikeMarkers)
}

function clearBikeMarkers() {
  if (bikeMarkers.length > 0) map.remove(bikeMarkers)
  bikeMarkers = []
}

const detailVisible = ref(false)
const detailLoading = ref(false)
const detail = ref(null)

async function openDetail(bike) {
  // 点列表项 / 地图标记：地图聚焦 + 拉取车辆详情弹窗
  map.setZoomAndCenter(17, [bike.x, bike.y])
  detail.value = null
  detailVisible.value = true
  detailLoading.value = true
  try {
    const { data } = await ridesApi.detail(bike.bike_id)
    detail.value = data
  } finally {
    detailLoading.value = false
  }
}

async function onUnlock() {
  if (!detail.value) return
  const pos = await currentPosition()
  if (!pos) {
    ElMessage.warning('尚未获取到当前位置，无法开锁')
    return
  }
  // 失败由 request 拦截器统一弹出后端具体原因（如「余额不足 1 元」）
  const { data } = await ridesApi.unlock(detail.value.bike_id, pos[0], pos[1])
  detailVisible.value = false
  clearBikeMarkers()
  nearbyBikes.value = []
  enterRiding(data)
}

// ============================================================
// 骑行：面板 + 轨迹周期上报 + 轨迹线
// ============================================================
const currentOrder = ref(null)
const reportedPoints = ref(0)
const trackPoints = ref([]) // [[x, y, "ts"], ...]，尾点即实时位置（与后端结构一致）

// 上报节奏常量见 utils/ride.js（与 RidePanel 展示文案共用一份）
let reportTimer = null

function naiveUtcText(date = new Date()) {
  // 与后端轨迹时间格式一致：naive UTC 的 %Y-%m-%dT%H:%M:%S
  return date.toISOString().slice(0, 19)
}

function enterRiding(order) {
  currentOrder.value = order
  trackPoints.value = Array.isArray(order.track) ? [...order.track] : []
  reportedPoints.value = trackPoints.value.length
  // 模拟模式下恢复进行中订单（重进界面 / 换窗口 / 刚开锁）：位置源从轨迹尾点
  // 接管——否则回落到本机真实定位，会把异地坐标混进同一订单的模拟轨迹
  if (sim.simMode) {
    adoptSimPositionFromOrder()
  }
  drawTrack()
  startReportTimer()
  startOrderWatch()
}

function startReportTimer() {
  stopReportTimer()
  const interval = sim.simMode ? SIM_REPORT_INTERVAL_MS : REPORT_INTERVAL_MS
  reportTimer = setInterval(reportTrackPoint, interval)
}

function stopReportTimer() {
  if (reportTimer) {
    clearInterval(reportTimer)
    reportTimer = null
  }
}

// ============================================================
// 订单看护轮询（工单 07）：订单被系统结束（watchdog 自动锁车 / 管理员
// 强制结束）时收起面板并展示结算结果
// ============================================================
let orderWatchTimer = null

function startOrderWatch() {
  stopOrderWatch()
  // 演示刻度下静止超时最短 60 秒，2 秒粒度足够跟上演示节奏
  const interval = sim.simMode ? 2000 : 5000
  orderWatchTimer = setInterval(checkOrderEnded, interval)
}

function stopOrderWatch() {
  if (orderWatchTimer) {
    clearInterval(orderWatchTimer)
    orderWatchTimer = null
  }
}

async function checkOrderEnded() {
  const order = currentOrder.value
  if (!order || ending.value) return
  try {
    const { data } = await ridesApi.currentOrder({ silent: true })
    if (data) return // 仍在进行中
    // 已被系统结束：拉最近一单结算结果（order_id 比对防串台）并收起面板
    const { data: last } = await ridesApi.lastOrder({ silent: true })
    exitRiding()
    if (last && last.order_id === order.order_id) {
      showSettlementResult(last, '订单已被系统结束（静止超时自动锁车或管理员强制结束）')
    }
    await loadAbnormalOrders()
  } catch {
    /* 轮询失败静默：下个周期重试 */
  }
}

// 骑行中切换全局模拟模式：按新节奏重排上报定时器与订单看护轮询；
// 关闭模拟时模拟位置与目的地作废（位置源立即回到高德定位并重新定位）；
// 开启模拟时从轨迹尾点接管车辆（同 enterRiding 的恢复口径）
watch(
  () => sim.simMode,
  (on) => {
    if (!on) {
      resetSimMovement()
      locate()
    } else if (currentOrder.value) {
      adoptSimPositionFromOrder()
    }
    if (currentOrder.value) {
      startReportTimer()
      startOrderWatch()
    }
  },
)

async function reportTrackPoint() {
  const order = currentOrder.value
  if (!order || !map) return
  // 模拟移动（工单 10）：每 tick 先沿目的地推进一步（速度 × 上报间隔）再上报
  // 新位置——meMarker 随模拟位置变化延伸，轨迹线由下方 appended 分支延伸
  tickSimMovement()
  const pos = await currentPosition()
  if (!pos) return
  try {
    const { data } = await ridesApi.reportTrack(order.order_id, pos[0], pos[1])
    reportedPoints.value = data.points
    // 只有服务端真正追加（appended）才延伸本地轨迹线：已满 2000 点上限后
    // 服务端停止追加，本地线也要停，否则展示会超出服务端事实
    if (data.appended) {
      trackPoints.value.push([pos[0], pos[1], naiveUtcText()])
      drawTrack()
    }
  } catch (error) {
    // 409 = 订单刚被系统结束（watchdog / 强制结束）：立即核对收口，
    // 由订单看护逻辑收起面板并展示结算结果；其余瞬时失败下个周期重试
    if (error?.response?.status === 409) {
      checkOrderEnded()
    }
  }
}

function drawTrack() {
  if (!map || trackPoints.value.length === 0) return
  const path = trackPoints.value.map((p) => [p[0], p[1]])
  if (!trackPolyline) {
    trackPolyline = new AMap.Polyline({
      path,
      strokeColor: '#409eff',
      strokeWeight: 6,
      strokeOpacity: 0.9,
      showDir: true,
    })
    map.add(trackPolyline)
  } else {
    trackPolyline.setPath(path)
  }
}

function exitRiding() {
  stopReportTimer()
  stopOrderWatch()
  // 订单被系统结束（静止超时自动锁车 / 管理员强制结束）时，结束骑行弹窗
  // 已失效：统一在退出骑行时收起，避免残留弹窗被重复提交
  endDialogVisible.value = false
  currentOrder.value = null
  trackPoints.value = []
  reportedPoints.value = 0
  // 模拟移动收尾：清除目的地（标记随 watch 移除；模拟位置保留——车停在落点，
  // 可继续演示检索）
  clearDestination()
  if (trackPolyline) {
    map.remove(trackPolyline)
    trackPolyline = null
  }
}

// ============================================================
// 模拟模式（工单 10）：模拟位置源 + 目的地插值移动 + 控件编排。
// 插值引擎在 components/ride/useSimMovement.js、控件在 SimControls.vue，
// 这里只负责把它们接上地图与上报循环
// ============================================================
const {
  position: simPosition,
  speed: simSpeed,
  destination: simDestination,
  moving: simMoving,
  arrived: simArrived,
  planning: simPlanning,
  routePath: simRoutePath,
  remainingM: simRemainingM,
  setPosition: simSetPosition,
  setDestination,
  clearDestination,
  reset: resetSimMovement,
  tick: tickSimMovement,
} = useSimMovement(
  () => {
    // 到达目的地：定格原地继续上报，正好演示静止超时自动锁车（订单看护轮询收口）
    ElMessage.success('已到达目的地，保持静止即可演示自动锁车')
  },
  () => {
    // 路线规划失败（ADR 0009）：回退直线前进，演示不中断
    ElMessage.warning('骑行路线规划失败，将按直线前进')
  },
)

// 模拟位置变化（选点 / 插值推进）同步「当前位置」标记
watch(simPosition, (pos) => {
  if (pos) syncMeMarker(pos)
})

// 模拟模式下把位置源接到车辆当前事实位置：轨迹尾点优先，无轨迹回退开锁起点
// （恢复进行中订单 / 骑行中开启模拟时调用，见 enterRiding 与 simMode watch）
function adoptSimPositionFromOrder() {
  const pts = trackPoints.value
  if (pts.length > 0) {
    simSetPosition([pts[pts.length - 1][0], pts[pts.length - 1][1]])
  } else if (currentOrder.value) {
    const order = currentOrder.value
    simSetPosition([order.start_location_x, order.start_location_y])
  }
}

let destMarker = null

// 目的地标记完全由引擎目的地派生：设定/换点重画，清除即移除——替代原先在
// 地图点击/停止移动/结束骑行/关模拟四处手工成对调用的散点同步
watch(simDestination, (pos) => {
  if (pos && map) {
    drawDestMarker(pos)
  } else {
    clearDestMarker()
  }
})

// 到达后车辆已停在终点，橙色「终点」标记与路线引导虚线不再有指向意义，随即移除
watch(simArrived, (on) => {
  if (on) {
    clearDestMarker()
    clearRouteLine()
  }
})

// 目的地标记（橙色「终点」）：由上面的 watch 按 simDestination 增删，这里只管
// 建与删两件本体事
function drawDestMarker(pos) {
  clearDestMarker()
  destMarker = new AMap.Marker({
    position: pos,
    title: '目的地',
    anchor: 'center',
    // 内联样式：地图容器不受 scoped 样式作用
    content: `<div style="min-width:34px;padding:0 8px;height:22px;line-height:22px;text-align:center;background:#e6a23c;color:#fff;border-radius:11px;font-size:12px;box-shadow:0 1px 4px rgba(0,0,0,.3);">终点</div>`,
  })
  map.add(destMarker)
}

function clearDestMarker() {
  if (destMarker) {
    map.remove(destMarker)
    destMarker = null
  }
}

// 规划路线引导虚线（ADR 0009）：与「终点」标记同生命周期，由引擎路线状态派生——
// 规划成功 / 换点重画（watch simRoutePath），直线回退 / 清除 / 到达即移除
let routeLine = null

watch(simRoutePath, (pts) => {
  if (pts && map && pts.length >= 2) {
    drawRouteLine(pts)
  } else {
    clearRouteLine()
  }
})

function drawRouteLine(pts) {
  clearRouteLine()
  routeLine = new AMap.Polyline({
    path: pts,
    strokeColor: '#e6a23c',
    strokeWeight: 4,
    strokeOpacity: 0.7,
    strokeStyle: 'dashed',
    zIndex: 40, // 压在蓝色轨迹线（默认 50）之下：引导是计划、轨迹是事实
  })
  map.add(routeLine)
}

function clearRouteLine() {
  if (routeLine) {
    map.remove(routeLine)
    routeLine = null
  }
}

// 模拟模式下的地图点击语义：骑行中且已选点 → 点击即目的地（再次点击即换目的地，
// 中途改速下一 tick 生效）；尚无模拟位置（含骑行中才开启模拟的首击）→ 先落地
// 当前位置。非模拟模式点击不介入：位置一律走高德定位
function onMapClick(e) {
  if (!sim.simMode) return
  const pos = [e.lnglat.lng, e.lnglat.lat]
  if (currentOrder.value && simPosition.value) {
    setDestination(pos)
  } else {
    simSetPosition(pos)
    if (currentOrder.value) {
      ElMessage.info('已设定当前位置：再次点击地图设定目的地')
    }
  }
}

// 控件「停止移动」直达 clearDestination（标记随 watch 移除），车停在当前
// 模拟位置继续静止上报

// ============================================================
// 关锁结算与异常订单（工单 06）；关锁弹窗可附带故障报修（工单 08）
// ============================================================
const ending = ref(false)

// 结束骑行弹窗：勾选「车辆故障」时随关锁提交报修（仅在关锁流程发起）
const endDialogVisible = ref(false)
const faultChecked = ref(false)
const faultForm = reactive({ fault_type: null, description: '' })

function onEndClick() {
  // 每次打开复位：上一次的勾选 / 描述不带入本次关锁
  faultChecked.value = false
  faultForm.fault_type = null
  faultForm.description = ''
  endDialogVisible.value = true
}

// 关锁终点：定位优先（模拟模式含选点位置）；拿不到定位回退轨迹尾点
// （与 auto 结算同口径），再退起点
function lockEndPoint() {
  return currentPosition().then((pos) => {
    if (pos) return pos
    const pts = trackPoints.value
    if (pts.length > 0) return [pts[pts.length - 1][0], pts[pts.length - 1][1]]
    const order = currentOrder.value
    return [order.start_location_x, order.start_location_y]
  })
}

async function onEndRide() {
  if (faultChecked.value && faultForm.fault_type == null) {
    ElMessage.warning('勾选车辆故障后请选择故障类型')
    return
  }
  const order = currentOrder.value
  if (!order) return
  const [x, y] = await lockEndPoint()
  ending.value = true
  try {
    const fault = faultChecked.value
      ? { fault_type: faultForm.fault_type, description: faultForm.description || null }
      : undefined
    const { data } = await ridesApi.lock(order.order_id, x, y, fault)
    endDialogVisible.value = false
    exitRiding()
    showSettlementResult(data)
    if (data.fault_id != null) {
      ElMessage.success(`报修 #${data.fault_id} 已提交，车辆已转故障，信用分奖励 +5（触及上限 200 后不再加分）`)
    }
    await loadAbnormalOrders()
  } finally {
    ending.value = false
  }
}

// 关锁结果反馈：已完成 → 成功提示；余额不足 → 引导充值（订单已转异常，ADR 0004）。
// reason 用于系统结束（自动锁车 / 强制结束）时说明来由（工单 07）
function showSettlementResult(result, reason = '') {
  const prefix = reason ? `${reason}。` : ''
  const feeText = Number(result.fee) === 0 ? '本次骑行免费' : `本次费用 ${result.fee} 元`
  if (result.status === 1) {
    ElMessage.success(`${prefix}骑行结束，${feeText}，余额 ${result.balance} 元`)
    return
  }
  ElMessageBox.confirm(
    `${prefix}余额不足，订单 #${result.order_id} 已转入异常状态，待支付 ${result.fee} 元。充值后可在本页横幅中结算，结清前无法开始新骑行。`,
    '骑行结束',
    { confirmButtonText: '去充值', cancelButtonText: '稍后处理', type: 'warning' },
  )
    .then(() => router.push({ name: 'me' }))
    .catch(() => {})
}

// 未结清异常订单横幅：进入界面 / 关锁 / 结算后刷新（充值在用户管理界面完成）
const abnormalOrders = ref([])
const settlingId = ref(null)

async function loadAbnormalOrders() {
  const { data } = await ridesApi.abnormalOrders()
  abnormalOrders.value = data
}

async function onSettle(order) {
  settlingId.value = order.order_id
  try {
    const { data } = await ridesApi.settle(order.order_id)
    ElMessage.success(`订单 #${order.order_id} 已结清，扣费 ${data.fee} 元，余额 ${data.balance} 元`)
    await loadAbnormalOrders()
  } finally {
    settlingId.value = null
  }
}

// ============================================================
// 生命周期：挂载（先地图后恢复）/ 激活对账 / 登出清态 / 卸载清理。
// 本页被 keep-alive 缓存（ADR 0010）：切走只失活不卸载，上报与订单看护
// 定时器不停表——模拟移动在后台照常推进，订单被系统结束时结算通知全局弹出
// ============================================================
onMounted(async () => {
  await initMap()
  // 异常订单横幅与骑行恢复并行加载：横幅失败不阻塞面板恢复
  loadAbnormalOrders().catch(() => {})
  try {
    const { data } = await ridesApi.currentOrder()
    if (data) enterRiding(data)
  } catch {
    /* 拦截器已弹错：保持找车面板 */
  }
})

onActivated(() => {
  // 首次挂载（地图未就绪）由 onMounted 全量恢复，跳过；此后每次切回做轻量对账
  if (!map || !user.isLoggedIn) return
  // DOM 重新插入文档后让高德按容器尺寸自适应重绘一次（防御性）
  window.dispatchEvent(new Event('resize'))
  loadAbnormalOrders().catch(() => {})
  // 无进行中订单时尝试恢复（换号重登后等同首次进入；有单则后台轮询已保持事实）
  if (!currentOrder.value) {
    ridesApi
      .currentOrder({ silent: true })
      .then(({ data }) => {
        if (data) enterRiding(data)
      })
      .catch(() => {})
  }
})

// 登出 / 改密即吊销登录态（ADR 0007）：缓存实例立即停表并回到无痕初始态——
// 防止上一个账号的定时器继续打接口（401 风暴）与换号数据串台（ADR 0010）
watch(
  () => user.isLoggedIn,
  (loggedIn) => {
    if (loggedIn) return
    exitRiding()
    resetSimMovement()
    abnormalOrders.value = []
    nearbyBikes.value = []
    reportedPoints.value = 0
    clearBikeMarkers()
    if (meMarker) {
      map.remove(meMarker)
      meMarker = null
    }
    if (trackPolyline) {
      map.remove(trackPolyline)
      trackPolyline = null
    }
    detailVisible.value = false
    endDialogVisible.value = false
    lastPosition = null
    if (!sim.simMode) locate()
  },
)

onBeforeUnmount(() => {
  stopReportTimer()
  stopOrderWatch()
  if (map) {
    map.destroy()
    map = null
  }
})
</script>

<template>
  <!-- direction 显式声明：AppHeader 是包装组件，容器探测不到内部 el-header，
       不加会被当作横向布局，页头挤成左侧窄块 -->
  <el-container class="page" direction="vertical">
    <AppHeader />
    <el-main class="main">
      <div ref="mapEl" class="map"></div>
      <!-- 侧栏浮层（ADR 0011）：地图全幅铺底，面板改悬浮白卡；容器自身
           pointer-events:none，卡片间空隙的拖拽/缩放直接落到地图上 -->
      <div class="sidebar">
        <div class="float-card">
          <!-- 模拟模式（工单 10）：开关一键切全局演示刻度；开启后显示选点定位 /
               目的地插值移动控件（速度可调，每 1 秒一步随上报节奏前进） -->
          <SimControls
            v-model:speed="simSpeed"
            :riding="!!currentOrder"
            :has-position="!!simPosition"
            :moving="simMoving"
            :arrived="simArrived"
            :planning="simPlanning"
            :remaining-m="simRemainingM"
            @stop="clearDestination"
          />
        </div>
        <!-- 未结清异常订单横幅（ADR 0004）：常驻顶部，充值后在此主动结算 -->
        <el-alert
          v-for="o in abnormalOrders"
          :key="o.order_id"
          class="abnormal-banner"
          type="warning"
          :closable="false"
          show-icon
          :title="`订单 #${o.order_id} 待支付 ${o.fee} 元，结清后才能骑行`"
        >
          <div class="banner-actions">
            <el-button
              size="small"
              type="warning"
              :loading="settlingId === o.order_id"
              @click="onSettle(o)"
            >
              立即结算
            </el-button>
            <el-button size="small" text @click="router.push({ name: 'me' })">去充值</el-button>
          </div>
        </el-alert>
        <div v-if="currentOrder" class="float-card">
          <RidePanel
            :order="currentOrder"
            :points="reportedPoints"
            :ending="ending"
            @end="onEndClick"
          />
        </div>
        <div v-else class="float-card">
          <div class="panel-title">附近车辆</div>
          <div class="search-row">
            <el-select v-model="radius" style="width: 110px" @change="nearbyBikes = []">
              <el-option v-for="r in RADIUS_OPTIONS" :key="r" :label="`${r} 米`" :value="r" />
            </el-select>
            <el-button type="primary" :loading="searching" @click="searchNearby">
              检索附近车辆
            </el-button>
          </div>
          <el-empty
            v-if="nearbyBikes.length === 0"
            description="暂无检索结果"
            :image-size="80"
          />
          <ul v-else class="bike-list">
            <li v-for="bike in nearbyBikes" :key="bike.bike_id" @click="openDetail(bike)">
              <span class="bike-id">#{{ bike.bike_id }}</span>
              <span class="bike-dist">{{ formatDistance(bike.distance_m) }}</span>
              <span class="bike-rides">已骑 {{ bike.total_rides }} 次</span>
            </li>
          </ul>
        </div>
      </div>
    </el-main>

    <!-- 车辆详情弹窗 -->
    <el-dialog v-model="detailVisible" title="车辆详情" width="420px">
      <div v-loading="detailLoading" class="detail-body">
        <el-descriptions v-if="detail" :column="1" border>
          <el-descriptions-item label="车辆编号">#{{ detail.bike_id }}</el-descriptions-item>
          <el-descriptions-item label="状态">
            <el-tag :type="BIKE_STATUS_META[detail.status]?.tag ?? 'info'" size="small">
              {{ BIKE_STATUS_META[detail.status]?.label ?? '未知' }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="位置">
            {{ detail.current_x?.toFixed(6) }}, {{ detail.current_y?.toFixed(6) }}
          </el-descriptions-item>
          <el-descriptions-item label="总骑行次数">{{ detail.total_rides }}</el-descriptions-item>
          <el-descriptions-item label="最后维护时间">
            {{ formatTime(detail.last_maintenance) }}
          </el-descriptions-item>
          <el-descriptions-item label="录入时间">
            {{ formatTime(detail.created_at) }}
          </el-descriptions-item>
        </el-descriptions>
      </div>
      <template #footer>
        <el-button @click="detailVisible = false">关闭</el-button>
        <el-button
          type="primary"
          :disabled="!detail || detail.status !== 0"
          @click="onUnlock"
        >
          发起骑行
        </el-button>
      </template>
    </el-dialog>

    <!-- 结束骑行弹窗（工单 08）：关锁前可勾选「车辆故障」随关锁提交报修 -->
    <el-dialog v-model="endDialogVisible" title="结束骑行" width="440px">
      <el-alert
        class="end-hint"
        type="info"
        :closable="false"
        show-icon
        title="按当前时刻结算：免费窗口内免费，超出后从开锁起按计费单位计费"
      />
      <el-checkbox v-model="faultChecked">车辆故障（随关锁提交报修）</el-checkbox>
      <template v-if="faultChecked">
        <el-form label-position="top" class="fault-form">
          <el-form-item label="故障类型" required>
            <el-select
              v-model="faultForm.fault_type"
              placeholder="选择故障类型"
              style="width: 100%"
            >
              <el-option
                v-for="(meta, type) in FAULT_TYPE_META"
                :key="type"
                :label="meta.label"
                :value="Number(type)"
              />
            </el-select>
          </el-form-item>
          <el-form-item label="故障描述（可选）">
            <el-input
              v-model="faultForm.description"
              type="textarea"
              :rows="2"
              maxlength="500"
              show-word-limit
              placeholder="补充故障情况，帮助运维定位"
            />
          </el-form-item>
        </el-form>
        <div class="fault-hint">
          提交后车辆立即转故障（不再被检索 / 开锁），报修奖励信用分 +5（上限 200，触顶不再加）；免费窗口内关锁报修不产生费用。
        </div>
      </template>
      <template #footer>
        <el-button @click="endDialogVisible = false">取消</el-button>
        <el-button type="danger" :loading="ending" @click="onEndRide">结束骑行</el-button>
      </template>
    </el-dialog>
  </el-container>
</template>

<style scoped>
.page {
  height: 100%;
}
/* 全幅地图 + 右侧浮层面板（ADR 0011）：main 相对定位作地图画布，
   面板列绝对悬浮其上；溢出隐藏沿用，不出现页面级滚动条 */
.main {
  position: relative;
  padding: 0;
  overflow: hidden;
}
.map {
  position: absolute;
  inset: 0;
}
.sidebar {
  position: absolute;
  top: 16px;
  right: 16px;
  bottom: 16px;
  box-sizing: border-box;
  width: 360px;
  display: flex;
  flex-direction: column;
  gap: 12px;
  overflow-y: auto;
  z-index: 1;
  /* 空隙穿透：容器不接事件，只有卡片本身可交互（下方注释） */
  pointer-events: none;
}
.sidebar > * {
  pointer-events: auto;
  flex-shrink: 0;
  animation: rise-in var(--motion-slow) var(--ease-out) both;
}
.sidebar > *:nth-child(2) {
  animation-delay: 60ms;
}
.sidebar > *:nth-child(3) {
  animation-delay: 120ms;
}
.sidebar > *:nth-child(n + 4) {
  animation-delay: 180ms;
}
/* 悬浮白卡：近实心白 + 柔和大阴影 + 轻磨砂，与暖色底图分层 */
.float-card {
  padding: 16px;
  border-radius: 12px;
  background: rgba(255, 255, 255, 0.96);
  box-shadow: 0 8px 32px rgba(29, 29, 29, 0.12);
  backdrop-filter: blur(6px);
}
.abnormal-banner {
  border-radius: 12px;
  box-shadow: 0 8px 32px rgba(29, 29, 29, 0.12);
}
.banner-actions {
  display: flex;
  gap: 8px;
  margin-top: 6px;
}
.panel-title {
  margin-bottom: 12px;
  font-size: 16px;
  font-weight: 700;
}
.search-row {
  display: flex;
  gap: 10px;
  margin-bottom: 12px;
}
.bike-list {
  margin: 0;
  padding: 0;
  list-style: none;
}
.bike-list li {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 9px 8px;
  border-bottom: 1px solid var(--el-border-color-lighter);
  cursor: pointer;
  transition: background var(--motion-fast) ease;
}
.bike-list li:hover {
  background: var(--el-fill-color-light);
}
.bike-id {
  font-weight: 700;
  color: var(--el-color-primary);
}
.bike-dist {
  flex: 1;
  color: var(--el-text-color-primary);
}
.bike-rides {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.detail-body {
  min-height: 80px;
}
.end-hint {
  margin-bottom: 12px;
}
.fault-form {
  margin-top: 10px;
}
.fault-hint {
  color: var(--el-text-color-secondary);
  font-size: 12px;
  line-height: 1.5;
}
</style>
