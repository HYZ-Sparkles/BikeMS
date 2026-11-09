<script setup>
import { ref, watch } from 'vue'

import AppHeader from '../components/AppHeader.vue'
import FaultPanel from './admin/FaultPanel.vue'
import MonitorPanel from './admin/MonitorPanel.vue'
import OngoingOrdersPanel from './admin/OngoingOrdersPanel.vue'
import OverviewPanel from './admin/OverviewPanel.vue'
import StatsPanel from './admin/StatsPanel.vue'

// lazy tab 下的面板只在首次激活时挂载：运营总览切走再切回不会重新拉数据。
// 切回该 tab、或故障处理改变了车辆/报修状态时，主动让总览重新拉一次。
const activeTab = ref('overview')
const overviewRef = ref(null)
watch(activeTab, (name) => {
  if (name === 'overview') overviewRef.value?.refresh()
})
function onDataChanged() {
  overviewRef.value?.refresh()
}
</script>

<template>
  <!-- direction 显式声明：AppHeader 是包装组件，容器探测不到内部 el-header，
       不加会被当作横向布局，页头挤成左侧窄块 -->
  <el-container class="page" direction="vertical">
    <AppHeader />
    <el-main class="main">
      <!-- 页面头部（Cowboy 模式，DESIGN.md）：小眉题 + 大标题。按用户反馈放进
           el-main 滚动区，与 tab 内容一起下滑；固定在滚动区外会和下方卡片形成一条
           不随滚动的横带，割裂感强（ADR 0011 后续修订）。左右间距交给 el-main
           的 padding，避免叠加 -->
      <div class="page-head rise-in admin-head">
        <div class="overline">Admin Console</div>
        <h1 class="headline">管理后台</h1>
      </div>
      <!-- 管理后台各功能一栏一票：后续工单在此追加 tab-pane + 面板组件即可 -->
      <el-tabs v-model="activeTab" class="admin-tabs">
        <el-tab-pane label="运营统计" name="overview" lazy>
          <OverviewPanel ref="overviewRef" />
        </el-tab-pane>
        <el-tab-pane label="车辆监控" name="monitor" lazy>
          <MonitorPanel />
        </el-tab-pane>
        <el-tab-pane label="用户/车辆统计" name="stats" lazy>
          <StatsPanel />
        </el-tab-pane>
        <el-tab-pane label="进行中订单" name="ongoing" lazy>
          <OngoingOrdersPanel />
        </el-tab-pane>
        <el-tab-pane label="故障处理" name="faults" lazy>
          <FaultPanel @handled="onDataChanged" />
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
  /* 已移入 el-main 滚动区：左右间距交给 el-main 的 padding，自身只留上下留白；
     不再是 el-container 的直接 flex 子项，无需 flex-shrink */
  padding: 16px 0 8px;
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
