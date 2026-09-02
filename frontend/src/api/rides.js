import request from './request'

// 车辆与骑行接口（工单 05/06）：附近检索 / 车辆详情 / 开锁 / 进行中订单 /
// 轨迹上报 / 关锁结算 / 异常订单列表与主动结算
export const ridesApi = {
  // 附近车辆检索：仅正常车，按距离升序最多 50 辆（半径后端钳制 100~5000 米）
  nearby(x, y, radiusM = 1000) {
    return request.get('/bikes/nearby', { params: { x, y, radius_m: radiusM } })
  },
  // 车辆详情（状态 / 位置 / 总骑行次数 / 最后维护时间 / 录入时间）
  detail(bikeId) {
    return request.get(`/bikes/${bikeId}`)
  },
  // 开锁（开始骑行）：失败时拦截器统一弹出后端具体原因
  unlock(bikeId, x, y) {
    return request.post('/orders/unlock', { bike_id: bikeId, x, y })
  },
  // 当前用户进行中订单；无进行中订单时 data 为 null。
  // cfg 可传 { silent: true }：订单看护轮询用，失败不弹错（工单 07）
  currentOrder(cfg) {
    return request.get('/orders/me/current', cfg)
  },
  // 最近一单（任意状态；含结算结果 fee/balance/status）——订单被系统结束
  // （watchdog 自动锁车 / 管理员强制结束）后骑行面板拉取结算结果用（工单 07）
  lastOrder(cfg) {
    return request.get('/orders/me/last', cfg)
  },
  // 骑行中轨迹单点上报（返回 { points, appended }）。silent：瞬时失败由下个
  // 周期自愈；订单被系统结束的 409 由订单看护轮询收口，不弹误导报错
  reportTrack(orderId, x, y) {
    return request.post(`/orders/${orderId}/track`, { x, y }, { silent: true })
  },
  // 手动关锁（提交终点位置，可附带故障报修，工单 08）：返回
  // { order_id, status, fee, balance, distance, fault_id }；
  // status 2 = 余额不足转异常待支付（fee 为欠费金额，ADR 0004）；
  // fault_id 非空 = 报修已随关锁提交（车辆转故障、信用分 +5 上限 200）
  lock(orderId, x, y, fault) {
    return request.post(`/orders/${orderId}/lock`, { x, y, fault })
  },
  // 未结清异常订单列表（横幅数据源；fee 按当前刻度实时重算）
  abnormalOrders() {
    return request.get('/orders/me/abnormal')
  },
  // 主动结算异常订单（充值后；余额仍不足时后端 400 具体原因）
  settle(orderId) {
    return request.post(`/orders/${orderId}/settle`)
  },
}
