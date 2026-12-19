<script setup>
// 运营统计面板（工单 11）：总览卡片 + 每日订单统计（ECharts 双 y 轴）+ 骑行热力图（高德）。
// 金额由后端 Decimal 序列化为字符串，直接展示；「今日」等日期口径均在后端 naive UTC 计算。
import * as echarts from 'echarts'
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'

import { statsApi } from '../../api/stats'
import { useCountUp } from '../../utils/countup'
import { loadAMap, SHANGHAI_CENTER } from '../../utils/amap'

// ============================================================
// 总览卡片
// ============================================================
const overview = ref(null)
const overviewLoading = ref(false)

// 整数口径的统计走 count-up（ADR 0011 特效清单③）；金额是 Decimal 字符串，
// 直接展示不做数值动画
const userCount = useCountUp(computed(() => overview.value?.user_count ?? null))
const bikeTotal = useCountUp(computed(() => overview.value?.bike_total ?? null))
const todayOrders = useCountUp(computed(() => overview.value?.today_order_count ?? null))
const totalOrders = useCountUp(computed(() => overview.value?.total_order_count ?? null))
const pendingFaults = useCountUp(computed(() => overview.value?.pending_fault_count ?? null))

async function fetchOverview() {
  overviewLoading.value = true
  try {
    const { data } = await statsApi.overview()
    overview.value = data
  } finally {
    overviewLoading.value = false
  }
}

// 车辆卡片副文本：四态分布（缺态后端已补 0）
const bikeStatusText = computed(() => {
  const s = overview.value?.bike_status
  if (!s) return ''
  return `正常 ${s.normal} · 骑行中 ${s.riding} · 故障 ${s.fault} · 报废 ${s.scrapped}`
})

// ============================================================
// 每日订单统计：柱 = 订单量、线 = 收入（双 y 轴），daterange 可清空 = 全量
// ============================================================
const dailyRange = ref(null)
const dailyChartEl = ref(null)
let dailyChart = null

async function fetchDaily() {
  const [start, end] = dailyRange.value ?? [null, null]
  const { data } = await statsApi.daily({ start_date: start, end_date: end })
  const items = data.items ?? []
  dailyChart?.setOption(
    {
      tooltip: { trigger: 'axis' },
      // 图例独立占顶部一行（top 8），绘图区从 72 起：与双 y 轴的轴名称
      // （也渲染在网格上方）彻底分层，不再互相压盖
      legend: { data: ['订单量', '收入（元）'], top: 8 },
      grid: { left: 64, right: 64, top: 72, bottom: 40 },
      // 加载动效（ADR 0011 特效清单⑤）：整体 0.7s 缓出，柱/线按序交错进场
      animationDuration: 700,
      animationEasing: 'cubicOut',
      xAxis: { type: 'category', data: items.map((i) => i.day) },
      // 左轴订单量（整数刻度），右轴收入（元）
      yAxis: [
        { type: 'value', name: '订单量（单）', minInterval: 1 },
        { type: 'value', name: '收入（元）' },
      ],
      series: [
        {
          name: '订单量',
          type: 'bar',
          barMaxWidth: 32,
          animationDelay: (idx) => idx * 24,
          data: items.map((i) => i.order_count),
        },
        {
          name: '收入（元）',
          type: 'line',
          yAxisIndex: 1,
          smooth: true,
          animationDelay: (idx) => idx * 24 + 120,
          // 收入是 Decimal 字符串，转数值交给 ECharts
          data: items.map((i) => Number(i.income)),
        },
      ],
    },
    { notMerge: true }, // 清空旧数据，筛选收窄后不留残影
  )
}

function initDailyChart() {
  dailyChart = echarts.init(dailyChartEl.value)
}

function handleResize() {
  dailyChart?.resize()
}

watch(dailyRange, () => {
  fetchDaily()
})

// ============================================================
// 骑行热力图：高德 HeatMap 插件，起点/终点可切换 + daterange 筛选。
// 历史订单无轨迹（ADR 0003），热力基于起终点坐标；地图中心取共享的
// SHANGHAI_CENTER（历史数据在上海，utils/amap.js）。
//
// 缩放聚合（避免缩小视角时像素叠加过饱和回绕出「蓝洞」）：
// 后端固定返回 ~100m 原始网格；前端在 zoom 较小时按层级先合并为粗网格，
// 并按当前半径估算局部叠加峰值作为 HeatMap 的 max，保证渲染值始终 ≤ 1.0。
// ============================================================
const HEAT_ZOOM_TIERS = [
  { maxZoom: 9, step: 0.03, label: '约 3 公里', radius: 18 },
  { maxZoom: 10, step: 0.015, label: '约 1.5 公里', radius: 18 },
  { maxZoom: 11, step: 0.01, label: '约 1 公里', radius: 20 },
  { maxZoom: 12, step: 0.005, label: '约 500 米', radius: 20 },
  { maxZoom: 13, step: 0.002, label: '约 200 米', radius: 22 },
  { maxZoom: Infinity, step: 0.001, label: '约 100 米', radius: 25 },
]

// 上海纬度（31.23°N）下经纬度与米的换算常量，用于邻域叠加估算
const SHANGHAI_LAT_RAD = (31.23 * Math.PI) / 180
const METERS_PER_LAT_DEG = 111000
const METERS_PER_LNG_DEG = METERS_PER_LAT_DEG * Math.cos(SHANGHAI_LAT_RAD)

function getHeatTier(zoom) {
  const z = Math.round(zoom)
  return (
    HEAT_ZOOM_TIERS.find((t) => z <= t.maxZoom) ??
    HEAT_ZOOM_TIERS[HEAT_ZOOM_TIERS.length - 1]
  )
}

// 将 ~100m 原始网格按 step 度合并为粗网格：位置取加权质心、权重求和
function aggregateHeatPoints(items, step) {
  if (step <= 0.001) {
    return items.map((i) => ({ lng: i.x, lat: i.y, count: i.weight }))
  }
  const buckets = new Map()
  for (const item of items) {
    const kx = Math.floor(item.x / step)
    const ky = Math.floor(item.y / step)
    const key = `${kx}:${ky}`
    let bucket = buckets.get(key)
    if (!bucket) {
      bucket = { sx: 0, sy: 0, w: 0 }
      buckets.set(key, bucket)
    }
    bucket.sx += item.x * item.weight
    bucket.sy += item.y * item.weight
    bucket.w += item.weight
  }
  const result = []
  for (const b of buckets.values()) {
    result.push({ lng: b.sx / b.w, lat: b.sy / b.w, count: b.w })
  }
  return result
}

// 估算当前 zoom 和 radius（px）下，热力半径内相邻点叠加后的峰值权重，
// 作为 setDataSet 的 max（防止超过 1.0 触发高德 2.0 热力图高值回绕成蓝）
function estimateStackedPeak(points, zoom, radiusPx, step) {
  if (points.length === 0) return 1
  const metersPerPx = (156543.03 * Math.cos(SHANGHAI_LAT_RAD)) / Math.pow(2, zoom)
  const radiusM = radiusPx * metersPerPx
  const cellIndex = new Map()
  for (const p of points) {
    const key = `${Math.floor(p.lng / step)}:${Math.floor(p.lat / step)}`
    let list = cellIndex.get(key)
    if (!list) {
      list = []
      cellIndex.set(key, list)
    }
    list.push(p)
  }
  const cellM = step * METERS_PER_LNG_DEG
  const searchRange = Math.max(1, Math.ceil(radiusM / cellM))
  // 粗网格全量检查；细网格（上万点）取权重前 200 个热点做局部叠加估算
  const candidates =
    points.length <= 2000
      ? points
      : [...points].sort((a, b) => b.count - a.count).slice(0, 200)

  let peak = 0
  for (const c of candidates) {
    const ckx = Math.floor(c.lng / step)
    const cky = Math.floor(c.lat / step)
    let sum = 0
    for (let dx = -searchRange; dx <= searchRange; dx++) {
      for (let dy = -searchRange; dy <= searchRange; dy++) {
        const neighbors = cellIndex.get(`${ckx + dx}:${cky + dy}`)
        if (!neighbors) continue
        for (const p of neighbors) {
          const distM = Math.hypot(
            (p.lng - c.lng) * METERS_PER_LNG_DEG,
            (p.lat - c.lat) * METERS_PER_LAT_DEG,
          )
          if (distM < radiusM) {
            sum += p.count * (1 - distM / radiusM)
          }
        }
      }
    }
    if (sum > peak) peak = sum
  }
  // 留 5% 安全余量，防止核形状/浮点差异刚好越过 1.0
  return Math.max(Math.ceil(peak * 1.05), 1)
}

// 色带停靠点单一数据源：高德 HeatMap gradient、CSS 渐变条与图例数字刻度共用。
// 采用近似开方（t²）的非线性停靠点压缩长尾分布，避免保持线性count叠加时 99% 区域全落入淡蓝；
// 数据权重本身仍保持真实订单数累加，无 Σ√a 失真。
const HEAT_GRADIENT_STOPS = [
  { stop: 0.03, color: 'rgba(0, 0, 255, 0.15)' },
  { stop: 0.1, color: 'blue', tick: true },
  { stop: 0.25, color: 'green', tick: true },
  { stop: 0.49, color: 'yellow', tick: true },
  { stop: 0.72, color: 'red', tick: true },
  { stop: 1.0, color: 'red' },
]

const heatGradientMap = Object.fromEntries(
  HEAT_GRADIENT_STOPS.map(({ stop, color }) => [stop, color]),
)
const heatGradientCss = `linear-gradient(to right, ${HEAT_GRADIENT_STOPS.map(
  ({ stop, color }) => `${color} ${stop * 100}%`,
).join(', ')})`

function formatHeatTick(val) {
  if (val >= 10000) return `${(val / 10000).toFixed(1)}万`
  if (val >= 1000) return `${(val / 1000).toFixed(1)}k`
  return String(Math.round(val))
}

const heatKind = ref('start')
const heatRange = ref(null)
const heatLoading = ref(false)
const mapEl = ref(null)
const mapError = ref(false)
const heatPeak = ref(0) // 当前聚合粒度下单格最大订单数（图例峰值标注）
const heatSafeMax = ref(0) // 当前半径内叠加标定上限（图例色阶刻度反算基数）
const heatGridLabel = ref('约 1 公里') // 当前聚合粒度文案
let rawHeatItems = [] // 后端返回的原始 ~100m 网格，缩放时前端复用免重查
let lastTierKey = null // 上一次渲染时的聚合步长（仅跨档时才调用 setOptions 改半径）
let amapInstance = null // AMap.Map 实例
let heatLayer = null // AMap.HeatMap 热力图层

// 图例动态刻度：随缩放与筛选实时反映各色停靠点大约对应的半径内叠加单量
const heatTicks = computed(() => {
  if (heatPeak.value <= 0 || heatSafeMax.value <= 0) return []
  return [
    { stop: 0, text: '0' },
    ...HEAT_GRADIENT_STOPS.filter((s) => s.tick).map(({ stop }) => ({
      stop,
      text: formatHeatTick(stop * heatSafeMax.value),
    })),
  ]
})

function renderHeatmap() {
  if (!amapInstance || !heatLayer) return
  const zoom = amapInstance.getZoom()
  const tier = getHeatTier(zoom)
  heatGridLabel.value = tier.label

  const aggregated = aggregateHeatPoints(rawHeatItems, tier.step)
  let cellPeak = 0
  for (const p of aggregated) {
    if (p.count > cellPeak) cellPeak = p.count
  }
  heatPeak.value = cellPeak

  const safeMax = estimateStackedPeak(aggregated, zoom, tier.radius, tier.step)
  heatSafeMax.value = cellPeak > 0 ? safeMax : 0
  if (lastTierKey !== tier.step) {
    heatLayer.setOptions({ radius: tier.radius })
    lastTierKey = tier.step
  }
  heatLayer.setDataSet({
    data: aggregated,
    max: safeMax,
  })
}

async function fetchHeatmap() {
  heatLoading.value = true
  try {
    const [start, end] = heatRange.value ?? [null, null]
    const { data } = await statsApi.heatmap({
      kind: heatKind.value,
      start_date: start,
      end_date: end,
    })
    rawHeatItems = data.items ?? []
    renderHeatmap()
  } finally {
    heatLoading.value = false
  }
}

async function initMap() {
  try {
    const AMap = await loadAMap(['AMap.HeatMap'])
    amapInstance = new AMap.Map(mapEl.value, {
      center: SHANGHAI_CENTER,
      zoom: 11, // 覆盖全市的观察粒度
      zooms: [9, 18],
      mapStyle: 'amap://styles/whitesmoke',
    })
    // 低值端半透明蓝避免 1~2 单噪点铺满底图；高值端显式封顶 1.0: 'red'
    heatLayer = new AMap.HeatMap(amapInstance, {
      radius: getHeatTier(11).radius,
      opacity: [0, 0.85],
      gradient: heatGradientMap,
    })
    lastTierKey = getHeatTier(11).step
    amapInstance.on('zoomend', renderHeatmap)
  } catch {
    // Key 缺失 / 地图脚本失败：给出占位提示，不阻塞其余统计
    mapError.value = true
    return
  }
  // 首帧数据在地图就绪后拉取（失败只弹全局错误提示，不误报地图问题）
  await fetchHeatmap()
}

watch([heatKind, heatRange], () => {
  // 地图未就绪时（首次加载中）切换筛选：fetchHeatmap 由 initMap 完成后统一拉取
  if (heatLayer) {
    fetchHeatmap()
  }
})

// 供 AdminView 在「切回运营统计」或「故障处理改变数据」时主动刷新：
// 卡片与每日图表立即重拉；热力图仅在图层就绪后重拉，避免与地图异步初始化竞态
function refresh() {
  fetchOverview()
  fetchDaily()
  if (heatLayer) fetchHeatmap()
}
defineExpose({ refresh })

onMounted(async () => {
  await nextTick() // 等容器完成布局，图表/地图才有可用尺寸
  initDailyChart()
  window.addEventListener('resize', handleResize)

  fetchOverview()
  fetchDaily()
  initMap()
})

onUnmounted(() => {
  window.removeEventListener('resize', handleResize)
  dailyChart?.dispose()
  amapInstance?.destroy()
})
</script>

<template>
  <div v-loading="overviewLoading">
    <!-- 总览卡片行：第一行用户/车辆/今日订单（深灰重点卡）/累计订单，第二行资金与报修。
         整数卡走 count-up；按用户反馈不做 rise-in 交错入场：切换 tab 时卡片直接显示，
         与下方每日订单统计/热力图一致，避免「上面逐张上浮、下面直接出现」的割裂感
         （ADR 0011 后续修订）。数字 count-up 与 ECharts 加载动画保留 -->
    <el-row :gutter="12" class="stat-row">
      <el-col :span="6">
        <el-card shadow="never" class="stat-card">
          <div class="stat-label">用户总数</div>
          <div class="stat-value">{{ userCount ?? '-' }}</div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card shadow="never" class="stat-card">
          <div class="stat-label">车辆总数</div>
          <div class="stat-value">{{ bikeTotal ?? '-' }}</div>
          <div class="stat-sub">{{ bikeStatusText }}</div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card shadow="never" class="stat-card stat-card--dark">
          <div class="stat-label">今日订单</div>
          <div class="stat-value">{{ todayOrders ?? '-' }}</div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card shadow="never" class="stat-card">
          <div class="stat-label">累计订单</div>
          <div class="stat-value">{{ totalOrders ?? '-' }}</div>
        </el-card>
      </el-col>
    </el-row>
    <el-row :gutter="12" class="stat-row">
      <el-col :span="8">
        <el-card shadow="never" class="stat-card">
          <div class="stat-label">累计充值（元）</div>
          <div class="stat-value">{{ overview?.total_recharge ?? '-' }}</div>
        </el-card>
      </el-col>
      <el-col :span="8">
        <el-card shadow="never" class="stat-card">
          <div class="stat-label">累计消费（元）</div>
          <div class="stat-value">{{ overview?.total_consumption ?? '-' }}</div>
        </el-card>
      </el-col>
      <el-col :span="8">
        <el-card shadow="never" class="stat-card">
          <div class="stat-label">待处理报修</div>
          <div class="stat-value">{{ pendingFaults ?? '-' }}</div>
        </el-card>
      </el-col>
    </el-row>

    <!-- 每日订单统计：双 y 轴（柱 = 订单量、线 = 收入），日期范围可清空 = 全量。
         两块卡片的头部结构保持一致（标题 + .filters 右对齐），日期选择框左右边缘对齐 -->
    <el-card shadow="never" class="section">
      <template #header>
        <div class="section-header">
          <span>每日订单统计</span>
          <div class="filters">
            <el-date-picker
              v-model="dailyRange"
              type="daterange"
              value-format="YYYY-MM-DD"
              range-separator="至"
              start-placeholder="开始日期"
              end-placeholder="结束日期"
              clearable
            />
          </div>
        </div>
      </template>
      <div ref="dailyChartEl" class="chart" />
    </el-card>

    <!-- 骑行热力图：起点/终点切换 + 日期筛选，基于订单起终点坐标 -->
    <el-card shadow="never" class="section">
      <template #header>
        <div class="section-header">
          <span>骑行热力图</span>
          <div class="filters">
            <el-radio-group v-model="heatKind">
              <el-radio-button value="start">起点</el-radio-button>
              <el-radio-button value="end">终点</el-radio-button>
            </el-radio-group>
            <el-date-picker
              v-model="heatRange"
              type="daterange"
              value-format="YYYY-MM-DD"
              range-separator="至"
              start-placeholder="开始日期"
              end-placeholder="结束日期"
              clearable
            />
          </div>
        </div>
      </template>
      <div v-show="!mapError" v-loading="heatLoading" class="map">
        <div ref="mapEl" class="map-inner" />
        <!-- 图例：渐变带与动态刻度均由 HEAT_GRADIENT_STOPS 生成，实时反映当前缩放色阶 -->
        <div class="heat-legend">
          <div class="legend-header">
            <span class="legend-title">
              订单{{ heatKind === 'start' ? '起点' : '终点' }}密度 · {{ heatGridLabel }}网格
            </span>
            <span class="legend-note">
              {{
                heatPeak > 0
                  ? `半径内叠加单量 · 单格峰值 ${heatPeak} 单（缩放重算，开方色阶）`
                  : '当前范围暂无订单'
              }}
            </span>
          </div>
          <div v-if="heatTicks.length" class="legend-scale">
            <div class="legend-bar-wrap">
              <div class="legend-bar" :style="{ background: heatGradientCss }"></div>
              <div class="legend-ticks">
                <span
                  v-for="t in heatTicks"
                  :key="t.stop"
                  class="legend-tick"
                  :class="{
                    'legend-tick--start': t.stop === 0,
                    'legend-tick--end': t.stop >= 0.95,
                  }"
                  :style="{ left: `${t.stop * 100}%` }"
                >
                  {{ t.text }}
                </span>
              </div>
            </div>
            <span class="legend-unit">单</span>
          </div>
        </div>
      </div>
      <el-empty v-if="mapError" description="地图加载失败，请检查高德 Key 配置" />
    </el-card>
  </div>
</template>

<style scoped>
/* 等高对齐：列内变 flex、卡片 flex:1 沿列拉伸——行内最高者（车辆卡的副文本）
   定高，其余卡片随行等高；不用 height:100%（对 auto 高度列是循环百分比，
   内容换行时会溢出卡片压到下一行）。两行之间留 12px 间距（与 .section 对齐） */
.stat-row + .stat-row {
  margin-top: 12px;
}

.stat-row .el-col {
  display: flex;
}

.stat-card {
  flex: 1;
}

.stat-card .stat-label {
  color: #909399;
  font-size: 13px;
}

/* 大数字卡（DESIGN.md）：32px 中字重 + 等宽数字 + 微收紧字距 */
.stat-card .stat-value {
  font-size: 32px;
  font-weight: 500;
  letter-spacing: -0.02em;
  margin-top: 6px;
  font-variant-numeric: tabular-nums;
}

.stat-card .stat-sub {
  color: #909399;
  font-size: 12px;
  margin-top: 4px;
}

/* 深灰重点卡（Cowboy 深灰数据卡点缀）：今日订单 */
.stat-card--dark {
  --el-card-bg-color: #353535;
  border-color: transparent;
}
.stat-card--dark .stat-label {
  color: rgba(255, 255, 255, 0.6);
}
.stat-card--dark .stat-value {
  color: #fff;
}

.section {
  margin-top: 12px;
}

.section-header {
  align-items: center;
  display: flex;
  justify-content: space-between;
}

/* 两块统计卡片的筛选区同一结构同一间距：右侧日期选择框左右边缘互相对齐 */
.section-header .filters {
  align-items: center;
  display: flex;
  gap: 12px;
}

.chart {
  height: 340px;
  width: 100%;
}

.map {
  height: 440px;
  position: relative;
  width: 100%;
}

/* 高德地图需要真实占位高度的内部容器；底部渐变条让出空间 */
.map-inner {
  height: calc(100% - 28px);
  width: 100%;
}

/* 热力图例：叠在地图左下角，带随缩放实时更新的数字刻度，半透明底避免压住路网 */
.heat-legend {
  position: absolute;
  bottom: 8px;
  left: 8px;
  z-index: 1; /* AMap 控件层之下、地图之上 */
  display: flex;
  flex-direction: column;
  gap: 5px;
  max-width: calc(100% - 16px);
  padding: 7px 11px;
  border-radius: 6px;
  background: rgba(255, 255, 255, 0.92);
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.08);
  font-size: 12px;
  color: #606266;
}

.legend-header {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 6px;
}

.legend-title {
  font-weight: 600;
  color: #303133;
}

.legend-note {
  font-size: 11px;
  color: #909399;
}

.legend-scale {
  display: flex;
  align-items: flex-start;
  gap: 6px;
}

.legend-bar-wrap {
  width: 280px;
}

/* 渐变带背景由 heatGradientCss 注入，与高德图层停靠点同源 */
.legend-bar {
  width: 100%;
  height: 10px;
  border-radius: 5px;
  border: 1px solid rgba(0, 0, 0, 0.06);
}

.legend-ticks {
  position: relative;
  height: 14px;
  margin-top: 2px;
  font-variant-numeric: tabular-nums;
}

.legend-tick {
  position: absolute;
  transform: translateX(-50%);
  font-size: 10px;
  line-height: 14px;
  color: #606266;
  white-space: nowrap;
}

.legend-tick--start {
  transform: translateX(0);
}

.legend-tick--end {
  transform: translateX(-100%);
}

.legend-unit {
  font-size: 10px;
  line-height: 10px;
  color: #909399;
}
</style>
