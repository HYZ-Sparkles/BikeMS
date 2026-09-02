<script setup>
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'

import { adminApi } from '../../api/admin'
import { formatClock, formatTime, parseNaiveUtc } from '../../utils/format'

// 进行中订单面板（工单 07）：管理后台兜底视图。订单静止超时由 watchdog 自动
// 锁车；管理员可据此表识别停滞订单（已持续时长 / 最后位移时间）并手动强制
// 结束——走与自动锁车相同的结算路径（终点取轨迹尾点、按当前时刻计费）。
const REFRESH_INTERVAL_MS = 10000

const items = ref([])
const loading = ref(false)
const endingId = ref(null)

// 已持续时长每秒跳动（与管理端自动刷新互补：列表数据 10 秒一轮，时长实时算）
const now = ref(Date.now())
let refreshTimer = null
let tickTimer = null

function elapsedText(row) {
  const started = parseNaiveUtc(row.start_time)
  return formatClock((now.value - started.getTime()) / 1000)
}

async function load() {
  loading.value = true
  try {
    const { data } = await adminApi.ongoingOrders()
    items.value = data.items
  } finally {
    loading.value = false
  }
}

async function onForceEnd(row) {
  try {
    await ElMessageBox.confirm(
      `确认强制结束用户 ${row.username} 的订单 #${row.order_id}？将按当前时刻结算计费，终点取轨迹尾点（无轨迹取起点）。`,
      '强制结束订单',
      { confirmButtonText: '强制结束', cancelButtonText: '取消', type: 'warning' },
    )
  } catch {
    return // 用户取消
  }
  endingId.value = row.order_id
  try {
    const { data } = await adminApi.forceEndOrder(row.order_id)
    if (data.status === 1) {
      ElMessage.success(`订单 #${data.order_id} 已结算，费用 ${data.fee} 元，用户余额 ${data.balance} 元`)
    } else {
      ElMessage.warning(`订单 #${data.order_id} 余额不足转异常，待支付 ${data.fee} 元，车辆已释放`)
    }
    await load()
  } finally {
    endingId.value = null
  }
}

onMounted(() => {
  load()
  refreshTimer = setInterval(load, REFRESH_INTERVAL_MS)
  tickTimer = setInterval(() => {
    now.value = Date.now()
  }, 1000)
})

onBeforeUnmount(() => {
  clearInterval(refreshTimer)
  clearInterval(tickTimer)
})
</script>

<template>
  <div class="ongoing-panel">
    <div class="toolbar">
      <span class="hint">
        静止超过超时的订单由系统自动锁车；此处可对停滞订单手动强制结束（同一结算路径）。列表每 10 秒自动刷新。
      </span>
      <el-button size="small" :loading="loading" @click="load">刷新</el-button>
    </div>
    <el-table v-loading="loading" :data="items">
      <el-table-column label="订单号" width="100">
        <template #default="{ row }">#{{ row.order_id }}</template>
      </el-table-column>
      <el-table-column prop="username" label="用户" min-width="120" />
      <el-table-column label="车辆" width="90">
        <template #default="{ row }">#{{ row.bike_id }}</template>
      </el-table-column>
      <el-table-column label="开始时间" width="170">
        <template #default="{ row }">{{ formatTime(row.start_time) }}</template>
      </el-table-column>
      <el-table-column label="已持续时长" width="110">
        <template #default="{ row }">{{ elapsedText(row) }}</template>
      </el-table-column>
      <el-table-column label="最后位移时间" width="170">
        <template #default="{ row }">{{ formatTime(row.last_move_time) }}</template>
      </el-table-column>
      <el-table-column label="操作" width="120">
        <template #default="{ row }">
          <el-button
            type="danger"
            size="small"
            :loading="endingId === row.order_id"
            @click="onForceEnd(row)"
          >
            强制结束
          </el-button>
        </template>
      </el-table-column>
      <template #empty>
        <el-empty description="当前没有进行中的订单" :image-size="80" />
      </template>
    </el-table>
  </div>
</template>

<style scoped>
.ongoing-panel {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.hint {
  color: var(--el-text-color-secondary);
  font-size: 13px;
  line-height: 1.5;
}
</style>
