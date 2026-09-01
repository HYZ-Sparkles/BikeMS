# 前端代码概要

Vue 3 + Vite + Element Plus + Pinia + Vue Router + axios，JavaScript（无 TS）。开发服务器 5173，`/api` 代理到后端 8000。npm 源已固定为 npmmirror（`.npmrc`）。

## 页面（工单 01 状态）

| 页面 | 路由 | 状态 |
|---|---|---|
| 进入界面（登录/注册） | `/login` | ✅ 注册含密码二次确认，注册成功自动登录 |
| 地图骑行界面 | `/ride` | 占位（工单 05 起） |
| 管理后台界面 | `/admin` | 占位（工单 11/12/13），仅管理员可进 |
| 用户管理界面 | `/me` | 个人信息卡、修改密码、退出登录；普通用户另有充值弹窗与交易流水列表（类型/日期筛选 + 分页，工单 02）；管理员版保持仅三项 |

## 关键机制

- **角色路由**：登录后按 role 分流（普通用户 → `/ride`，管理员 → `/admin`）；守卫拦截未登录与管理员页越权
- **登录态**：token + profile 存 localStorage（Pinia `useUserStore`）；401 拦截器统一清态并回登录页
- **改密即登出**：修改密码成功后前端主动 `logout()` 回登录页重新验证（ADR 0007）
- **错误提示**：axios 拦截器统一弹 ElMessage（后端 `detail` 优先）

# 复用方法

```bash
cd frontend
npm install
npm run dev      # 开发（需后端 uvicorn 同时在跑）
npm run build    # 构建产物 dist/
```

后续工单的固定套路：

- **新页面**：`src/views/` 建 `.vue` → `src/router/index.js` 注册（加 `meta.auth` / `meta.admin`）→ 需要顶导航的页面套 `<AppHeader />`
- **新接口**：`src/api/<域>.js` 导出函数，统一走 `src/api/request.js` 实例（自动带 token、统一报错）
- **登录态/角色**：`useUserStore()`（`isLoggedIn` / `isAdmin` / `profile`）
