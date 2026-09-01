# 04：时间刻度参数化 + 模拟模式（后端）

Status: ready-for-human

**要建什么：** 业务时间不再写死在触发器里。app_config 双值表（key、normal_value、sim_value）+ 单行 app_state（sim_mode）+ get_config(key) 读取（配置行缺失回退 normal 默认，杜绝 NULL 计费）；三项时间刻度随模式取值——免费时长 60/5 秒、计费单位 900/30 秒、静止超时 600/60 秒，watchdog 扫描间隔 60/10 秒；模拟模式切换与状态查询接口（任意登录用户可切、全局生效，演示专用设计见 ADR 0008）；已在世的界面顶部轮询显示全局「模拟模式」标识。

**被谁阻塞：** 01（登录态与界面外壳）。

- [x] 切换接口翻转全局模式后，任意用户的模式状态查询一致返回当前模式
- [x] get_config 在配置行缺失时回退 normal 默认值而非 NULL
- [x] 模拟模式开启后所有界面顶部出现全局标识，关闭后消失
- [x] 单价、位移阈值（30 米）、轨迹点数上限（2000）保持代码字面量、不可配置
- [x] 刻度切换与回退行为有 API/查库测试

## Comments

- 2026-09-01 实现 + 双轴 code-review 修复完成，后端 27 测试全绿、前端浏览器实测通过。
- **落点**：`sql/schema.sql`（app_config/app_state）+ `sql/seed.sql`（四项刻度种子 + 模式复位，装载器与每测复位共用）+ `sql/procedures.sql`（`get_config`：CROSS JOIN 单行状态，配置行/状态行任一缺失统一落入内置 normal 默认回退；未知 key 抛错不静默 NULL）；`routers/sim.py`（`GET /sim/status` 一次往返带回模式+四项刻度，前端轮询数据源；`POST /sim/toggle` 单行 upsert 原子翻转、行缺失自愈）；前端 `api/sim.js` + `stores/sim.js` + AppHeader 每 5 秒轮询、开启时页头下方全宽黄色警告横幅（实测：curl 以另一用户切换 → /ride 与 /me 均在 ≤5s 出现横幅，关闭后 ≤5s 消失）。
- **回退语义裁定**：ADR 0008 写「配置行缺失时回退 normal 默认值」——实现为**无论当前模式都回 normal 默认**（模拟模式下缺行也回 60 而非 5），测试在两种模式下断言，且钉死回退副本与 seed.sql 种子值一致（两处副本不漂移）。
- **顺手修复（工单 01 遗留 bug，超出本工单范围，已实测验证）**：① LoginView `afterLogin` 在 `setSession` 落 token 之前调 `profile()`，全新浏览器（无残留 token）登录必 401 弹回登录页——改为先落 token 再拉 profile；② 三个视图 `el-container` 补 `direction="vertical"`——AppHeader 是包装组件，Element Plus 探测不到内部 el-header，页头被挤成左侧窄块（全局标识「所有界面顶部」的前提）。
- **review 备注**：四项刻度值存在三副本（seed.sql / get_config 回退 / 测试常量），已有钉死测试守护，后续副本再增时应收拢；轮询失败已做静默处理（request 层 `silent` 标记 + store 保留上次状态），仅 401 走统一登出。
