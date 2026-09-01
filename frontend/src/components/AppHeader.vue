<script setup>
import { useRouter } from 'vue-router'

import { useUserStore } from '../stores/user'

const user = useUserStore()
const router = useRouter()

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
</template>

<style scoped>
.app-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  border-bottom: 1px solid var(--el-border-color-light);
  background: #fff;
}
.left {
  display: flex;
  align-items: center;
  gap: 16px;
}
.brand {
  font-size: 18px;
  font-weight: 700;
  color: var(--el-color-primary);
}
.right {
  display: flex;
  align-items: center;
  gap: 10px;
}
.username {
  color: var(--el-text-color-primary);
}
</style>
