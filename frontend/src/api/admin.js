import request from './request'

// 管理后台接口（工单 13）：用户骑行统计 / 车辆使用频率 / 任意用户流水查询（仅管理员）
export const adminApi = {
  // 用户骑行统计：order_by（total_rides/total_duration/total_distance/total_spent）、
  // order（asc/desc）、username（模糊搜索）、page/page_size
  userRideStats(params) {
    return request.get('/admin/stats/users', { params })
  },
  // 车辆使用频率：status（0/1/2/3，缺省全部）、page/page_size；固定按总次数降序
  bikeStats(params) {
    return request.get('/admin/stats/bikes', { params })
  },
  // 任意用户流水（对账）：type/start_date/end_date/page/page_size
  userTransactions(userId, params) {
    return request.get(`/admin/users/${userId}/transactions`, { params })
  },
  // 进行中订单列表（工单 07；轮询接口，silent：失败不弹错保留上次数据）
  ongoingOrders() {
    return request.get('/admin/orders/ongoing', { silent: true })
  },
  // 强制结束进行中订单（与自动锁车同一结算路径）：返回结算结果
  // { order_id, status, fee, balance, distance }
  forceEndOrder(orderId) {
    return request.post(`/admin/orders/${orderId}/force-end`)
  },
}
