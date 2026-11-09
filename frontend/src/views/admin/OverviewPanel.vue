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
// SHANGHAI_CENTER（历史数据在上海，utils/amap.js）
// ============================================================
const heatKind = ref('start')
const heatRange = ref(null)
const heatLoading = ref(false)
const mapEl = ref(null)
const mapError = ref(false)
const heatPeak = ref(0) // 当前筛选范围内单格最大订单数（图例峰值标注）
let amapInstance = null // AMap.Map 实例
let heatLayer = null // AMap.HeatMap 热力图层

async function fetchHeatmap() {
  heatLoading.value = true
  try {
    const [start, end] = heatRange.value ?? [null, null]
    const { data } = await statsApi.heatmap({
      kind: heatKind.value,
      start_date: start,
      end_date: end,
    })
    const items = data.items ?? []
    // 权重最大值作为热力标定上限；全空时给 1 避免 0 上限
    const max = Math.max(...items.map((i) => i.weight), 1)
    heatPeak.value = max
    heatLayer?.setDataSet({
      data: items.map((i) => ({ lng: i.x, lat: i.y, count: i.weight })),
      max,
    })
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
    // 半径 25px：约百米格点在 zoom 11 下的合理扩散；透明度 0~0.8 留出底图可读性
    heatLayer = new AMap.HeatMap(amapInstance, {
      radius: 25,
      opacity: [0, 0.8],
      gradient: {
        0.3: 'blue',
        0.5: 'green',
        0.7: 'yellow',
        0.9: 'red',
      },
    })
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
        <!-- 图例：渐变带与热力图层 gradient 配置同一组颜色停靠点 -->
        <div class="heat-legend">
          <span class="legend-title">订单{{ heatKind === 'start' ? '起点' : '终点' }}密度</span>
          <span class="legend-min">少</span>
          <span class="legend-bar"></span>
          <span class="legend-max">多</span>
          <span class="legend-note">颜色 = 约 100 米网格内订单数（当前范围峰值 {{ heatPeak }} 单/格）</span>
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

/* 热力图例：叠在地图左下角，半透明底避免压住路网 */
.heat-legend {
  position: absolute;
  bottom: 8px;
  left: 8px;
  z-index: 1; /* AMap 控件层之下、地图之上 */
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border-radius: 4px;
  background: rgba(255, 255, 255, 0.85);
  font-size: 12px;
  color: #606266;
}

.legend-title {
  font-weight: 600;
}

/* 渐变带与 heatLayer 的 gradient 停靠点一致（0.3/0.5/0.7/0.9 → 30/50/70/90%） */
.legend-bar {
  width: 90px;
  height: 10px;
  border-radius: 5px;
  background: linear-gradient(
    to right,
    blue 30%,
    green 50%,
    yellow 70%,
    red 90%
  );
}

.legend-note {
  color: #909399;
}
</style>
