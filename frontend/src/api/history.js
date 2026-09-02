import request from './request'

// 骑行记录与轨迹回放接口（工单 09）：我的骑行记录 / 订单详情（轨迹数据源）/
// 管理端车辆骑行历史（仅管理员）
export const historyApi = {
  // 我的骑行记录：start_date/end_date（YYYY-MM-DD，按 naive UTC 含 end_date 当天）、
  // page/page_size；固定按开始时间倒序
  myHistory(params) {
    return request.get('/orders/me/history', { params })
  },
  // 订单详情：含 track 轨迹（[[x, y, "ts"], ...]）与起终点坐标；本人或管理员可看
  // （无轨迹的历史导入订单，回放时按起终点连线展示，ADR 0003）
  orderDetail(orderId) {
    return request.get(`/orders/${orderId}`)
  },
  // 车辆骑行历史（管理员）：谁在何时骑过；has_track 区分回放样式，不含轨迹本体
  bikeOrders(bikeId, params) {
    return request.get(`/admin/bikes/${bikeId}/orders`, { params })
  },
}
