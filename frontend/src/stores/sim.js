import { defineStore } from 'pinia'

import { simApi } from '../api/sim'

// 全局模拟模式状态（工单 04，ADR 0008）：AppHeader 轮询写入、任意界面读取；
// toggle 供地图骑行界面的「模拟模式」按钮复用（工单 05+）
export const useSimStore = defineStore('sim', {
  state: () => ({
    simMode: false,
    // 当前生效的四项时间刻度（秒）：骑行面板本地费用估算读取（工单 05 起随
    // 轮询刷新）；默认值与 seed.sql 的 normal 刻度一致，首查成功前先兜底
    scales: {
      free_duration: 60,
      billing_unit: 900,
      stationary_timeout: 600,
      watchdog_interval: 60,
    },
    loaded: false, // 首次查询完成前不渲染标识，避免误闪
  }),
  actions: {
    async refresh() {
      // 轮询失败静默保留上次已知状态（请求层已 silent 不弹错），后端恢复后自愈
      try {
        const { data } = await simApi.status()
        this.simMode = data.sim_mode
        this.scales = data.scales
        this.loaded = true
      } catch {
        /* 轮询失败：保留上次状态 */
      }
    },
    async toggle() {
      const { data } = await simApi.toggle()
      this.simMode = data.sim_mode
      this.scales = data.scales
      this.loaded = true
      return data
    },
  },
})
