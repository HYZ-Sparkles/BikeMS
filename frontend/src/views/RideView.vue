<script setup>
import AppHeader from '../components/AppHeader.vue'
</script>

<template>
  <el-container class="page">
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
