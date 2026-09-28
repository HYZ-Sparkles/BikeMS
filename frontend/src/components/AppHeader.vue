<script setup>
import { onActivated, onBeforeUnmount, onDeactivated, onMounted } from 'vue'
import { useRouter } from 'vue-router'

import { useSimStore } from '../stores/sim'
import { useUserStore } from '../stores/user'

const user = useUserStore()
const sim = useSimStore()
const router = useRouter()

// 全局「模拟模式」标识（spec·模拟模式）：各界面顶部轮询模式状态，
// 所有在线前端同步可见；模拟移动等控件由地图骑行界面另行实现（工单 05+）
const SIM_POLL_INTERVAL_MS = 5000
let simTimer = null

// keep-alive 内嵌时（地图骑行页被缓存，ADR 0010）首挂载 onMounted 与
// onActivated 都会触发、切走 / 切回触发 deactivated / activated——起停
// 幂等，保证任一时刻至多一份轮询（不与当前页面实例双份轮询）
function startPoll() {
  if (simTimer) return
  sim.refresh()
  simTimer = setInterval(() => sim.refresh(), SIM_POLL_INTERVAL_MS)
}

function stopPoll() {
  if (simTimer) {
    clearInterval(simTimer)
    simTimer = null
  }
}

onMounted(startPoll)
onActivated(startPoll)
onDeactivated(stopPoll)
onBeforeUnmount(stopPoll)

async function onLogout() {
  user.logout() // JWT 无状态，退出即前端清除登录态
  router.push({ name: 'login' })
}
</script>

<template>
  <el-header class="app-header">
    <div class="left">
      <span class="brand">BikeMS</span>
      <el-menu mode="horizontal" :default-active="$route.path" router :ellipsis="false">
        <el-menu-item v-if="!user.isAdmin" index="/ride">地图骑行</el-menu-item>
        <el-menu-item v-if="user.isAdmin" index="/admin">管理后台</el-menu-item>
        <el-menu-item index="/me">用户管理</el-menu-item>
      </el-menu>
    </div>
    <div class="right">
      <span class="username">{{ user.profile?.username }}</span>
      <el-tag :type="user.isAdmin ? 'danger' : 'primary'" size="small">
        {{ user.isAdmin ? '管理员' : '普通用户' }}
      </el-tag>
      <el-button size="small" @click="onLogout">退出登录</el-button>
    </div>
  </el-header>
  <el-alert
    v-if="sim.loaded && sim.simMode"
    class="sim-banner"
    type="warning"
    :closable="false"
    show-icon
    title="模拟模式已开启：业务时间刻度为演示值（全局生效）"
  />
</template>

<style scoped>
.app-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  border-bottom: 1px solid var(--el-border-color-light);
  background: #fff;
  /* 兄弟 el-main 是 flex:1 1 auto（basis=内容自然高度），管理后台/用户管理
     各 tab 内容高度不同且常超容器，flex 收缩按 basis 加权分摊会把 header 与
     横幅压扁、页面标题随之上下漂移——头部固定不参与收缩 */
  flex-shrink: 0;
}
.left {
  display: flex;
  align-items: center;
  gap: 20px;
}
.brand {
  font-size: 18px;
  font-weight: 800;
  letter-spacing: -0.02em;
  color: var(--el-text-color-primary);
}
.right {
  display: flex;
  align-items: center;
  gap: 10px;
}
.username {
  color: var(--el-text-color-primary);
}
.sim-banner {
  --el-alert-padding-with-title: 6px 16px;
  /* 同 .app-header：横幅高度固定，不随兄弟 el-main 的内容高度被 flex 压缩 */
  flex-shrink: 0;
}
</style>
