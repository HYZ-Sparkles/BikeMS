<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'

import AppHeader from '../components/AppHeader.vue'
import TrackReplayDialog from '../components/history/TrackReplayDialog.vue'
import { useTrackReplay } from '../components/history/useTrackReplay'
import { authApi } from '../api/auth'
import { historyApi } from '../api/history'
import { usersApi } from '../api/users'
import { useUserStore } from '../stores/user'
import { TX_TYPE_META, FAULT_STATUS_META, FAULT_TYPE_META, formatDistance, formatTime } from '../utils/format'
import { ORDER_STATUS_META, orderDurationText } from '../utils/order'
import { confirmRule, passwordRules } from '../utils/validation'

const user = useUserStore()
const router = useRouter()

const profile = computed(() => user.profile)
async function refreshProfile() {
  // 个人信息卡数据以服务端为准刷新
  const { data } = await authApi.profile()
  user.setProfile(data)
}

onMounted(async () => {
  await refreshProfile()
  // 交易流水 / 骑行记录 / 报修记录是骑行相关功能，管理员版用户管理不出现，
  // 数据按需懒加载（进入对应子视图才拉，见 switchView），首屏只拉个人信息
})

// ============================================================
// 子视图切换：主页 = 信息卡 + 入口按钮组；进入子视图后信息卡整个消失、
// 由子视图（带「返回个人信息」）取而代之（验收反馈修正 Q1 口径）。三个查询
// 各自懒加载：首次进入才拉，返回再进保留已拉数据（Q3）
// ============================================================
const SUB_VIEWS = {
  transactions: { title: '交易流水', load: () => loadTransactions() },
  rides: { title: '骑行记录', load: () => loadRideHistory() },
  faults: { title: '报修记录', load: () => loadFaults() },
}
const activeView = ref('home') // 'home' | 'transactions' | 'rides' | 'faults'
const loadedViews = new Set() // 已拉取过的子视图：返回再进不重拉

function switchView(view) {
  activeView.value = view
  if (!loadedViews.has(view)) {
    loadedViews.add(view)
    SUB_VIEWS[view].load()
  }
}

// ============================================================
// 修改密码
// ============================================================
const dialogVisible = ref(false)
const formRef = ref()
const form = reactive({ old_password: '', new_password: '', confirm: '' })
const loading = ref(false)

const rules = {
  old_password: [{ required: true, message: '请输入原密码', trigger: 'blur' }],
  new_password: passwordRules,
  confirm: confirmRule(() => form.new_password),
}

async function onChangePassword() {
  await formRef.value.validate()
  loading.value = true
  try {
    await authApi.changePassword({
      old_password: form.old_password,
      new_password: form.new_password,
    })
    dialogVisible.value = false
    ElMessage.success('密码修改成功，请重新登录')
    user.logout() // 改密后既有登录态立即失效（ADR 0007），须重新登录验证
    router.push({ name: 'login' })
  } finally {
    loading.value = false
  }
}

// ============================================================
// 余额充值
// ============================================================
const rechargeVisible = ref(false)
const rechargeFormRef = ref()
const rechargeForm = reactive({ amount: '' })
const rechargeLoading = ref(false)

// 与后端 RechargeRequest 口径一致：正数、最多两位小数、不超 DECIMAL(10,2) 单笔量程
const MAX_RECHARGE_AMOUNT = 99999999.99
const amountRules = [
  { required: true, message: '请输入充值金额', trigger: 'blur' },
  {
    validator: (_, value, callback) => {
      if (!/^\d+(\.\d{1,2})?$/.test(value)) {
        callback(new Error('金额须为数字且最多两位小数'))
      } else if (Number(value) <= 0) {
        callback(new Error('充值金额必须大于 0'))
      } else if (Number(value) > MAX_RECHARGE_AMOUNT) {
        callback(new Error('充值金额过大'))
      } else {
        callback()
      }
    },
    trigger: 'blur',
  },
]

async function onRecharge() {
  await rechargeFormRef.value.validate()
  rechargeLoading.value = true
  try {
    // 金额以字符串提交，避免浮点数精度引入第三位小数
    await usersApi.recharge({ amount: rechargeForm.amount })
    rechargeVisible.value = false
    ElMessage.success('充值成功，已实时到账')
    // 余额以服务端为准刷新 store；回到第一页即可看到最新充值流水
    await refreshProfile()
    txPage.value = 1
    await loadTransactions()
  } finally {
    rechargeLoading.value = false
  }
}

// ============================================================
// 交易流水（筛选 + 分页）
// ============================================================
const txLoading = ref(false)
const txItems = ref([])
const txTotal = ref(0)
const txPage = ref(1)
const txPageSize = ref(10)
const txType = ref(null) // null / '' 为全部，0 充值，1 消费
const txRange = ref([]) // [开始日期, 结束日期]，value-format YYYY-MM-DD

async function loadTransactions() {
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
    const { data } = await usersApi.myTransactions(params)
    txItems.value = data.items
    txTotal.value = data.total
  } finally {
    txLoading.value = false
  }
}

// 筛选条件或每页条数变化后回到第一页再查
function onQueryChange() {
  txPage.value = 1
  loadTransactions()
}

// ============================================================
// 骑行记录（筛选 + 分页 + 轨迹回放，工单 09）
// ============================================================
const rideLoading = ref(false)
const rideItems = ref([])
const rideTotal = ref(0)
const ridePage = ref(1)
const ridePageSize = ref(10)
const rideRange = ref([]) // [开始日期, 结束日期]，value-format YYYY-MM-DD

async function loadRideHistory() {
  rideLoading.value = true
  try {
    const params = { page: ridePage.value, page_size: ridePageSize.value }
    if (Array.isArray(rideRange.value) && rideRange.value.length === 2) {
      params.start_date = rideRange.value[0]
      params.end_date = rideRange.value[1]
    }
    const { data } = await historyApi.myHistory(params)
    rideItems.value = data.items
    rideTotal.value = data.total
  } finally {
    rideLoading.value = false
  }
}

// 筛选条件或每页条数变化后回到第一页再查
function onRideQueryChange() {
  ridePage.value = 1
  loadRideHistory()
}

// 回放弹窗：打开时按订单 id 拉详情（含 track 与起终点坐标）再开弹窗
const { replayVisible, replayOrder, openReplay } = useTrackReplay()

// ============================================================
// 报修记录（工单 08）：信用分加分的追溯依据（ADR 0001：报修记录即加分流水）
// ============================================================
const faultLoading = ref(false)
const faultItems = ref([])

async function loadFaults() {
  faultLoading.value = true
  try {
    const { data } = await usersApi.myFaults()
    faultItems.value = data
  } finally {
    faultLoading.value = false
  }
}
</script>

<template>
  <!-- direction 显式声明：AppHeader 是包装组件，容器探测不到内部 el-header，
       不加会被当作横向布局，页头挤成左侧窄块 -->
  <el-container class="page" direction="vertical">
    <AppHeader />
    <el-main class="main">
      <!-- 信息卡与子视图互斥替换（验收反馈修正 Q1 口径）：进入子视图时信息卡
           整个消失，返回个人信息才回到信息卡；管理员版没有子视图恒为信息卡 -->
      <el-card v-if="activeView === 'home'" class="profile-card" header="个人信息">
        <el-descriptions :column="2" border>
          <el-descriptions-item label="用户名">{{ profile?.username }}</el-descriptions-item>
          <el-descriptions-item label="角色">
            <el-tag :type="user.isAdmin ? 'danger' : 'primary'" size="small">
              {{ user.isAdmin ? '管理员' : '普通用户' }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item v-if="!user.isAdmin" label="余额（元）">
            {{ profile?.balance ?? '—' }}
          </el-descriptions-item>
          <el-descriptions-item v-if="!user.isAdmin" label="信用分">
            {{ profile?.credit ?? '—' }}
          </el-descriptions-item>
          <el-descriptions-item label="注册时间">
            {{ formatTime(profile?.created_at) }}
          </el-descriptions-item>
          <el-descriptions-item label="最近登录">
            {{ formatTime(profile?.last_login) }}
          </el-descriptions-item>
        </el-descriptions>
        <div class="actions">
          <el-button v-if="!user.isAdmin" type="success" @click="rechargeVisible = true">
            充值
          </el-button>
          <el-button type="primary" @click="dialogVisible = true">修改密码</el-button>
        </div>
      </el-card>

      <!-- 普通用户：主页是个人信息卡 + 三个入口按钮；点击进入对应子视图后信息卡
           整个消失、由子视图（带「返回个人信息」）取而代之。卡片统一 960px 对齐（Q2） -->
      <template v-if="!user.isAdmin">
        <div v-if="activeView === 'home'" class="entry-row">
          <el-button type="primary" plain @click="switchView('transactions')">
            交易流水
          </el-button>
          <el-button type="success" plain @click="switchView('rides')">骑行记录</el-button>
          <el-button type="warning" plain @click="switchView('faults')">报修记录</el-button>
        </div>

        <el-card v-else class="profile-card">
          <template #header>
            <div class="sub-header">
              <span>{{ SUB_VIEWS[activeView].title }}</span>
              <el-button size="small" text @click="activeView = 'home'">
                返回个人信息
              </el-button>
            </div>
          </template>

          <!-- 交易流水（筛选 + 分页） -->
          <template v-if="activeView === 'transactions'">
            <div class="filters">
              <el-select
                v-model="txType"
                clearable
                placeholder="全部类型"
                style="width: 140px"
                @change="onQueryChange"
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
                @change="onQueryChange"
              />
            </div>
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
              @current-change="loadTransactions"
              @size-change="onQueryChange"
            />
          </template>

          <!-- 骑行记录（工单 09）：倒序 + 日期筛选 + 分页；行内「回放」打开轨迹弹窗 -->
          <template v-else-if="activeView === 'rides'">
            <div class="filters">
              <el-date-picker
                v-model="rideRange"
                type="daterange"
                value-format="YYYY-MM-DD"
                range-separator="至"
                start-placeholder="开始日期"
                end-placeholder="结束日期"
                @change="onRideQueryChange"
              />
            </div>
            <el-table v-loading="rideLoading" :data="rideItems" stripe>
              <el-table-column label="开始时间" width="165">
                <template #default="{ row }">{{ formatTime(row.start_time) }}</template>
              </el-table-column>
              <el-table-column label="结束时间" width="165">
                <template #default="{ row }">{{ formatTime(row.end_time) }}</template>
              </el-table-column>
              <el-table-column label="时长" width="85">
                <template #default="{ row }">{{ orderDurationText(row) }}</template>
              </el-table-column>
              <el-table-column label="距离" width="100">
                <template #default="{ row }">
                  {{ row.distance != null ? formatDistance(row.distance) : '—' }}
                </template>
              </el-table-column>
              <el-table-column label="费用（元）" width="90">
                <template #default="{ row }">{{ row.fee ?? '—' }}</template>
              </el-table-column>
              <el-table-column label="状态" width="80">
                <template #default="{ row }">
                  <el-tag :type="ORDER_STATUS_META[row.status].tag" size="small">
                    {{ ORDER_STATUS_META[row.status].label }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column label="操作" min-width="70">
                <template #default="{ row }">
                  <el-button size="small" type="primary" plain @click="openReplay(row)">
                    回放
                  </el-button>
                </template>
              </el-table-column>
            </el-table>
            <el-pagination
              v-model:current-page="ridePage"
              v-model:page-size="ridePageSize"
              class="pagination"
              :total="rideTotal"
              :page-sizes="[5, 10, 20, 50]"
              layout="total, sizes, prev, pager, next"
              @current-change="loadRideHistory"
              @size-change="onRideQueryChange"
            />
          </template>

          <!-- 报修记录（工单 08）：信用分加分的追溯依据，与个人信息卡的信用分对照 -->
          <template v-else>
            <el-table v-loading="faultLoading" :data="faultItems" stripe>
              <el-table-column label="车辆" width="90">
                <template #default="{ row }">#{{ row.bike_id }}</template>
              </el-table-column>
              <el-table-column label="故障类型" width="90">
                <template #default="{ row }">
                  <el-tag type="warning" size="small">
                    {{ FAULT_TYPE_META[row.fault_type]?.label ?? '未知' }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column label="描述" min-width="160" show-overflow-tooltip>
                <template #default="{ row }">{{ row.description ?? '—' }}</template>
              </el-table-column>
              <el-table-column label="提交时间" width="165">
                <template #default="{ row }">{{ formatTime(row.create_time) }}</template>
              </el-table-column>
              <el-table-column label="处理状态" width="90">
                <template #default="{ row }">
                  <el-tag :type="FAULT_STATUS_META[row.status]?.tag ?? 'info'" size="small">
                    {{ FAULT_STATUS_META[row.status]?.label ?? '未知' }}
                  </el-tag>
                </template>
              </el-table-column>
              <template #empty>
                <el-empty
                  description="暂无报修记录；关锁时勾选「车辆故障」提交报修可得信用分 +5（上限 200）"
                  :image-size="80"
                />
              </template>
            </el-table>
          </template>
        </el-card>
      </template>

      <el-dialog v-model="dialogVisible" title="修改密码" width="420px">
        <el-form ref="formRef" :model="form" :rules="rules" label-position="top">
          <el-form-item label="原密码" prop="old_password">
            <el-input v-model="form.old_password" type="password" show-password />
          </el-form-item>
          <el-form-item label="新密码" prop="new_password">
            <el-input v-model="form.new_password" type="password" show-password />
          </el-form-item>
          <el-form-item label="确认新密码" prop="confirm">
            <el-input v-model="form.confirm" type="password" show-password />
          </el-form-item>
        </el-form>
        <template #footer>
          <el-button @click="dialogVisible = false">取消</el-button>
          <el-button type="primary" :loading="loading" @click="onChangePassword">确认修改</el-button>
        </template>
      </el-dialog>

      <el-dialog v-model="rechargeVisible" title="余额充值" width="420px" @closed="rechargeForm.amount = ''">
        <el-form ref="rechargeFormRef" :model="rechargeForm" label-position="top">
          <el-form-item label="充值金额（元）" prop="amount" :rules="amountRules">
            <el-input
              v-model="rechargeForm.amount"
              placeholder="正数，最多两位小数"
              clearable
              @keyup.enter="onRecharge"
            />
          </el-form-item>
        </el-form>
        <template #footer>
          <el-button @click="rechargeVisible = false">取消</el-button>
          <el-button type="success" :loading="rechargeLoading" @click="onRecharge">确认充值</el-button>
        </template>
      </el-dialog>

      <!-- 轨迹回放（工单 09）：有轨迹画折线可播放，无轨迹（导入历史订单）画起终点虚线 -->
      <TrackReplayDialog v-model="replayVisible" :order="replayOrder" />
    </el-main>
  </el-container>
</template>

<style scoped>
.page {
  height: 100%;
}
.main {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 16px;
  background: #f5f7fa;
}
.profile-card {
  width: 960px; /* 全部卡片统一宽度：切换子视图卡宽不跳动（Q2） */
  height: fit-content;
}
/* 入口按钮组与卡片同宽对齐，三钮均分 */
.entry-row {
  display: flex;
  gap: 12px;
  width: 960px;
}
.entry-row .el-button {
  flex: 1;
  margin: 0;
}
.sub-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.actions {
  margin-top: 16px;
}
.filters {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  margin-bottom: 16px;
}
.amount-in {
  color: #67c23a;
  font-weight: 600;
}
.amount-out {
  color: #f56c6c;
  font-weight: 600;
}
.pagination {
  margin-top: 16px;
  justify-content: flex-end;
}
</style>
