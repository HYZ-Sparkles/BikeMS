<script setup>
import AppHeader from '../components/AppHeader.vue'
</script>

<template>
  <!-- direction 显式声明：AppHeader 是包装组件，容器探测不到内部 el-header，
       不加会被当作横向布局，页头挤成左侧窄块 -->
  <el-container class="page" direction="vertical">
    <AppHeader />
    <el-main class="main">
      <el-empty description="地图骑行界面 —— 将在工单 05（附近检索与开锁）中实现" />
    </el-main>
  </el-container>
</template>

<style scoped>
.page {
  height: 100%;
}
.main {
  display: flex;
  align-items: center;
  justify-content: center;
}
</style>
