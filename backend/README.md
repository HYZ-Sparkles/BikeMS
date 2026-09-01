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
| `sql/schema.sql` | 表结构（幂等 DROP+CREATE，随工单充实） |
| `scripts/` | 运维脚本（`register_admin.py` 注册/重置管理员） |

## 已实现接口（工单 01）

- `POST /api/v1/auth/register` 注册（用户名 3~20 全局唯一、密码 ≥6；仅普通用户；重复 409）
- `POST /api/v1/auth/login` 登录（JWT 24h，更新 last_login）
- `GET /api/v1/auth/profile` 当前用户信息（个人信息卡数据源）
- `POST /api/v1/auth/change-password` 修改密码（204；成功后全部既有登录态失效）
- `GET /health` 健康检查

## 测试基座

- **单一接缝：HTTP API**（FastAPI TestClient + 真实 PostgreSQL）。只测响应与可观察的库状态。
- 隔离：session 开始执行 `sql/schema.sql` 幂等重建；每个测试前 `TRUNCATE ... RESTART IDENTITY CASCADE`。
- ⚠️ 测试会清空 `DATABASE_URL` 指向库的业务表。要专用测试库：`DATABASE_URL=postgresql+asyncpg://... uv run pytest`（需该账号有 CREATEDB 权限先建库）。

# 复用方法

```bash
cd backend
uv sync                                        # 安装依赖
uv run uvicorn bikems.main:app --reload        # 启动开发服务器(8000)
uv run pytest                                  # 跑测试（先读仓库根 .env）
uv run python scripts/register_admin.py        # 注册/重置管理员（默认 admin/admin123）
PGPASSWORD=123456 psql -U bikemanager -d bikedatabase -f sql/schema.sql  # 手动建表（03 工单后由 init_db 接管）
```

后续工单的固定套路：

- **新表**：`sql/schema.sql` 加 DDL → `models.py` 加模型 → `tests/conftest.py` 的 `_TRUNCATE_TABLES` 加表名
- **新路由**：`routers/` 新文件 → `routers/__init__.py` 聚合；权限用 `Depends(require_admin)`
- **新请求/响应类型**：加到 `schemas.py`，命名 `XxxRequest` / `XxxPublic`
- **时间**：一律 `timeutil.utcnow_naive()`，与 JWT iat 严格可比
