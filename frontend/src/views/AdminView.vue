<script setup>
import AppHeader from '../components/AppHeader.vue'
import FaultPanel from './admin/FaultPanel.vue'
import MonitorPanel from './admin/MonitorPanel.vue'
import OngoingOrdersPanel from './admin/OngoingOrdersPanel.vue'
import OverviewPanel from './admin/OverviewPanel.vue'
import StatsPanel from './admin/StatsPanel.vue'
</script>

<template>
  <!-- direction 显式声明：AppHeader 是包装组件，容器探测不到内部 el-header，
       不加会被当作横向布局，页头挤成左侧窄块 -->
  <el-container class="page" direction="vertical">
    <AppHeader />
    <el-main class="main">
      <!-- 页面头部（Cowboy 模式，DESIGN.md）：小眉题 + 大标题，与 tab 导航分层 -->
      <div class="page-head rise-in">
        <div class="overline">Admin Console</div>
        <h1 class="headline">管理后台</h1>
      </div>
      <!-- 管理后台各功能一栏一票：后续工单在此追加 tab-pane + 面板组件即可 -->
      <el-tabs class="admin-tabs">
        <el-tab-pane label="运营统计" lazy>
          <OverviewPanel />
        </el-tab-pane>
        <el-tab-pane label="车辆监控" lazy>
          <MonitorPanel />
        </el-tab-pane>
        <el-tab-pane label="用户/车辆统计" lazy>
          <StatsPanel />
        </el-tab-pane>
        <el-tab-pane label="进行中订单" lazy>
          <OngoingOrdersPanel />
        </el-tab-pane>
        <el-tab-pane label="故障处理" lazy>
          <FaultPanel />
        </el-tab-pane>
      </el-tabs>
    </el-main>
  </el-container>
</template>

<style scoped>
.page {
  height: 100%;
}
.main {
  /* el-main 自带 padding 改由内容区统一节奏：页头与 tab 间距 20px */
  padding-top: 24px;
}
.admin-tabs {
  margin-top: 8px;
}
</style>
