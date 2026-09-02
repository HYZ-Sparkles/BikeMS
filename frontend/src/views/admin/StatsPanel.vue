<script setup>
// 工单 13：用户/车辆统计面板——三个子页签：
//   1. 用户骑行统计（v_user_ride_stats 视图：总次数/总时长/总距离/总消费，
//      表头点击排序走后端 order_by/order，用户名模糊搜索）
//   2. 车辆使用频率（bikes 表按 total_rides 降序，状态筛选，识别高频车/僵尸车）
//   3. 用户流水查询（管理员查任意用户完整流水，对账用；样式对齐 ProfileView 流水表）
import { onMounted, ref } from 'vue'

import { adminApi } from '../../api/admin'
import BikeOrderHistoryDialog from '../../components/history/BikeOrderHistoryDialog.vue'
import {
  BIKE_STATUS_META,
  TX_TYPE_META,
  formatDurationMinutes,
  formatTime,
} from '../../utils/format'

// ============================================================
// 子页签 1：用户骑行统计
// ============================================================
const userLoading = ref(false)
const userItems = ref([])
const userTotal = ref(0)
const userPage = ref(1)
const userPageSize = ref(10)
const userSearch = ref('') // 搜索框绑定值（回车/按钮时才生效）
const userKeyword = ref('') // 已生效的关键字（翻页/排序时保持）
// 排序口径（接口枚举；默认总次数降序）。注意 total_duration 是接口枚举名，
// 行数据字段是 total_duration_sec（视图列带单位后缀），渲染时分开取。
const userOrderBy = ref('total_rides')
const userOrder = ref('desc')

async function loadUserStats() {
  userLoading.value = true
  try {
    const params = {
      page: userPage.value,
      page_size: userPageSize.value,
      order_by: userOrderBy.value,
      order: userOrder.value,
    }
    if (userKeyword.value) {
      params.username = userKeyword.value
    }
    const { data } = await adminApi.userRideStats(params)
    userItems.value = data.items
    userTotal.value = data.total
  } finally {
    userLoading.value = false
  }
}

// 回车 / 搜索按钮 / 清空输入框共用：关键字生效并回到第一页
function onUserSearch() {
  userKeyword.value = userSearch.value.trim()
  userPage.value = 1
  loadUserStats()
}

// 每页条数变化：回到第一页重查（不改动未提交的搜索框文本）
function onUserPageResize() {
  userPage.value = 1
  loadUserStats()
}

// 表头点击排序（sortable="custom"）：排序在 SQL 里做，前端只回传枚举与方向；
// 第三次点击取消排序时回到默认（总次数降序）
function onUserSortChange({ prop, order }) {
  if (order === 'ascending') {
    userOrderBy.value = prop
    userOrder.value = 'asc'
  } else if (order === 'descending') {
    userOrderBy.value = prop
    userOrder.value = 'desc'
  } else {
    userOrderBy.value = 'total_rides'
    userOrder.value = 'desc'
  }
  userPage.value = 1
  loadUserStats()
}

// ============================================================
// 子页签 2：车辆使用频率（后端固定按 total_rides 降序，表格无需排序）
// ============================================================
const bikeLoading = ref(false)
const bikeItems = ref([])
const bikeTotal = ref(0)
const bikePage = ref(1)
const bikePageSize = ref(10)
const bikeStatus = ref(null) // null 全部 / 0 正常 / 1 骑行中 / 2 故障 / 3 报废

async function loadBikes() {
  bikeLoading.value = true
  try {
    const params = { page: bikePage.value, page_size: bikePageSize.value }
    if (bikeStatus.value !== null && bikeStatus.value !== '') {
      params.status = bikeStatus.value
    }
    const { data } = await adminApi.bikeStats(params)
    bikeItems.value = data.items
    bikeTotal.value = data.total
  } finally {
    bikeLoading.value = false
  }
}

// 筛选或每页条数变化后回到第一页再查
function onBikeQueryChange() {
  bikePage.value = 1
  loadBikes()
}

// 车辆骑行历史（工单 09）：行操作打开弹窗（订单列表 + 单条回放在弹窗内完成）
const bikeHistoryVisible = ref(false)
const bikeHistoryBikeId = ref(null)
function openBikeHistory(row) {
  bikeHistoryBikeId.value = row.bike_id
  bikeHistoryVisible.value = true
}

// ============================================================
// 子页签 3：用户流水查询
// ============================================================
const txLoading = ref(false)
const txItems = ref([])
const txTotal = ref(0)
const txPage = ref(1)
const txPageSize = ref(10)
const txType = ref(null) // null 全部 / 0 充值 / 1 消费
const txRange = ref([]) // [开始日期, 结束日期]，value-format YYYY-MM-DD
const selectedUserId = ref(null) // 选中的目标用户
const userOptions = ref([]) // 远程搜索候选 [{ value: user_id, label: username }]
const userSearching = ref(false)

// 借用户骑行统计接口按用户名模糊匹配候选（page_size 放大供挑选）
async function searchUsers(query) {
  if (!query) return
  userSearching.value = true
  try {
    const { data } = await adminApi.userRideStats({
      username: query,
      page_size: 50,
      order_by: 'total_rides',
      order: 'desc',
    })
    userOptions.value = data.items.map((u) => ({ value: u.user_id, label: u.username }))
  } finally {
    userSearching.value = false
  }
}

async function loadUserTransactions() {
  if (!selectedUserId.value) {
    txItems.value = []
    txTotal.value = 0
    return
  }
  txLoading.value = true
  try {
    const params = { page: txPage.value, page_size: txPageSize.value }
    if (txType.value === 0 || txType.value === 1) {
      params.type = txType.value
    }
    if (Array.isArray(txRange.value) && txRange.value.length === 2) {
      params.start_date = txRange.value[0]
      params.end_date = txRange.value[1]
    }
    const { data } = await adminApi.userTransactions(selectedUserId.value, params)
    txItems.value = data.items
    txTotal.value = data.total
  } finally {
    txLoading.value = false
  }
}

// 选中的用户或筛选条件变化后回到第一页再查
function onTxQueryChange() {
  txPage.value = 1
  loadUserTransactions()
}

onMounted(() => {
  loadUserStats()
  loadBikes()
})
</script>

<template>
  <el-tabs>
    <!-- ================================================== -->
    <!-- 用户骑行统计 -->
    <!-- ================================================== -->
    <el-tab-pane label="用户骑行统计">
      <div class="filters">
        <el-input
          v-model="userSearch"
          placeholder="按用户名搜索（包含匹配）"
          clearable
          style="width: 220px"
          @keyup.enter="onUserSearch"
          @clear="onUserSearch"
        />
        <el-button type="primary" @click="onUserSearch">搜索</el-button>
      </div>
      <el-table v-loading="userLoading" :data="userItems" stripe>
        <el-table-column prop="username" label="用户名" min-width="120" />
        <el-table-column prop="total_rides" label="总次数" sortable="custom" width="110" />
        <el-table-column prop="total_duration" label="总时长" sortable="custom" width="140">
          <template #default="{ row }">{{ formatDurationMinutes(row.total_duration_sec) }}</template>
        </el-table-column>
        <el-table-column prop="total_distance" label="总距离" sortable="custom" width="120">
          <template #default="{ row }">{{ (row.total_distance_m / 1000).toFixed(1) }} km</template>
        </el-table-column>
        <el-table-column prop="total_spent" label="总消费（元）" sortable="custom" width="140" />
      </el-table>
      <el-pagination
        v-model:current-page="userPage"
        v-model:page-size="userPageSize"
        class="pagination"
        :total="userTotal"
        :page-sizes="[5, 10, 20, 50]"
        layout="total, sizes, prev, pager, next"
        @current-change="loadUserStats"
        @size-change="onUserPageResize"
      />
    </el-tab-pane>

    <!-- ================================================== -->
    <!-- 车辆使用频率 -->
    <!-- ================================================== -->
    <el-tab-pane label="车辆使用频率">
      <div class="filters">
        <el-select
          v-model="bikeStatus"
          clearable
          placeholder="全部状态"
          style="width: 140px"
          @change="onBikeQueryChange"
        >
          <el-option
            v-for="(meta, value) in BIKE_STATUS_META"
            :key="value"
            :label="meta.label"
            :value="Number(value)"
          />
        </el-select>
      </div>
      <el-table v-loading="bikeLoading" :data="bikeItems" stripe>
        <el-table-column prop="bike_id" label="编号" width="100" />
        <el-table-column label="状态" width="110">
          <template #default="{ row }">
            <el-tag :type="BIKE_STATUS_META[row.status].tag" size="small">
              {{ BIKE_STATUS_META[row.status].label }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="total_rides" label="总骑行次数" width="120" />
        <el-table-column label="最后维护时间" width="180">
          <template #default="{ row }">{{ formatTime(row.last_maintenance) }}</template>
        </el-table-column>
        <el-table-column label="录入时间">
          <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
        </el-table-column>
        <!-- 骑行历史（工单 09）：谁在何时骑过这条车的全部订单，弹窗内可逐单回放 -->
        <el-table-column label="操作" width="110">
          <template #default="{ row }">
            <el-button size="small" type="primary" plain @click="openBikeHistory(row)">
              骑行历史
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-pagination
        v-model:current-page="bikePage"
        v-model:page-size="bikePageSize"
        class="pagination"
        :total="bikeTotal"
        :page-sizes="[5, 10, 20, 50]"
        layout="total, sizes, prev, pager, next"
        @current-change="loadBikes"
        @size-change="onBikeQueryChange"
      />
    </el-tab-pane>

    <!-- ================================================== -->
    <!-- 用户流水查询（对账） -->
    <!-- ================================================== -->
    <el-tab-pane label="用户流水查询">
      <div class="filters">
        <!-- 远程搜索：借用户统计接口按用户名找候选，选中即查其全量流水 -->
        <el-select
          v-model="selectedUserId"
          filterable
          remote
          clearable
          :remote-method="searchUsers"
          :loading="userSearching"
          placeholder="输入用户名搜索并选择用户"
          style="width: 220px"
          @change="onTxQueryChange"
        >
          <el-option
            v-for="u in userOptions"
            :key="u.value"
            :label="u.label"
            :value="u.value"
          />
        </el-select>
        <el-select
          v-model="txType"
          clearable
          placeholder="全部类型"
          style="width: 120px"
          :disabled="!selectedUserId"
          @change="onTxQueryChange"
        >
          <el-option label="充值" :value="0" />
          <el-option label="消费" :value="1" />
        </el-select>
        <el-date-picker
          v-model="txRange"
          type="daterange"
          value-format="YYYY-MM-DD"
          range-separator="至"
          start-placeholder="开始日期"
          end-placeholder="结束日期"
          :disabled="!selectedUserId"
          @change="onTxQueryChange"
        />
      </div>
      <el-empty v-if="!selectedUserId" description="请先搜索并选择要查询的用户" />
      <template v-else>
        <el-table v-loading="txLoading" :data="txItems" stripe>
          <el-table-column label="时间" width="180">
            <template #default="{ row }">{{ formatTime(row.create_time) }}</template>
          </el-table-column>
          <el-table-column label="类型" width="90">
            <template #default="{ row }">
              <el-tag :type="TX_TYPE_META[row.type].tag" size="small">
                {{ TX_TYPE_META[row.type].label }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="金额（元）" width="140">
            <template #default="{ row }">
              <!-- 金额后端序列化为字符串直接展示；正充值绿、消费红（对齐 ProfileView） -->
              <span :class="Number(row.amount) > 0 ? 'amount-in' : 'amount-out'">
                {{ Number(row.amount) > 0 ? `+${row.amount}` : row.amount }}
              </span>
            </template>
          </el-table-column>
          <el-table-column label="关联订单">
            <template #default="{ row }">{{ row.related_id ?? '—' }}</template>
          </el-table-column>
        </el-table>
        <el-pagination
          v-model:current-page="txPage"
          v-model:page-size="txPageSize"
          class="pagination"
          :total="txTotal"
          :page-sizes="[5, 10, 20, 50]"
          layout="total, sizes, prev, pager, next"
          @current-change="loadUserTransactions"
          @size-change="onTxQueryChange"
        />
      </template>
    </el-tab-pane>
  </el-tabs>

  <!-- 车辆骑行历史弹窗（工单 09）：列该车全部订单，点单条「回放」复用轨迹回放弹窗 -->
  <BikeOrderHistoryDialog v-model="bikeHistoryVisible" :bike-id="bikeHistoryBikeId" />
</template>

<style scoped>
.filters {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  margin-bottom: 16px;
}
.pagination {
  margin-top: 16px;
  justify-content: flex-end;
}
.amount-in {
  color: #67c23a;
  font-weight: 600;
}
.amount-out {
  color: #f56c6c;
  font-weight: 600;
}
</style>
