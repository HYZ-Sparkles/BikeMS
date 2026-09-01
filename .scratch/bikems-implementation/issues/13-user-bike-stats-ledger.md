# 13：用户/车辆统计与流水查询

Status: ready-for-human

**要建什么：** 管理后台表格类分析：用户骑行统计（用户维度的总次数、总时长、总距离、总消费列表，支持排序与按用户名搜索，依赖统计视图）；车辆使用频率分析（按总骑行次数排序的车辆列表，含状态与最后维护时间，支持按状态筛选，用于识别高频车与低频僵尸车）；用户流水查询（管理员查看任意用户的完整流水明细，用于对账与处理争议）。

**被谁阻塞：** 02（流水数据与接口）、03（历史订单与派生用户）。

- [ ] 用户骑行统计四项指标数字正确，排序与用户名搜索可用
- [ ] 车辆使用频率按总骑行次数排序，状态筛选生效，含最后维护时间
- [ ] 管理员可查任意用户完整流水；普通用户无法访问他人流水
- [ ] 统计数字与导入的历史数据一致（查库验证）

## Comments

- 2026-09-01 实现 + 集成验证完成（与工单 05/11 并行一波）。后端：`views.sql` 增 `v_user_ride_stats`（口径：总次数=全部订单、总时长=有结束时间订单之和——进行中不计避免跳数、总距离=distance 和、总消费=type=1 流水绝对值和；无订单用户 LEFT JOIN 兜 0 不丢行）；车辆使用频率直接查 bikes 表（表即口径，不建冗余视图）；接口 `/admin/stats/users`（排序枚举经白名单映射进 SQL、接口名 total_duration ↔ 视图列 total_duration_sec、用户名 ILIKE 通配符转义）、`/admin/stats/bikes`（total_rides 降序 + 状态筛选）、`/admin/users/{id}/transactions`（口径照搬我的流水，404 用户不存在）。前端：StatsPanel 三子页签（用户骑行统计表头点击排序 + 搜索；车辆使用频率状态筛选；用户流水远程搜索选人后查全量流水，金额正绿负红）。验收 4 条全部有测试（test_admin_api.py 15 项）；init_db 全量导入数据上 top 用户/车辆与 SQL 直查一致。
- 2026-09-01 双轴 code-review 修复：与「我的流水」重复的分页查询抽成 `users.paginate_transactions` 共用（admin 对账与用户自查同一口径单一实现）；测试 `_make_admin`/`_insert_bike` 下沉 `tests/helpers.py`（make_admin/insert_bike）三文件共用；前端 formatTime/BIKE_STATUS_META/TX_TYPE_META 等展示口径下沉 `utils/format.js`（ProfileView/StatsPanel/RideView 共用）。全量 75 passed。
