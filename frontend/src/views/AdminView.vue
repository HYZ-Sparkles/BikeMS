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
    <!-- 页面头部（Cowboy 模式，DESIGN.md）：小眉题 + 大标题。放在 el-main 滚动区
         之外固定不动：各 tab 内容高度不同（表格/图表/地图），若放进滚动区，切 tab
         时滚动条与滚动位置变化会把标题拉扯移动 -->
    <div class="page-head rise-in admin-head">
      <div class="overline">Admin Console</div>
      <h1 class="headline">管理后台</h1>
    </div>
    <el-main class="main">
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
.admin-head {
  box-sizing: border-box;
  padding: 24px 20px 0;
  /* 同 AppHeader：页头不参与 flex 收缩，切 tab 时纹丝不动 */
  flex-shrink: 0;
}
.main {
  padding-top: 8px;
  /* 各 tab 内容高度不一，滚动条出现/消失会让内容宽度跳一次（tab 下横线随之
     拉伸收缩）；预留滚动条槽位保持内容宽度稳定 */
  scrollbar-gutter: stable;
}
.admin-tabs {
  margin-top: 4px;
}
</style>
