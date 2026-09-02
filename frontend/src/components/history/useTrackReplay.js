// 回放弹窗打开状态与详情拉取（ProfileView 骑行记录 / BikeOrderHistoryDialog
// 车辆历史共用）：列表不含轨迹，打开时按订单 id 取详情（含 track 与起终点）。
import { ref } from 'vue'

import { historyApi } from '../../api/history'

export function useTrackReplay() {
  const replayVisible = ref(false)
  const replayOrder = ref(null)

  async function openReplay(row) {
    const { data } = await historyApi.orderDetail(row.order_id)
    replayOrder.value = data
    replayVisible.value = true
  }

  return { replayVisible, replayOrder, openReplay }
}
