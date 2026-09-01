import request from './request'

// 模拟模式接口（工单 04）：全局模式状态查询 / 一键翻转（任意登录用户，全局生效，ADR 0008）
export const simApi = {
  // 状态查询是顶部轮询接口，silent：失败不弹错、由 store 保留上次状态自愈
  status() {
    return request.get('/sim/status', { silent: true })
  },
  toggle() {
    return request.post('/sim/toggle')
  },
}
