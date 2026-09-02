# 前端代码概要

Vue 3 + Vite + Element Plus + Pinia + Vue Router + axios，JavaScript（无 TS）。开发服务器 5173，`/api` 代理到后端 8000。npm 源已固定为 npmmirror（`.npmrc`）。

## 页面（工单 01 状态）

| 页面 | 路由 | 状态 |
|---|---|---|
| 进入界面（登录/注册） | `/login` | ✅ 注册含密码二次确认，注册成功自动登录 |
| 地图骑行界面 | `/ride` | ✅ 工单 05：高德地图 + 附近检索（半径可选）/车辆详情/开锁（失败弹后端具体原因）/骑行面板（已骑时长、按刻度本地估算费用、轨迹默认每 5 秒/模拟 1 秒上报、重进恢复）；工单 06：结束骑行按钮（关锁提交终点位置，免费/扣款成功提示、余额不足弹窗引导充值）、异常订单横幅常驻边栏顶部（欠费金额 + 立即结算 / 去充值）；工单 07：订单看护轮询——订单被系统结束（静止超时自动锁车/管理员强制结束）时面板收起并弹结算结果；模拟移动控件留给工单 10 |
| 管理后台界面 | `/admin` | 部分实现（仅管理员可进，tab 一功能一票）：运营统计（工单 11：总览卡片、每日订单 ECharts 双轴图、骑行热力图）+ 用户/车辆统计（工单 13：用户骑行统计、车辆使用频率、用户流水查询；工单 09：车辆行「骑行历史」弹窗逐单回放轨迹）+ 进行中订单（工单 07：已持续时长跳动 + 最后位移时间 + 强制结束，10 秒自动刷新）；监控地图/故障处理待工单 12/08 |
| 用户管理界面 | `/me` | 个人信息卡、修改密码、退出登录；普通用户另有充值弹窗与交易流水列表（类型/日期筛选 + 分页，工单 02）、骑行记录卡（倒序/日期筛选/分页 + 轨迹回放弹窗，工单 09：有轨迹画折线可播放、无轨迹导入单画起终点虚线连线）；管理员版保持仅三项 |

## 关键机制

- **角色路由**：登录后按 role 分流（普通用户 → `/ride`，管理员 → `/admin`）；守卫拦截未登录与管理员页越权
- **登录态**：token + profile 存 localStorage（Pinia `useUserStore`）；401 拦截器统一清态并回登录页；登录流程先落 token 再拉 profile（顺序颠倒会让无残留 token 的新浏览器 401 弹回）
- **改密即登出**：修改密码成功后前端主动 `logout()` 回登录页重新验证（ADR 0007）
- **错误提示**：axios 拦截器统一弹 ElMessage（后端 `detail` 优先）
- **全局模拟模式标识（工单 04，ADR 0008）**：`AppHeader` 每 5 秒轮询 `GET /sim/status` 写入 `useSimStore()`；模拟模式开启时所有带页头的界面顶部出现黄色警告横幅、关闭即消失，跨用户/跨窗口同步可见；骑行界面的切换按钮与模拟移动控件在后续工单接入 `simApi.toggle()`
- **高德地图（工单 05 起）**：`utils/amap.js` 共享装载器——Key/安全密钥读仓库根 `.env`（`vite.config.js` 的 `envDir`/`envPrefix` 暴露 `AMAP_*`），组件统一 `loadAMap(plugins)` 取 AMap 命名空间（插件按需补装）；坐标系全链路 GCJ-02 无转换
- **useSimStore.scales（工单 05 起）**：四项时间刻度随轮询一并写入（默认 normal 值兜底）——骑行面板本地费用估算的数据源（免费窗口 → 免费；否则 ceil(时长/计费单位) × 1 元，与后端结算规则一致；注意计费是**全程**向上取整，不减免费段）
- **关锁结算（工单 06，ADR 0004）**：关锁终点 = 定位优先、回退轨迹尾点/起点（与后端 auto 结算同口径）；余额不足订单转异常不阻塞关锁，横幅欠费金额读 `/orders/me/abnormal`（按当前刻度实时重算），充值在用户管理界面完成后回本页「立即结算」
- **订单看护轮询（工单 07）**：骑行中每 5 秒（模拟 2 秒）silent 轮询 `/orders/me/current`，返回 null 即订单被系统结束（watchdog 自动锁车/管理员强制结束）→ 拉 `/orders/me/last` 结算结果（order_id 比对防串台）收起面板并弹结算提示；轨迹上报遇 409 立即触发同一核对
- **轨迹回放（工单 09）**：`TrackReplayDialog` 共用回放弹窗——有轨迹画完整折线（可沿轨迹插值播放）、无轨迹（导入历史订单，ADR 0003）画起终点虚线连线，关闭即 destroy 地图；订单状态/时长展示口径在 `utils/order.js`
- **ECharts（工单 11）**：每日订单统计柱线双轴图；依赖已装（`echarts`、`@amap/amap-jsapi-loader`，npmmirror）

# 复用方法

```bash
cd frontend
npm install
npm run dev      # 开发（需后端 uvicorn 同时在跑）
npm run build    # 构建产物 dist/
```

后续工单的固定套路：

- **新页面**：`src/views/` 建 `.vue` → `src/router/index.js` 注册（加 `meta.auth` / `meta.admin`）→ 需要顶导航的页面套 `<AppHeader />`（el-container 记得 `direction="vertical"`：AppHeader 是包装组件，容器探测不到内部 el-header，不写会变横向布局）
- **新接口**：`src/api/<域>.js` 导出函数，统一走 `src/api/request.js` 实例（自动带 token、统一报错）
- **登录态/角色**：`useUserStore()`（`isLoggedIn` / `isAdmin` / `profile`）
- **全局模拟模式状态**：`useSimStore()`（`simMode` / `refresh()` / `toggle()`），AppHeader 已轮询、任意组件直接读
