<template>
  <!-- 只缓存地图骑行页（ADR 0010）：地图实例与进行中面板切走不销毁、定时器
       不停表；其余页面不缓存，进入即拉最新数据。include 按 <script setup>
       SFC 的文件名推断匹配（RideView.vue → 'RideView'） -->
  <router-view v-slot="{ Component }">
    <keep-alive :include="['RideView']">
      <component :is="Component" />
    </keep-alive>
  </router-view>
</template>
