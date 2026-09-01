<script setup>
import AppHeader from '../components/AppHeader.vue'
</script>

<template>
  <el-container class="page">
    <AppHeader />
    <el-main class="main">
      <el-empty description="管理后台界面 —— 将在工单 11/12/13（统计分析/监控地图/统计表格）中实现" />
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
