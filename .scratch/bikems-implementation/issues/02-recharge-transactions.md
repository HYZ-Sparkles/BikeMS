# 02：充值与交易流水

Status: ready-for-human

**要建什么：** 用户能给自己充值并完整追溯资金变动。充值存储过程（任意正金额、模拟支付、即时到账并记一笔充值流水）；「我的流水」接口（按时间倒序分页、日期区间与类型筛选、充值为正消费为负、消费流水预留关联订单）；用户管理界面新增充值弹窗与交易流水列表（含筛选与分页）。

**被谁阻塞：** 01（骨架与认证）。

- [x] 充值任意正金额后余额立即增加并生成类型为充值的流水；非正金额被拒绝
- [x] 余额 CHECK ≥ 0 约束生效，负余额无法入库
- [x] 流水按时间倒序分页，日期区间与类型筛选结果正确
- [x] 上述行为均有 API 测试

## Comments

- 2026-09-01 实现 + 双轴 code-review 修复完成。后端：`sql/procedures.sql` 存储过程 recharge（非正金额拒绝、入账 + 记 type=0 正金额流水，时间应用层 naive UTC）；`POST /users/me/recharge`（422 非正/超两位小数、400 余额溢出量程）；`GET /users/me/transactions`（时间倒序 + id 兜底排序、page/page_size/type/start_date/end_date，日期按 naive UTC 含当天）。前端：充值弹窗 + 交易流水卡片（筛选/分页/金额正绿负红），仅普通用户可见。审查追加：transactions 符号 CHECK（充值恒正、消费零或负——0 元消费留给免费窗口结算）及对应直插拒绝测试。验收 4 条全部有 API 测试（test_users_api.py 12 项）；全量 19 passed；前端 build 通过。
