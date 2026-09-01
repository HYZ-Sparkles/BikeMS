import request from './request'

// 统计分析接口（工单 11）：运营总览 / 每日订单统计 / 骑行热力图（仅管理员）
export const statsApi = {
  // 总览卡片：用户/车辆（含四态分布）/今日与累计订单/充值消费总额/待处理报修
  overview() {
    return request.get('/stats/overview')
  },
  // 每日订单统计：{ start_date, end_date } 可选（YYYY-MM-DD，含两端）
  daily(params) {
    return request.get('/stats/daily', { params })
  },
  // 骑行热力图：{ kind: 'start' | 'end', start_date?, end_date? }，基于订单起终点坐标
  heatmap(params) {
    return request.get('/stats/heatmap', { params })
  },
}
