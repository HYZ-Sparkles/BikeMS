# 08：故障报修与信用分

Status: ready-for-human

**要建什么：** 用户报修有奖励、管理员处理有闭环。关锁流程中可勾选「车辆故障」发起报修：选择故障类型（刹车/轮胎/车锁/其他）并可补充文字描述；提交后记 faults、车辆立即转故障（不再出现在附近检索）、报修人信用分 +5（上限 200）；配合免费窗口实现「开锁即发现故障，即时关锁报修零费用」。用户管理界面「我的报修记录」（车辆、故障类型、描述、提交时间、处理状态）；管理后台待处理故障列表 + 报修详情（类型与描述、报修人、时间、车辆信息）+ 两个处理出口：修复（车辆恢复正常、记录处理时间并更新最后维护时间）或报废（车辆转报废），两出口均将报修标记已处理。

**被谁阻塞：** 06（关锁流程中发起）。

- [x] 报修后车辆立即转故障且不再出现在附近检索；报修人信用分 +5、触及上限 200 不再加
- [x] 免费窗口内关锁并报修不产生任何费用
- [x] 修复出口：车辆恢复正常、最后维护时间更新、报修已处理；报废出口：车辆报废、历史订单保留、不进检索与监控默认视图
- [x] 我的报修记录完整可查，与信用分加分一一对应（追溯依据）

## Comments

- 2026-09-02 实现（工单 08 → ready-for-agent → 完成转 ready-for-human）：
  - SQL：`trg_faults_after_insert`（报修后车辆转故障 + 报修人信用分 LEAST(+5, 200)，ADR 0001/0002）、`trg_faults_after_handle`（报修关单时若车辆仍处故障态则恢复正常并更新 last_maintenance；报废出口先处置车辆为 3，触发器看到非故障态跳过——两出口共用「关单」一个动作）、过程 `handle_fault(fault_id, action, ts)`（repair/scrap，行锁 + P0001 中文原因）、视图 `v_pending_faults`（待处理列表联报修人与车辆信息）。
  - 后端：`POST /orders/{id}/lock` 可带 `fault{fault_type, description}`（fault_type 0 刹车/1 轮胎/2 车锁/3 其他，沿用既有 0 基枚举），与结算同一事务（execute_end_ride 内插入），响应新增 `fault_id`；`GET /users/me/faults` 我的报修记录（倒序不分页）；`GET /admin/faults` 待处理列表 + `POST /admin/faults/{id}/handle` 处理出口（404/409 预检 + 过程并发兜底）。
  - 前端：RideView 结束骑行改经弹窗（勾选故障 → 类型必选 + 描述 ≤500 字，成功提示报修号与信用分 +5）；ProfileView 报修记录卡；AdminView 新增「故障处理」tab（FaultPanel：列表 + 详情弹窗 + 修复/报废出口，处理成功弹窗与列表同步收口）；枚举文案进 utils/format.js。
  - 测试：tests/test_faults_api.py 10 例（加分与上限、免费窗口零费用、超窗口照常计费、字段校验 422、我的报修记录隔离与一一对应、管理端列表权限、修复/报废闭环、预检），全套 118 例无回归；另做浏览器 GUI 全流程验证（关锁报修 → 我的报修记录 → 管理端修复/报废，截图在 gui-test-screenshots/）。
  - 备注：fault_type 沿用 schema 既定 0 基枚举（0 刹车/1 轮胎/2 车锁/3 其他），README 表设计里写的是 1~4——与 transactions.type 同属历史文档偏差，建议用户自行套用 README 修改建议时统一口径。
  - 备忘（转工单 12）：验收第 3 条「报废车不进监控默认视图」的监控侧过滤随监控地图落地；附近检索侧（status=0 才可见）已在本工单闭环并测试。
  - code-review 双轴（Standards/Spec）审查后修复：triggers.sql 头部铁律措辞改为「触发器只转抄行上应用层时刻」（fn_faults_after_handle 写 last_maintenance 与原「只读不写时间」字面冲突，本意未破）；P0001→400 翻译抽公共接缝 orders.raise_pg_business_error（unlock/execute_end_ride/admin handle_fault 三处共用，admin 不再导入私有 _pg_message）；关锁报修成功提示与弹窗 hint 补「触顶不再加」语义（避免已达上限 200 时文案与事实不符）。
