<script setup>
import { onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'

import { adminApi } from '../../api/admin'
import { BIKE_STATUS_META, FAULT_TYPE_META, formatTime } from '../../utils/format'

// 故障处理面板（工单 08）：待处理报修列表 + 详情查看 + 修复 / 报废两个处理出口。
// 修复：车辆恢复正常、记录处理时间并更新最后维护时间；报废：车辆转报废（历史
// 订单保留）；两出口都把报修标记已处理，处理完成即出队。运营总览的「待处理报修
// 数」与本列表同源（faults.status=0）。
const items = ref([])
const loading = ref(false)
const handlingId = ref(null)
const detailVisible = ref(false)
const detail = ref(null)
// 处理动作会改变车辆四态与待处理报修数：通知父级刷新运营总览
const emit = defineEmits(['handled'])

async function load() {
  loading.value = true
  try {
    const { data } = await adminApi.pendingFaults()
    items.value = data.items
  } finally {
    loading.value = false
  }
}

function openDetail(row) {
  detail.value = row
  detailVisible.value = true
}

async function onHandle(row, action) {
  const isRepair = action === 'repair'
  try {
    await ElMessageBox.confirm(
      isRepair
        ? `确认修复车辆 #${row.bike_id}？车辆将恢复正常并更新最后维护时间，报修 #${row.fault_id} 标记为已处理。`
        : `确认报废车辆 #${row.bike_id}？车辆将转为报废（不进检索与监控默认视图），历史订单保留，报修 #${row.fault_id} 标记为已处理。`,
      isRepair ? '修复报修' : '报废车辆',
      {
        confirmButtonText: isRepair ? '修复' : '报废',
        cancelButtonText: '取消',
        type: isRepair ? 'info' : 'warning',
      },
    )
  } catch {
    return // 管理员取消
  }
  handlingId.value = row.fault_id
  try {
    await adminApi.handleFault(row.fault_id, action)
    ElMessage.success(
      isRepair
        ? `车辆 #${row.bike_id} 已修复，报修 #${row.fault_id} 已处理`
        : `车辆 #${row.bike_id} 已报废，报修 #${row.fault_id} 已处理`,
    )
    // 详情弹窗里发起的处理：随出队一并关闭，避免残留已处理行的旧快照
    if (detail.value?.fault_id === row.fault_id) detailVisible.value = false
    // 车辆状态 / 待处理报修数已变化：运营总览立即重新拉数据
    emit('handled')
    await load()
  } finally {
    handlingId.value = null
  }
}

onMounted(load)
</script>

<template>
  <div class="fault-panel">
    <div class="toolbar">
      <span class="hint">
        用户关锁时报修的故障车在此闭环处理：修复后车辆恢复正常并更新维护时间，报废后不再进入检索与监控默认视图。
      </span>
      <el-button size="small" :loading="loading" @click="load">刷新</el-button>
    </div>
    <el-table v-loading="loading" :data="items" stripe>
      <el-table-column label="报修号" width="90">
        <template #default="{ row }">#{{ row.fault_id }}</template>
      </el-table-column>
      <el-table-column label="车辆" width="90">
        <template #default="{ row }">#{{ row.bike_id }}</template>
      </el-table-column>
      <el-table-column label="车辆状态" width="100">
        <template #default="{ row }">
          <el-tag :type="BIKE_STATUS_META[row.bike_status]?.tag ?? 'info'" size="small">
            {{ BIKE_STATUS_META[row.bike_status]?.label ?? '未知' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="报修人" min-width="110">
        <template #default="{ row }">{{ row.username ?? '—（已注销）' }}</template>
      </el-table-column>
      <el-table-column label="故障类型" width="90">
        <template #default="{ row }">
          <el-tag type="warning" size="small">
            {{ FAULT_TYPE_META[row.fault_type]?.label ?? '未知' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="提交时间" width="170">
        <template #default="{ row }">{{ formatTime(row.create_time) }}</template>
      </el-table-column>
      <el-table-column label="操作" width="230">
        <template #default="{ row }">
          <el-button size="small" @click="openDetail(row)">详情</el-button>
          <el-button
            type="success"
            size="small"
            :loading="handlingId === row.fault_id"
            @click="onHandle(row, 'repair')"
          >
            修复
          </el-button>
          <el-button
            type="danger"
            size="small"
            plain
            :loading="handlingId === row.fault_id"
            @click="onHandle(row, 'scrap')"
          >
            报废
          </el-button>
        </template>
      </el-table-column>
      <template #empty>
        <el-empty description="当前没有待处理的报修" :image-size="80" />
      </template>
    </el-table>

    <!-- 报修详情：类型与描述、报修人、报修时间、车辆信息 -->
    <el-dialog v-model="detailVisible" title="报修详情" width="440px">
      <el-descriptions v-if="detail" :column="1" border>
        <el-descriptions-item label="报修号">#{{ detail.fault_id }}</el-descriptions-item>
        <el-descriptions-item label="车辆">#{{ detail.bike_id }}</el-descriptions-item>
        <el-descriptions-item label="车辆状态">
          <el-tag :type="BIKE_STATUS_META[detail.bike_status]?.tag ?? 'info'" size="small">
            {{ BIKE_STATUS_META[detail.bike_status]?.label ?? '未知' }}
          </el-tag>
        </el-descriptions-item>
        <el-descriptions-item label="报修人">{{ detail.username ?? '—（已注销）' }}</el-descriptions-item>
        <el-descriptions-item label="故障类型">
          {{ FAULT_TYPE_META[detail.fault_type]?.label ?? '未知' }}
        </el-descriptions-item>
        <el-descriptions-item label="描述">{{ detail.description ?? '—' }}</el-descriptions-item>
        <el-descriptions-item label="提交时间">{{ formatTime(detail.create_time) }}</el-descriptions-item>
      </el-descriptions>
      <template #footer>
        <el-button @click="detailVisible = false">关闭</el-button>
        <el-button
          type="success"
          :loading="handlingId === detail?.fault_id"
          @click="detail && onHandle(detail, 'repair')"
        >
          修复
        </el-button>
        <el-button
          type="danger"
          plain
          :loading="handlingId === detail?.fault_id"
          @click="detail && onHandle(detail, 'scrap')"
        >
          报废
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.fault-panel {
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
