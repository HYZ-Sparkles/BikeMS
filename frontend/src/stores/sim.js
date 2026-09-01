import { defineStore } from 'pinia'

import { simApi } from '../api/sim'

// 全局模拟模式状态（工单 04，ADR 0008）：AppHeader 轮询写入、任意界面读取；
// toggle 供地图骑行界面的「模拟模式」按钮复用（工单 05+）
export const useSimStore = defineStore('sim', {
  state: () => ({
    simMode: false,
    loaded: false, // 首次查询完成前不渲染标识，避免误闪
  }),
  actions: {
    async refresh() {
      // 轮询失败静默保留上次已知状态（请求层已 silent 不弹错），后端恢复后自愈
      try {
        const { data } = await simApi.status()
        this.simMode = data.sim_mode
        this.loaded = true
      } catch {
        /* 轮询失败：保留上次状态 */
      }
    },
    async toggle() {
      const { data } = await simApi.toggle()
      this.simMode = data.sim_mode
      this.loaded = true
      return data
    },
  },
})
