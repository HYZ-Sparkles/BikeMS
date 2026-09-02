import request from './request'

// 用户接口（工单 02）：余额充值 / 我的交易流水（仅普通用户使用）；
// 我的报修记录（工单 08，信用分加分的追溯依据）
export const usersApi = {
  recharge(data) {
    return request.post('/users/me/recharge', data)
  },
  myTransactions(params) {
    return request.get('/users/me/transactions', { params })
  },
  // 我的报修记录（车辆 / 故障类型 / 描述 / 提交时间 / 处理状态；量小不分页）
  myFaults() {
    return request.get('/users/me/faults')
  },
}
