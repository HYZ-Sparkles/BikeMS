# 11：运营总览 + 每日订单统计 + 热力图

Status: ready-for-human

**要建什么：** 管理后台统计分析第一批：运营总览卡片（用户总数、车辆总数及四状态分布、今日订单数、累计订单数、累计充值总额与消费总额、待处理报修数——依赖对应统计视图）；每日订单统计（按日聚合的订单量与收入双指标图表，日期范围可选，ECharts）；骑行热力图（起点/终点可切换、日期范围筛选，基于历史订单数据，高德热力图渲染）。

**被谁阻塞：** 02（充值消费总额口径）、03（历史订单数据）。

- [ ] 总览卡片各项数字与库中数据一致（含导入的历史订单与用户）
- [ ] 每日订单统计图表双指标正确，日期范围筛选生效
- [ ] 热力图起点/终点切换与日期筛选正确，基于历史订单渲染
- [ ] 三个统计的数字正确性有查库/API 测试

## Comments

- 2026-09-01 实现 + 集成验证完成（与工单 05/13 并行一波）。后端：`schema.sql` 立 faults 表（工单 08 前置，fault_type 四类、status 待处理/已处理、user_id SET NULL 保留历史）+ `Fault` 模型；`views.sql` 增 `v_bike_status_summary`（零值态由 API 层补 0，避免与 CHECK 约束形成双份枚举）与 `v_daily_stats`（订单量按 start_time 日、收入按 type=1 流水日，FULL JOIN 补零）；`procedures.sql` 增 `heatmap_data`（起/终点切换、百米格聚合、日期范围）；接口 `/stats/overview`（「今日」边界 Python 侧 naive UTC 算好传参，杜绝 DB +08 时区漂移）、`/stats/daily`、`/stats/heatmap`（管理员专属）。前端：OverviewPanel（总览卡片行含车辆四态副文本、ECharts 柱线双轴图 + daterange、高德 HeatMap 起点/终点切换 + 日期筛选）。验收 4 条全部有测试（test_stats_api.py 9 项）；另在 init_db 全量导入（102355 单/79060 车/16888 用户）上对账通过。
- 2026-09-01 双轴 code-review 修复：测试 `_make_admin`/`_insert_bike` 下沉 `tests/helpers.py` 三文件共用（本工单测试改用共享版，语义不变）。全量 75 passed。
