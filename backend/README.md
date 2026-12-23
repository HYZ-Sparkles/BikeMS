# 后端概要介绍

FastAPI + SQLModel + asyncpg + PostgreSQL，uv 管理，Python 3.13，src 布局（`src/bikems/`）。业务规则尽量落在数据库层（触发器/存储过程/视图，随工单逐步落地）。

## 模块一览

| 模块 | 职责 |
|---|---|
| `bikems/config.py` | pydantic-settings 读仓库根 `.env`（CWD 下 `.env` 可覆盖） |
| `bikems/database.py` | 异步引擎（NullPool）+ Session 工厂 + `get_db` 依赖 |
| `bikems/core.py` | bcrypt 哈希、JWT（iat 浮点时间戳 + exp 24h）、`get_current_user`（校验 iat ≥ pwd_changed_at，改密即吊销全部登录态，ADR 0007）、`require_admin` |
| `bikems/models.py` | SQLModel 表模型，对应 `sql/schema.sql`（随工单充实） |
| `bikems/schemas.py` | Pydantic 请求/响应模型（金额 Decimal 经 JSON 序列化为字符串，前端直接展示） |
| `bikems/routers/` | 业务路由，`__init__.py` 聚合挂载到 `/api/v1` |
| `bikems/timeutil.py` | **全库时间约定：naive UTC**（DB 服务器时区为 +08，落库时间必须由应用层写入，禁止依赖 DB `now()`） |
| `bikems/watchdog.py` | 自动锁车后台任务（工单 07）：lifespan 挂载，扫描间隔经 `get_config` 每秒重读（模式切换 1 秒内生效）；静止判定 = 累计锚点位移 ≥30 米重新起算（`last_movement_time` 供管理端列表共用），超时调 `end_ride(auto=TRUE)` |
| `bikems/sql_scripts.py` | SQL 脚本装载：schema → seed → 触发器 → 存储过程 → 视图按序执行，缺文件跳过（init_db 与测试基座共用；`seed_sql()` 供每测复位配置） |
| `bikems/initdb.py` | 一键重建 + 摩拜采样历史导入（清洗、派生 users/bikes、序列推进；工单 03） |
| `sql/schema.sql` | 表结构（幂等 DROP+CREATE，随工单充实；11：faults 立表——业务流与触发器在工单 08） |
| `sql/seed.sql` | 配置种子（幂等 upsert）：app_config 四项时间刻度 + app_state 复位正常模式 |
| `sql/triggers.sql` | 触发器（随工单充实；05：开锁五项校验 `trg_orders_before_insert`，任一不过给具体中文原因，并发竞态由唯一部分索引兜底；08：报修后 `trg_faults_after_insert` 车辆转故障+报修人信用分 +5 上限 200、处理关单后 `trg_faults_after_handle` 把仍处故障的车辆恢复正常并更新最后维护时间——报废出口车辆已先被处置故跳过） |
| `sql/procedures.sql` | 存储过程/函数（随工单充实；02：充值 recharge；04：`get_config(key)` 按模式解析刻度生效值，缺行回退内置 normal 默认；05：`nearby_bikes` 附近检索 + `start_ride` 开锁；06：`calc_ride_fee` 计费规则唯一事实源 + `end_ride` 结算（手动关锁/auto/异常结清同一过程）+ `geo_distance_m` 球面距离；08：`handle_fault` 报修处理闭环（repair 修复 / scrap 报废，两出口都关单记处理时刻）；11：`heatmap_data` 热力图百米格聚合） |
| `sql/views.sql` | 统计视图（随工单充实；11：`v_bike_status_summary` / `v_daily_stats`；13：`v_user_ride_stats`；08：`v_pending_faults` 待处理故障列表（联报修人/车辆信息）；车辆使用频率直接查 bikes 表不建视图） |
| `scripts/` | 运维脚本（`init_db.py` 一键重建+导入+管理员；`register_admin.py` 单独注册/重置管理员） |

## 已实现接口（工单 01/02/04/05/06/07/08/09/11/12/13）

- `POST /api/v1/auth/register` 注册（用户名 3~20 全局唯一、密码 ≥6；仅普通用户；重复 409）
- `POST /api/v1/auth/login` 登录（JWT 24h，更新 last_login）
- `GET /api/v1/auth/profile` 当前用户信息（个人信息卡数据源）
- `POST /api/v1/auth/change-password` 修改密码（204；成功后全部既有登录态失效）
- `POST /api/v1/users/me/recharge` 充值（存储过程 recharge：入账 + 记 type=0 流水；非正/超两位小数 422、溢出量程 400）
- `GET /api/v1/users/me/transactions` 我的流水（时间倒序分页；`page`/`page_size`/`type`/`start_date`/`end_date` 筛选，日期按 naive UTC 含当天）
- `GET /api/v1/users/me/faults` 我的报修记录（工单 08：车辆/故障类型/描述/提交时间/处理状态，提交时间倒序不分页——报修记录即信用分加分流水，ADR 0001）
- `GET /api/v1/sim/status` 模拟模式状态（`{sim_mode, scales:{free_duration,billing_unit,stationary_timeout,watchdog_interval}}`；前端顶部轮询数据源）
- `POST /api/v1/sim/toggle` 翻转全局模拟模式（任意登录用户可切、全局生效，ADR 0008 演示专用设计；返回翻转后状态）
- `GET /api/v1/bikes/nearby?x&y&radius_m` 附近检索（半径默认 1000 米、越界钳制 100~5000；仅正常车辆、haversine 距离升序、上限 50）
- `GET /api/v1/bikes/{bike_id}` 车辆详情（状态/位置/总骑行次数/最后维护时间/录入时间；404 不存在）
- `POST /api/v1/orders/unlock` 开锁（CALL start_ride：订单进行中 + 车辆骑行中；触发器五项校验 P0001→400 原因原文；并发重复 23505→409 按约束名给文案）
- `GET /api/v1/orders/me/current` 当前用户进行中订单（重进恢复数据源；无则 null）
- `POST /api/v1/orders/{order_id}/track` 轨迹单点上报（JSONB 追加 `[x, y, ts]` 三元组、服务端 naive UTC、单订单 2000 点上限静默停止；404/403/409）
- `POST /api/v1/orders/{order_id}/lock` 手动关锁（提交终点位置，可附带故障报修 → `end_ride` auto=FALSE：计费 `calc_ride_fee` 按当前刻度、余额足够扣款+记消费流水+订单已完成，不足转异常待支付不扣款、车辆即时释放定格终点；免费窗口产生 0 元流水；404/403/409 预检，P0001→400 原文。工单 08：body 可带 `fault{fault_type, description}`——与结算同一事务插 faults，报修触发器把车辆转故障并给报修人信用分 +5（上限 200），响应含 `fault_id`）
- `GET /api/v1/orders/me/abnormal` 我的未结清异常订单（横幅数据源；欠费 `calc_ride_fee(start,end)` 按当前刻度实时重算）
- `POST /api/v1/orders/{order_id}/settle` 主动结算异常订单（充值后复用 `end_ride` status=2 分支：扣款+记流水+转已完成；余额仍不足 400 具体原因）
- `GET /api/v1/orders/me/last` 最近一单（任意状态；工单 07——订单被系统结束后骑行面板拉结算结果：fee 已完成=实付流水、异常=按当前刻度重算、进行中 null；无订单 null）
- `GET /api/v1/orders/me/history` 我的骑行记录（工单 09：start_time 倒序分页 + 日期筛选 naive UTC 含当天；fee 口径同上）
- `GET /api/v1/orders/{order_id}` 订单详情含 track 与起终点（工单 09 回放数据源；本人或管理员，404/403；track 单订单最多 2000 点故不进列表）
- `POST /api/v1/admin/orders/{order_id}/force-end` 强制结束进行中订单（工单 07：走与自动锁车相同的 `end_ride auto=TRUE` 路径；404/409 预检）
- `GET /api/v1/admin/orders/ongoing` 进行中订单列表（工单 07：用户/车辆/开始时间/最后位移时间——与 watchdog 同一静止判定口径）
- `GET /api/v1/admin/bikes/{bike_id}/orders` 车辆骑行历史（工单 09：仅管理员；行含 username 与 has_track，倒序分页；车辆不存在 404）
- `GET /api/v1/admin/bikes/monitor?status=` 车辆监控点位（工单 12：仅管理员；`[{bike_id, status, x, y}]` 四列精简——全量 7.9 万行进响应。位置口径：骑行中（status=1）=进行中订单轨迹尾点（未上报回退订单起点，再回退定格位置兜底），其余状态=bikes.current_x/current_y（最近一次骑行终点）；`?status=1` 供前端轮询只拉骑行中的极少量行；一条 SQL LEFT JOIN LATERAL，LATERAL 内带 b.status=1 谓词使非骑行车零订单扫描。状态越界 422；未登录 401 / 普通用户 403）
- `GET /api/v1/stats/overview` 运营总览（管理员；用户数、车辆四态分布、今日/累计订单、充值与消费总额、待处理报修）
- `GET /api/v1/stats/daily?start_date&end_date` 每日订单统计（管理员；按日订单量 + 收入双指标，读 v_daily_stats，收入=消费流水口径）
- `GET /api/v1/stats/heatmap?kind=start|end&start_date&end_date` 骑行热力图（管理员；起/终点切换，百米格聚合 weight，日期可选）
- `GET /api/v1/admin/stats/users` 用户骑行统计（管理员；总次数/总时长/总距离/总消费，排序白名单枚举 + 用户名模糊搜索 + 分页，读 v_user_ride_stats）
- `GET /api/v1/admin/stats/bikes` 车辆使用频率（管理员；total_rides 降序 + 状态筛选 + 分页，直接查 bikes 表）
- `GET /api/v1/admin/users/{user_id}/transactions` 任意用户流水对账（管理员；筛选口径同「我的流水」；404 用户不存在）
- `GET /api/v1/admin/faults` 待处理报修列表（工单 08：管理员；读 v_pending_faults——车辆/车辆状态/报修人/故障类型/描述/提交时间一视齐全，提交时间升序；详情弹窗直接用行数据）
- `POST /api/v1/admin/faults/{fault_id}/handle` 处理报修（工单 08：管理员；body `{action: repair|scrap}` → CALL handle_fault：修复=车辆恢复正常+last_maintenance=处理时刻（触发器）、报废=车辆转报废不动维护时间，历史订单保留；两出口都关单记处理时刻并出队；404/409 预检，P0001→400 并发兜底）
- `GET /health` 健康检查

## 测试基座

- **单一接缝：HTTP API**（FastAPI TestClient + 真实 PostgreSQL）。只测响应与可观察的库状态（导入回归允许直接查库）。唯一例外：尚无 HTTP 入口的存储过程程序化接缝允许直连 `SELECT`/`CALL` 验证契约（如工单 06 `end_ride` 的 `auto=TRUE`，供工单 07 watchdog/强制结束复用），接入 HTTP 后应回归 HTTP 断言。
- 隔离：session 开始经 `sql_scripts.apply_all` 按序执行 `sql/` 脚本（schema → seed → 触发器 → 存储过程 → 视图，缺文件跳过）幂等重建；每个测试前 `TRUNCATE ... RESTART IDENTITY CASCADE` 业务表 + 重放 `seed.sql` 复位配置（app_config/app_state 是配置不是业务数据，不 TRUNCATE）。共享测试辅助在 `tests/helpers.py`（注册/登录/请求头/直连查库 `db_execute`/`db_fetch`/`db_fetchval`）。
- ⚠️ 测试会清空 `DATABASE_URL` 指向库的业务表。要专用测试库：`DATABASE_URL=postgresql+asyncpg://... uv run pytest`（需该账号有 CREATEDB 权限先建库）。
- watchdog 后台任务随每个 TestClient 生命周期启停（正常刻度 600 秒静止超时不干扰既有用例）；自动锁车用例把刻度调成秒级（静止 3 秒 / 间隔 1 秒）后轮询测试库等触发（见 test_watchdog_api.py）。

# 复用方法

```bash
cd backend
uv sync                                        # 安装依赖
uv run uvicorn bikems.main:app --reload        # 启动开发服务器(8000)
uv run pytest                                  # 跑测试（先读仓库根 .env）
uv run python scripts/init_db.py               # 一键重建 + 导入摩拜历史数据 + 注册管理员（约 4s）
uv run python scripts/register_admin.py        # 单独注册/重置管理员（默认 admin/admin123）
uv run python scripts/bench_perf.py              # 核心查询性能基准（只读；报告表 7-2 数据来源，需先 init_db 导入全量数据）
```

init_db 导入口径（工单 03）：清洗丢弃「终点哨兵（120.487, 31.477 附近）」4 行与「起终点直线速度 > 35 km/h」5 行（重叠 3 行，净丢 6 行，导入订单 102355）；历史订单 track 一律 NULL、distance 按起终点直线距离回填；派生 u_<userid> 用户（占位口令不可登录）与车辆（位置=最后一单终点、total_rides=订单数）；导入后序列推进到各表 MAX(id)。
注：导入期间禁用业务触发器——优先 `SET session_replication_role=replica`（超级用户参数），业务账号无该权限时降级为对 orders 逐个 `ALTER TABLE ... DISABLE TRIGGER`（表 owner 可行，工单 05 起开锁校验触发器必须禁用：派生用户余额 0 会被「余额不足 1 元」整单拒绝），导入完成按方式恢复。

后续工单的固定套路：

- **新表**：`sql/schema.sql` 加 DDL → `models.py` 加模型 → `tests/conftest.py` 的 `_TRUNCATE_TABLES` 加表名（配置类表如 app_config/app_state 例外：不建 ORM 模型——读写走 SQL（`get_config` / 单行 upsert），不进 `_TRUNCATE_TABLES` 而是进 `seed.sql` 每测复位）
- **新路由**：`routers/` 新文件 → `routers/__init__.py` 聚合；权限用 `Depends(require_admin)`
- **新请求/响应类型**：加到 `schemas.py`，命名 `XxxRequest` / `XxxPublic` / `XxxResponse`（响应用体/分页体时后两者）
- **时间**：一律 `timeutil.utcnow_naive()`，与 JWT iat 严格可比
- **业务时间常量**（触发器/存储过程里）：一律 `get_config('free_duration' | 'billing_unit' | 'stationary_timeout' | 'watchdog_interval')` 取生效值，禁止写字面量；单价/位移阈值(30m)/轨迹上限(2000) 保持代码字面量
