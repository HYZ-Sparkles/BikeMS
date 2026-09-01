import request from './request'

// 用户接口（工单 02）：余额充值 / 我的交易流水（仅普通用户使用）
export const usersApi = {
  recharge(data) {
    return request.post('/users/me/recharge', data)
  },
  myTransactions(params) {
    return request.get('/users/me/transactions', { params })
  },
}
