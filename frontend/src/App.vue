<template>
  <!-- 只缓存地图骑行页（ADR 0010）：地图实例与进行中面板切走不销毁、定时器
       不停表；其余页面不缓存，进入即拉最新数据。include 按 <script setup>
       SFC 的文件名推断匹配（RideView.vue → 'RideView'） -->
  <!-- 路由切换统一走 page 过渡（交叉淡化 + 轻微位移，global.css）；transition 需
       单根组件，四个路由视图均为单根；transition 包在 keep-alive 外层。
       不用 mode="out-in"：out-in 推迟进场 vnode 的插入，与 keep-alive 首次挂载
       缓存实例组合时会出现进场丢失、页面空白（实测 3.5.42），交叉淡化无此问题，
       离场页由 .page-leave-active 绝对定位避免布局跳动 -->
  <router-view v-slot="{ Component }">
    <transition name="page">
      <keep-alive :include="['RideView']">
        <component :is="Component" />
      </keep-alive>
    </transition>
  </router-view>
</template>
