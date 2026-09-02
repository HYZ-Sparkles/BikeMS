<script setup>
// 轨迹回放弹窗（工单 09）：props.order 为订单详情（GET /orders/{id} 响应体）。
// 有轨迹（运行期订单）画完整 Polyline + 起终点标记，可沿轨迹插值播放小球；
// 无轨迹（导入历史订单，ADR 0003）画起终点标记 + 灰色虚线连线区分「估算路线」。
// 地图经 utils/amap.js 共享装载器加载；弹窗关闭（@closed）即销毁地图实例，
// 重开或换单时重建，避免旧轨迹残留与隐藏容器尺寸为 0 的渲染问题。
import { nextTick, ref, watch } from 'vue'

import { formatDistance, formatTime } from '../../utils/format'
import { ORDER_STATUS_META, orderDurationText } from '../../utils/order'
import { loadAMap } from '../../utils/amap'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  // 订单详情（含 track / 起终点坐标 / 起止时间 / 距离 / 费用）
  order: { type: Object, default: null },
})
const emit = defineEmits(['update:modelValue'])

const mapEl = ref(null)
const mapError = ref(false)
const playing = ref(false)
let AMapNs = null
let map = null
let playMarker = null
let playTimer = null

// 起终点标记小球（AMap.Marker 的 content 是脱离 Vue 作用域的原生 DOM，用内联样式）
function dotContent(text, background) {
  return (
    `<div style="width:22px;height:22px;border-radius:50%;color:#fff;font-size:12px;` +
    `line-height:22px;text-align:center;background:${background};border:2px solid #fff;` +
    `box-shadow:0 1px 4px rgba(0,0,0,.3)">${text}</div>`
  )
}

const PLAY_MARKER_HTML =
  '<div style="width:14px;height:14px;border-radius:50%;background:#409EFF;' +
  'border:3px solid #fff;box-shadow:0 1px 6px rgba(64,158,255,.8)"></div>'

// 轨迹路径（[[x, y], ...]）：无轨迹回退起终点连线，连终点都没有（进行中且未上报）
// 则只有起点一个点
function buildPath() {
  const o = props.order
  if (!o) return []
  const track = Array.isArray(o.track) ? o.track : []
  if (track.length > 0) return track.map((p) => [p[0], p[1]])
  const start = [o.start_location_x, o.start_location_y]
  const hasEnd = o.end_location_x != null && o.end_location_y != null
  return hasEnd ? [start, [o.end_location_x, o.end_location_y]] : [start]
}

function stopPlayback(resetMarker = false) {
  if (playTimer) {
    clearInterval(playTimer)
    playTimer = null
  }
  playing.value = false
  if (resetMarker && playMarker && map) {
    map.remove(playMarker)
    playMarker = null
  }
}

// 沿轨迹插值播放：固定总时长，按段线性移动小球（演示性动画，轨迹线始终完整展示）
const PLAY_DURATION_MS = 8000
const PLAY_TICK_MS = 50
function play() {
  const path = buildPath()
  if (!map || path.length < 2) return
  stopPlayback(true)
  if (!playMarker) {
    playMarker = new AMapNs.Marker({ anchor: 'center', content: PLAY_MARKER_HTML })
    map.add(playMarker)
  }
  playMarker.setPosition(path[0])
  playing.value = true
  const segments = path.length - 1
  let elapsed = 0
  playTimer = setInterval(() => {
    elapsed += PLAY_TICK_MS
    const t = Math.min(elapsed / PLAY_DURATION_MS, 1)
    const pos = t * segments
    const i = Math.min(Math.floor(pos), segments - 1)
    const f = pos - i
    const [x1, y1] = path[i]
    const [x2, y2] = path[i + 1]
    playMarker.setPosition([x1 + (x2 - x1) * f, y1 + (y2 - y1) * f])
    if (t >= 1) stopPlayback()
  }, PLAY_TICK_MS)
}

async function render() {
  if (!props.order) return
  stopPlayback(true)
  mapError.value = false
  try {
    AMapNs = await loadAMap()
  } catch {
    mapError.value = true // Key 缺失 / 脚本失败：占位提示，不阻塞弹窗其余内容
    return
  }
  await nextTick()
  if (!mapEl.value) return
  destroyMap()
  map = new AMapNs.Map(mapEl.value, {
    zoom: 15,
    mapStyle: 'amap://styles/whitesmoke',
  })

  const o = props.order
  const path = buildPath()
  const start = [o.start_location_x, o.start_location_y]
  const hasEnd = o.end_location_x != null && o.end_location_y != null

  if (Array.isArray(o.track) && o.track.length > 0) {
    // 运行期订单：完整轨迹折线（showDir 按骑行方向渲染箭头）
    map.add(
      new AMapNs.Polyline({
        path,
        strokeColor: '#409EFF',
        strokeWeight: 5,
        strokeOpacity: 0.9,
        showDir: true,
        lineJoin: 'round',
      }),
    )
  } else if (hasEnd) {
    // 导入历史订单无轨迹（ADR 0003）：灰色虚线连线区分「估算路线」
    map.add(
      new AMapNs.Polyline({
        path: [start, [o.end_location_x, o.end_location_y]],
        strokeColor: '#909399',
        strokeWeight: 3,
        strokeStyle: 'dashed',
      }),
    )
  }

  map.add(new AMapNs.Marker({ position: start, anchor: 'center', content: dotContent('起', '#67c23a') }))
  if (hasEnd) {
    map.add(
      new AMapNs.Marker({
        position: [o.end_location_x, o.end_location_y],
        anchor: 'center',
        content: dotContent('终', '#f56c6c'),
      }),
    )
  }

  if (path.length >= 2) {
    map.setFitView(null, false, [40, 40, 40, 40])
  } else {
    map.setCenter(start)
    map.setZoom(16)
  }
}

function destroyMap() {
  stopPlayback(true)
  map?.destroy()
  map = null
  playMarker = null
}

watch(
  () => props.modelValue,
  (open) => {
    if (open) render()
  },
)
// 弹窗开着换订单（理论上当前调用方都是先赋值再开窗，这里兜底重画）
watch(
  () => props.order,
  () => {
    if (props.modelValue) render()
  },
)

const hasTrack = (order) => Array.isArray(order?.track) && order.track.length > 0
</script>

<template>
  <el-dialog
    append-to-body
    :model-value="modelValue"
    :title="order ? `订单 #${order.order_id} 轨迹回放` : '轨迹回放'"
    width="720px"
    @update:model-value="emit('update:modelValue', $event)"
    @closed="destroyMap"
  >
    <template v-if="order">
      <el-descriptions :column="3" border size="small" class="meta">
        <el-descriptions-item label="状态">
          <el-tag :type="ORDER_STATUS_META[order.status].tag" size="small">
            {{ ORDER_STATUS_META[order.status].label }}
          </el-tag>
        </el-descriptions-item>
        <el-descriptions-item label="开始时间">{{ formatTime(order.start_time) }}</el-descriptions-item>
        <el-descriptions-item label="结束时间">{{ formatTime(order.end_time) }}</el-descriptions-item>
        <el-descriptions-item label="时长">{{ orderDurationText(order) }}</el-descriptions-item>
        <el-descriptions-item label="距离">
          {{ order.distance != null ? formatDistance(order.distance) : '—' }}
        </el-descriptions-item>
        <el-descriptions-item label="费用（元）">
          {{ order.fee ?? (order.status === 0 ? '进行中' : '—') }}
        </el-descriptions-item>
      </el-descriptions>

      <div v-if="hasTrack(order)" class="toolbar">
        <el-button size="small" type="primary" :disabled="playing" @click="play">
          {{ playing ? '播放中…' : '播放轨迹' }}
        </el-button>
        <span v-if="playing" class="toolbar-hint">按上报顺序沿轨迹移动</span>
      </div>

      <div v-show="!mapError" class="map-box">
        <div ref="mapEl" class="map-inner" />
      </div>
      <el-empty v-if="mapError" description="地图加载失败，请检查高德 Key 配置" />
    </template>
  </el-dialog>
</template>

<style scoped>
.meta {
  margin-bottom: 12px;
}
.toolbar {
  align-items: center;
  display: flex;
  gap: 10px;
  margin-bottom: 8px;
}
.toolbar-hint {
  color: #909399;
  font-size: 12px;
}
.map-box {
  height: 380px;
  width: 100%;
}
/* 高德地图需要真实占位高度的内部容器 */
.map-inner {
  height: 100%;
  width: 100%;
}
</style>
