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
  // 待处理报修列表（工单 08；行含详情弹窗所需全部字段），固定按提交时间升序
  pendingFaults() {
    return request.get('/admin/faults')
  },
  // 处理报修：action 'repair' 修复（车辆恢复正常+更新维护时间）/'scrap' 报废；
  // 返回 { fault_id, bike_id, action, bike_status, handled_time }
  handleFault(faultId, action) {
    return request.post(`/admin/faults/${faultId}/handle`, { action })
  },
  // 车辆监控点位（工单 12）：[{ bike_id, status, x, y }]，位置口径由后端给出
  // （骑行中=轨迹尾点、其余状态=关锁定格的最近一次骑行终点）。
  // 初次全量拉取 7.9 万行，失败要显式提示，不走 silent
  monitorBikes() {
    return request.get('/admin/bikes/monitor')
  },
  // 同接口的静默变体：?status=1 骑行轮询 / 定期全量兜底刷新共用
  // （silent：失败不弹错按轮询频率刷屏，调用方保留上次数据自愈）
  monitorBikesSilent(params) {
    return request.get('/admin/bikes/monitor', { params, silent: true })
  },
}
