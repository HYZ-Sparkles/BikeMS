# 06：关锁结算与异常订单

Status: ready-for-human

**要建什么：** 骑行能干净收尾并正确处理欠费。结算存储过程：时长按 get_config 当前刻度计算，免费窗口内零费用，否则从开锁起全程每计费单位 1 元向上取整、保留两位小数；关锁提交终点位置 → 车辆定格为终点并恢复正常、total_rides +1、orders.distance 结算写入；余额足够自动扣款、记消费流水（关联订单）、订单已完成；不足则订单转异常挂起、不扣款、车辆即时释放；同一过程带 auto 标记（供自动锁车与强制结束复用）。前端：关锁结果反馈、余额不足引导充值、地图骑行界面异常订单横幅 + 充值后主动结算入口。

**被谁阻塞：** 02（扣款与流水）、04（结算读时间刻度）、05（骑行生命周期）。

- [x] 免费窗口内关锁零费用；跨档计费在正常与演示两种刻度下均正确
- [x] 结算写入 orders.distance、车辆位置定格与状态恢复、total_rides +1、消费流水金额正确且关联订单
- [x] 余额不足关锁：订单转异常、无扣款、车辆可被他人开锁、该用户再开锁被拒且原因正确
- [x] 充值后在地图骑行界面主动结算异常订单：扣款、记流水、订单转已完成
- [x] 结算过程支持 auto 标记（同一路径可被程序化调用）

## Comments

- 2026-09-02 实现 + 测试完成。后端：`procedures.sql` 增 `calc_ride_fee`（计费规则唯一事实源：≤ 免费时长 0 元，否则全程 CEIL(时长/单位)×1 元；刻度经 get_config 随模式生效）、`geo_distance_m`（与 initdb 同口径 haversine）与 `end_ride`（同一过程四入口：手动关锁 auto=FALSE 提交终点 / auto=TRUE 定格轨迹尾点（无轨迹回退起点，供工单 07 自动锁车与强制结束复用）/ status=2 结清分支（忽略位置参数、按已记录终点重算费用）；行锁 FOR UPDATE 串行化并发结算；扣款用 guarded UPDATE 原子判定；distance = 起点→轨迹点→终点折线长度；欠费同样释放车辆 + total_rides+1；免费窗口记 0 元消费流水（schema 符号约束既定口径））。接口 `POST /orders/{id}/lock`、`GET /orders/me/abnormal`（欠费按当前刻度实时重算，演示切换后金额随之变化）、`POST /orders/{id}/settle`，均 404/403/409 预检 + P0001→400 原文。前端：RidePanel「结束骑行」按钮（emit 给 RideView）；RideView 关锁终点=定位优先回退轨迹尾点/起点（与 auto 同口径）、结果反馈（成功/免费提示；余额不足 MessageBox 引导充值）、边栏顶部常驻异常订单横幅（欠费金额 + 立即结算/去充值）。测试 `test_settlement_api.py` 16 项：计费边界（正常 60/900 与演示 5/30 双刻度，恰免费/恰满档/多 1 秒跳档）、折线距离、欠费全流程（挂起→他人可开锁→再开锁被拒→充值→结清→恢复骑行资格）、auto 三态、预检与登录态；全量 91 passed、前端 build 通过。
- 2026-09-02 双轴 code-review 修复：`end_ride` 补 `p_end_time IS NULL` 防御（GREATEST(NULL,0)=0 会把缺失时刻当 0 秒免费结单，威胁工单 07 程序化调用方）+ 对应测试；测试余额直改重复下沉 `_set_balance` 共用；backend README 两处文档漂移修正（schemas 命名补 `XxxResponse`、测试基座补「无 HTTP 入口的存储过程接缝允许直连验证」例外口径）。Spec 轴确认五条验收全覆盖、无范围蔓延；Standards 轴其余发现（end_ride 两分支 guarded-UPDATE 同形、测试独立 haversine）按判断题保留不动的理由已在审查报告记录。
