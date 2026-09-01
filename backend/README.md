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
| `bikems/sql_scripts.py` | SQL 脚本装载：schema → seed → 触发器 → 存储过程 → 视图按序执行，缺文件跳过（init_db 与测试基座共用；`seed_sql()` 供每测复位配置） |
| `bikems/initdb.py` | 一键重建 + 摩拜采样历史导入（清洗、派生 users/bikes、序列推进；工单 03） |
| `sql/schema.sql` | 表结构（幂等 DROP+CREATE，随工单充实） |
| `sql/seed.sql` | 配置种子（幂等 upsert）：app_config 四项时间刻度 + app_state 复位正常模式 |
| `sql/procedures.sql` | 存储过程/函数（随工单充实；02：充值 recharge；04：`get_config(key)` 按模式解析刻度生效值，缺行回退内置 normal 默认） |
| `scripts/` | 运维脚本（`init_db.py` 一键重建+导入+管理员；`register_admin.py` 单独注册/重置管理员） |

## 已实现接口（工单 01/02/04）

- `POST /api/v1/auth/register` 注册（用户名 3~20 全局唯一、密码 ≥6；仅普通用户；重复 409）
- `POST /api/v1/auth/login` 登录（JWT 24h，更新 last_login）
- `GET /api/v1/auth/profile` 当前用户信息（个人信息卡数据源）
- `POST /api/v1/auth/change-password` 修改密码（204；成功后全部既有登录态失效）
- `POST /api/v1/users/me/recharge` 充值（存储过程 recharge：入账 + 记 type=0 流水；非正/超两位小数 422、溢出量程 400）
- `GET /api/v1/users/me/transactions` 我的流水（时间倒序分页；`page`/`page_size`/`type`/`start_date`/`end_date` 筛选，日期按 naive UTC 含当天）
- `GET /api/v1/sim/status` 模拟模式状态（`{sim_mode, scales:{free_duration,billing_unit,stationary_timeout,watchdog_interval}}`；前端顶部轮询数据源）
- `POST /api/v1/sim/toggle` 翻转全局模拟模式（任意登录用户可切、全局生效，ADR 0008 演示专用设计；返回翻转后状态）
- `GET /health` 健康检查

## 测试基座

- **单一接缝：HTTP API**（FastAPI TestClient + 真实 PostgreSQL）。只测响应与可观察的库状态（导入回归允许直接查库）。
- 隔离：session 开始经 `sql_scripts.apply_all` 按序执行 `sql/` 脚本（schema → seed → 触发器 → 存储过程 → 视图，缺文件跳过）幂等重建；每个测试前 `TRUNCATE ... RESTART IDENTITY CASCADE` 业务表 + 重放 `seed.sql` 复位配置（app_config/app_state 是配置不是业务数据，不 TRUNCATE）。共享测试辅助在 `tests/helpers.py`（注册/登录/请求头/直连查库 `db_execute`/`db_fetch`/`db_fetchval`）。
- ⚠️ 测试会清空 `DATABASE_URL` 指向库的业务表。要专用测试库：`DATABASE_URL=postgresql+asyncpg://... uv run pytest`（需该账号有 CREATEDB 权限先建库）。

# 复用方法

```bash
cd backend
uv sync                                        # 安装依赖
uv run uvicorn bikems.main:app --reload        # 启动开发服务器(8000)
uv run pytest                                  # 跑测试（先读仓库根 .env）
uv run python scripts/init_db.py               # 一键重建 + 导入摩拜历史数据 + 注册管理员（约 4s）
uv run python scripts/register_admin.py        # 单独注册/重置管理员（默认 admin/admin123）
```

init_db 导入口径（工单 03）：清洗丢弃「终点哨兵（120.487, 31.477 附近）」4 行与「起终点直线速度 > 35 km/h」5 行（重叠 3 行，净丢 6 行，导入订单 102355）；历史订单 track 一律 NULL、distance 按起终点直线距离回填；派生 u_<userid> 用户（占位口令不可登录）与车辆（位置=最后一单终点、total_rides=订单数）；导入后序列推进到各表 MAX(id)。
注：导入尝试 `SET session_replication_role=replica` 禁用业务触发器，业务账号无该权限时告警降级继续（当前无触发器，无副作用；触发器上线后需为账号提权或改用 ALTER TABLE ... DISABLE TRIGGER）。

后续工单的固定套路：

- **新表**：`sql/schema.sql` 加 DDL → `models.py` 加模型 → `tests/conftest.py` 的 `_TRUNCATE_TABLES` 加表名（配置类表如 app_config/app_state 例外：不建 ORM 模型——读写走 SQL（`get_config` / 单行 upsert），不进 `_TRUNCATE_TABLES` 而是进 `seed.sql` 每测复位）
- **新路由**：`routers/` 新文件 → `routers/__init__.py` 聚合；权限用 `Depends(require_admin)`
- **新请求/响应类型**：加到 `schemas.py`，命名 `XxxRequest` / `XxxPublic`
- **时间**：一律 `timeutil.utcnow_naive()`，与 JWT iat 严格可比
- **业务时间常量**（触发器/存储过程里）：一律 `get_config('free_duration' | 'billing_unit' | 'stationary_timeout' | 'watchdog_interval')` 取生效值，禁止写字面量；单价/位移阈值(30m)/轨迹上限(2000) 保持代码字面量
