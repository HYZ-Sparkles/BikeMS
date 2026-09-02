<script setup>
// 车辆骑行历史弹窗（工单 09，管理端）：某辆车的全部订单（谁在何时骑过），
// 含导入历史订单与运行期订单。点单条「回放」经订单详情接口取轨迹后，
// 复用 TrackReplayDialog（有轨迹回放轨迹、无轨迹按起终点连线）。
import { ref, watch } from 'vue'

import { historyApi } from '../../api/history'
import { formatDistance, formatTime } from '../../utils/format'
import { ORDER_STATUS_META, orderDurationText } from '../../utils/order'
import TrackReplayDialog from './TrackReplayDialog.vue'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  // 目标车辆 id（StatsPanel 车辆使用频率表格行传入）
  bikeId: { type: Number, default: null },
})
const emit = defineEmits(['update:modelValue'])

const loading = ref(false)
const items = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(10)

async function load() {
  if (!props.bikeId) return
  loading.value = true
  try {
    const { data } = await historyApi.bikeOrders(props.bikeId, {
      page: page.value,
      page_size: pageSize.value,
    })
    items.value = data.items
    total.value = data.total
  } finally {
    loading.value = false
  }
}

// 每次打开回到第一页重查（车辆可能刚被骑行过）
watch(
  () => props.modelValue,
  (open) => {
    if (open) {
      page.value = 1
      load()
    }
  },
)

function onPageResize() {
  page.value = 1
  load()
}

// ============================================================
// 单条回放：取订单详情（含轨迹）传给回放弹窗
// ============================================================
const replayVisible = ref(false)
const replayOrder = ref(null)
async function openReplay(row) {
  const { data } = await historyApi.orderDetail(row.order_id)
  replayOrder.value = data
  replayVisible.value = true
}
</script>

<template>
  <el-dialog
    append-to-body
    :model-value="modelValue"
    :title="bikeId ? `车辆 #${bikeId} 骑行历史` : '车辆骑行历史'"
    width="860px"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <el-table v-loading="loading" :data="items" stripe>
      <el-table-column prop="username" label="骑行人" width="110" />
      <el-table-column label="开始时间" width="165">
        <template #default="{ row }">{{ formatTime(row.start_time) }}</template>
      </el-table-column>
      <el-table-column label="结束时间" width="165">
        <template #default="{ row }">{{ formatTime(row.end_time) }}</template>
      </el-table-column>
      <el-table-column label="时长" width="90">
        <template #default="{ row }">{{ orderDurationText(row) }}</template>
      </el-table-column>
      <el-table-column label="距离" width="100">
        <template #default="{ row }">
          {{ row.distance != null ? formatDistance(row.distance) : '—' }}
        </template>
      </el-table-column>
      <el-table-column label="费用（元）" width="95">
        <template #default="{ row }">{{ row.fee ?? '—' }}</template>
      </el-table-column>
      <el-table-column label="状态" width="80">
        <template #default="{ row }">
          <el-tag :type="ORDER_STATUS_META[row.status].tag" size="small">
            {{ ORDER_STATUS_META[row.status].label }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="操作" min-width="80">
        <template #default="{ row }">
          <el-button size="small" type="primary" plain @click="openReplay(row)">回放</el-button>
        </template>
      </el-table-column>
    </el-table>
    <el-pagination
      v-model:current-page="page"
      v-model:page-size="pageSize"
      class="pagination"
      :total="total"
      :page-sizes="[5, 10, 20, 50]"
      layout="total, sizes, prev, pager, next"
      @current-change="load"
      @size-change="onPageResize"
    />

    <TrackReplayDialog v-model="replayVisible" :order="replayOrder" />
  </el-dialog>
</template>

<style scoped>
.pagination {
  justify-content: flex-end;
  margin-top: 16px;
}
</style>
