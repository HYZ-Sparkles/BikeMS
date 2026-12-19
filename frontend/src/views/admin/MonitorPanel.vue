<script setup>
// 车辆监控面板（工单 12）：管理后台地图监控全部车辆。
// - 位置口径由后端 /admin/bikes/monitor 给出：骑行中 = 进行中订单轨迹尾点
//   （随上报实时移动），其余状态 = 关锁定格的最近一次骑行终点；
// - 四态着色（正常绿 / 骑行中蓝 / 故障橙 / 报废灰），状态筛选决定渲染集合——
//   报废默认不选（默认不出现在监控视图），勾选即筛出；
// - 7.9 万辆全量用 AMap.MarkerCluster 点聚合渲染，聚合圆取簇内占比最高的
//   状态色 + 数量，放大到单点后是四色圆点（着色方案：聚合主色分档，简单可辨）；
// - 轮询：每 4 秒静默拉一次 ?status=1（仅骑行中，极少量行）更新移动车辆；
//   检测到骑行车辆退出（关锁定格为终点）立即全量刷新，另每 60 秒全量兜底一次
//   （覆盖开锁新增等非骑行变化），组件卸载清理定时器与地图。
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import { adminApi } from '../../api/admin'
import { BIKE_STATUS_META } from '../../utils/format'
import { loadAMap, SHANGHAI_CENTER } from '../../utils/amap'

const RIDING_POLL_MS = 4000 // 骑行轮询节奏（用户端默认 5 秒/点上报，4 秒拉尾点跟得上）
const FULL_REFRESH_MS = 60000 // 全量兜底刷新节奏

// 四态展示色（对齐 global.css 的 Cowboy 低饱和语义色：森林绿 / 沉稳蓝 / 告警红 / 中性灰）
const STATUS_COLORS = { 0: '#3e7c4f', 1: '#2f6fdb', 2: '#d24536', 3: '#8c929c' }
const STATUS_RGB = {
  0: '62, 124, 79',
  1: '47, 111, 219',
  2: '210, 69, 54',
  3: '140, 146, 156',
}
const CLUSTER_GRID_SIZE = 96 // 加大聚合网格，避免低缩放下圆盘铺满遮挡底图与地名

function formatClusterCount(count) {
  if (count < 1000) return String(count)
  if (count < 10000) return `${(count / 1000).toFixed(1).replace(/\.0$/, '')}k`
  return `${Math.round(count / 1000)}k`
}

function buildClusterTitle(total, counts) {
  const parts = Object.entries(counts)
    .sort(([a], [b]) => Number(a) - Number(b))
    .map(([s, c]) => `${BIKE_STATUS_META[Number(s)]?.label ?? '未知'} ${c.toLocaleString()}`)
  const detail = parts.length > 0 ? `（${parts.join(' · ')}）` : ''
  return `该区域 ${total.toLocaleString()} 辆${detail}`
}

// ============================================================
// 数据与状态筛选：报废默认不选，其余三态默认可见
// ============================================================
const bikes = ref([]) // 全量点位（后端原始行 [{ bike_id, status, x, y }]）
const checkedStatuses = ref([0, 1, 2])
const statusOptions = [0, 1, 2, 3].map((s) => ({
  value: s,
  label: BIKE_STATUS_META[s].label,
  color: STATUS_COLORS[s],
}))

const statusCounts = computed(() => {
  const counts = { 0: 0, 1: 0, 2: 0, 3: 0 }
  for (const b of bikes.value) counts[b.status] += 1
  return counts
})
const visibleCount = computed(
  () => bikes.value.filter((b) => checkedStatuses.value.includes(b.status)).length,
)

// ============================================================
// 地图与点聚合
// ============================================================
const mapEl = ref(null)
const mapError = ref(false)
const loading = ref(false)
let AMap = null
let map = null
let cluster = null // AMap.MarkerCluster 实例
let pollTimer = null
let fullTimer = null
let refreshing = false // 轮询/全量刷新互斥标记（防慢请求堆叠）

// 渲染集合 → 聚合数据（坐标缺失的车无法落图，跳过）
function toClusterData(list) {
  return list
    .filter((b) => b.x != null && b.y != null)
    .map((b) => ({ lnglat: [b.x, b.y], bike_id: b.bike_id, status: b.status }))
}

// 把筛选后的当前集合重新灌进聚合图层（setData 整体重聚类，仅在数据变化时调用）
function applyData() {
  if (!cluster) return
  const visible = bikes.value.filter((b) => checkedStatuses.value.includes(b.status))
  cluster.setData(toClusterData(visible))
}

// 非聚合单点：四态色圆点（14px 含白边，offset 居中），悬停原生 title 标识车辆
function renderBikeMarker(context) {
  const point = Array.isArray(context.data) ? context.data[0] : context.data
  const color = STATUS_COLORS[point.status] ?? '#8c929c'
  const label = BIKE_STATUS_META[point.status]?.label ?? '未知'
  context.marker.setContent(
    `<div title="#${point.bike_id} ${label}" style="width:10px;height:10px;border-radius:50%;`
    + `background:${color};border:2px solid #fff;box-shadow:0 1px 4px rgba(29,29,29,.28);"></div>`,
  )
  context.marker.setOffset(new AMap.Pixel(-7, -7))
}

// 聚合圆：簇内占比最高的状态定主色，按对数拉开尺寸（26px ~ 48px）并随密度调节透明度
// 与柔和外光环，既保留分布层级又让底图路网与地名透出；悬停可看精确总数与状态构成
function renderClusterMarker(context) {
  const counts = {}
  for (const p of context.clusterData ?? []) counts[p.status] = (counts[p.status] ?? 0) + 1
  let dominant = null
  let max = -1
  for (const [s, c] of Object.entries(counts)) {
    if (c > max) {
      max = c
      dominant = Number(s)
    }
  }
  const count = context.count
  const rgb = dominant == null ? STATUS_RGB[1] : STATUS_RGB[dominant]
  const size = Math.round(Math.min(24 + Math.log10(Math.max(count, 1)) * 6, 48))
  const alpha = count >= 2000 ? 0.92 : count >= 500 ? 0.86 : count >= 50 ? 0.8 : 0.72
  const ring = count >= 1000 ? 5 : count >= 100 ? 4 : 3
  const fontSize = count >= 100 ? 12 : 11
  const text = formatClusterCount(count)
  const title = buildClusterTitle(count, counts)
  context.marker.setContent(
    `<div title="${title}" style="box-sizing:border-box;width:${size}px;height:${size}px;border-radius:50%;`
    + `background:rgba(${rgb},${alpha});border:1.5px solid rgba(255,255,255,.92);`
    + `box-shadow:0 0 0 ${ring}px rgba(${rgb},.14),0 2px 6px rgba(29,29,29,.16);`
    + `display:flex;align-items:center;justify-content:center;color:#fff;`
    + `font-size:${fontSize}px;font-weight:600;line-height:1;`
    + `font-variant-numeric:tabular-nums;letter-spacing:-0.02em;">${text}</div>`,
  )
  context.marker.setOffset(new AMap.Pixel(-size / 2, -size / 2))
}

async function initMap() {
  try {
    AMap = await loadAMap(['AMap.MarkerCluster', 'AMap.Scale'])
    map = new AMap.Map(mapEl.value, {
      center: SHANGHAI_CENTER,
      zoom: 11,
      zooms: [9, 19],
      mapStyle: 'amap://styles/whitesmoke',
    })
    map.addControl(new AMap.Scale())
  } catch {
    // Key 缺失 / 地图脚本失败：给出占位提示
    mapError.value = true
    return
  }
  cluster = new AMap.MarkerCluster(map, [], {
    gridSize: CLUSTER_GRID_SIZE,
    renderMarker: renderBikeMarker,
    renderClusterMarker: renderClusterMarker,
  })
  // 初载失败不中断挂载链（拦截器已弹错）：定时器照常建，60 秒兜底自愈
  await refreshFull(false).catch(() => {})
}

// ============================================================
// 数据刷新：全量（初次 / 兜底）与骑行轮询
// ============================================================
async function fetchFull(silent) {
  if (silent) {
    // 兜底刷新不转 loading（避免定时刷新闪圈），失败由调用方静默消化
    const { data } = await adminApi.monitorBikesSilent()
    return data ?? []
  }
  loading.value = true
  try {
    const { data } = await adminApi.monitorBikes()
    return data ?? []
  } finally {
    loading.value = false
  }
}

// 全量刷新：refreshing 互斥——与骑行轮询的慢请求不堆叠、不并发重聚类；
// 已在刷新中则跳过（定时器下个周期再试）。失败上抛由调用方消化
async function refreshFull(silent) {
  if (refreshing) return
  refreshing = true
  try {
    bikes.value = await fetchFull(silent)
    applyData()
  } finally {
    refreshing = false
  }
}

// 骑行轮询：只拉 ?status=1，与缓存比对后有变化才重建聚合（空闲期零开销）；
// 有车退出骑行（关锁定格）时 status=1 响应拿不到定格位置——释放互斥后走
// 全量刷新兜底（refreshFull 自带互斥，与轮询不并发堆叠）
async function pollRiding() {
  if (refreshing || !cluster) return
  refreshing = true
  let exited = false
  try {
    const { data } = await adminApi.monitorBikesSilent({ status: 1 })
    const riding = data ?? []
    const prevById = new Map(
      bikes.value.filter((b) => b.status === 1).map((b) => [b.bike_id, b]),
    )
    for (const id of prevById.keys()) {
      if (!riding.some((b) => b.bike_id === id)) {
        exited = true
        break
      }
    }
    if (!exited) {
      const unchanged =
        prevById.size === riding.length &&
        riding.every((b) => {
          const prev = prevById.get(b.bike_id)
          return prev && prev.x === b.x && prev.y === b.y
        })
      if (!unchanged) {
        // 新车开锁 / 骑行位置移动：原地合并骑行行，其余状态行不动
        const byId = new Map(bikes.value.map((b) => [b.bike_id, b]))
        for (const b of riding) byId.set(b.bike_id, b)
        bikes.value = Array.from(byId.values())
        applyData()
      }
    }
  } catch {
    /* 轮询失败静默：下个周期重试 */
  } finally {
    refreshing = false
  }
  if (exited) await refreshFull(true).catch(() => {})
}

// 筛选变化只重灌聚合数据，不重新拉取
watch(checkedStatuses, () => applyData())

onMounted(async () => {
  await initMap()
  if (mapError.value) return
  pollTimer = setInterval(pollRiding, RIDING_POLL_MS)
  fullTimer = setInterval(() => {
    refreshFull(true).catch(() => {})
  }, FULL_REFRESH_MS)
})

onBeforeUnmount(() => {
  clearInterval(pollTimer)
  clearInterval(fullTimer)
  // 聚合图层随地图销毁一并释放（对齐 RideView 的 destroy 先例）
  cluster = null
  if (map) {
    map.destroy()
    map = null
  }
})
</script>

<template>
  <div class="monitor-panel">
    <!-- 顶部状态筛选（报废默认不选）：色点即图例，计数来自全量缓存 -->
    <div class="toolbar">
      <el-checkbox-group v-model="checkedStatuses" class="status-filter">
        <el-checkbox v-for="opt in statusOptions" :key="opt.value" :value="opt.value">
          <span class="dot" :style="{ background: opt.color }"></span>
          {{ opt.label }}（{{ statusCounts[opt.value] ?? 0 }}）
        </el-checkbox>
      </el-checkbox-group>
      <span class="hint">
        视图内 {{ visibleCount }} / 全部 {{ bikes.length }} 辆 · 骑行中车辆每
        {{ RIDING_POLL_MS / 1000 }} 秒自动刷新位置，关锁后定格为终点
      </span>
    </div>
    <div v-show="!mapError" v-loading="loading" class="map">
      <div ref="mapEl" class="map-inner" />
    </div>
    <el-empty v-if="mapError" description="地图加载失败，请检查高德 Key 配置" />
  </div>
</template>

<style scoped>
.monitor-panel {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.status-filter {
  column-gap: 8px;
  display: flex;
  flex-wrap: wrap;
  row-gap: 8px;
}
.status-filter :deep(.el-checkbox) {
  background: #fff;
  border: 1px solid var(--el-border-color-light);
  border-radius: 9999px;
  font-variant-numeric: tabular-nums;
  height: 30px;
  margin-right: 0;
  padding: 0 12px 0 10px;
  transition:
    border-color var(--motion-fast) ease,
    background-color var(--motion-fast) ease;
}
.status-filter :deep(.el-checkbox.is-checked) {
  border-color: rgba(29, 29, 29, 0.28);
}
.status-filter :deep(.el-checkbox__label) {
  font-size: 13px;
  padding-left: 6px;
}
/* 四态色点（图例），与地图单点渲染同色 */
.dot {
  border-radius: 50%;
  display: inline-block;
  height: 8px;
  margin-right: 5px;
  vertical-align: middle;
  width: 8px;
}
.hint {
  color: var(--el-text-color-secondary);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}
.map {
  background: #fff;
  border: 1px solid var(--el-border-color-light);
  border-radius: 12px;
  box-shadow: 0 1px 3px rgba(29, 29, 29, 0.04);
  height: calc(100vh - 240px);
  min-height: 460px;
  overflow: hidden;
  position: relative;
  width: 100%;
}
/* 高德地图需要真实占位高度的内部容器 */
.map-inner {
  height: 100%;
  width: 100%;
}
</style>
