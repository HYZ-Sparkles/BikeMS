# 共享单车数据库系统重构计划书

## 1. 项目概述

**项目名称**：BikeMS（共享单车数据库管理系统）

**项目来源**：基于同济大学数据库课程设计项目重构

**核心目标**：使用 FastAPI + PostgreSQL 重构共享单车后端系统，替代原有的 Flask + MySQL 架构。

**数据来源**：2016年8月上海摩拜单车真实骑行数据（mobike_shanghai_sample_updated.csv），包含约 76 万条订单记录。

---

## 2. 原有系统分析

### 2.1 数据库结构（5张表）

| 表名 | 说明 | 规模估算 |
|------|------|----------|
| Users | 用户表（普通用户/管理员） | ~1万用户 |
| Bikes | 单车表（位置、状态） | ~10万辆 |
| Orders | 订单表（骑行记录、轨迹） | ~76万订单 |
| Faults | 故障报修表 | 动态数据 |
| Transactions | 交易流水表（充值/消费） | ~100万条 |

### 2.2 原后端架构

- **框架**：Flask + Flask-SQLAlchemy + Flask-JWT-Extended
- **API 风格**：RESTful JSON API
- **认证**：JWT Token
- **数据库驱动**：PyMySQL（MySQL）

### 2.3 核心业务逻辑

| 功能 | 实现方式 | 说明 |
|------|----------|------|
| 余额检查 | MySQL 触发器 | 订单创建前检查余额 ≥1 元 |
| 车辆状态更新 | MySQL 触发器 | 骑行开始/结束时自动更新 |
| 费用计算 | Python 层 | 1 元 / 15 分钟 |
| 故障报修 | Python 层 | 报修后车辆状态置为故障 |
| 附近车辆查询 | SQL + Python | 经纬度范围搜索 |
| 热力图统计 | 存储过程 | 按日期统计区域骑行热度 |

---

## 3. 技术选型

### 3.1 核心框架

| 组件 | 选择 | 说明 |
|------|------|------|
| Python | 3.13 | 最新稳定版 |
| 包管理器 | uv | 现代高性能工具，替代 pip |
| Web 框架 | FastAPI | 异步、高性能、自动文档 |
| ORM | SQLModel | SQLAlchemy + Pydantic 融合，类型安全 |
| 数据库驱动 | asyncpg | PostgreSQL 异步驱动，性能最佳 |
| 认证 | python-jose + passlib | JWT 标准实现 |
| 验证 | Pydantic v2 | FastAPI 内置 |

### 3.2 为什么这样选择

- **FastAPI**：异步支持好，自动生成 OpenAPI 文档，开发效率高
- **uv**：比 pip 快 10-100 倍，支持项目锁文件
- **SQLModel**：结合 SQLAlchemy 和 Pydantic，减少重复代码
- **asyncpg**：PostgreSQL 官方推荐的异步驱动，性能优于 psycopg2

---

## 4. 数据库设计（PostgreSQL）

### 4.1 语法转换

| 原 MySQL 语法 | 改为 PostgreSQL |
|---------------|------------------|
| `AUTO_INCREMENT` | `GENERATED ALWAYS AS IDENTITY` |
| `TINYINT` | `SMALLINT` |
| `DOUBLE` | `DOUBLE PRECISION` |
| `DATETIME` | `TIMESTAMP` |
| `ENGINE=InnoDB` | 移除 |
| `DEFAULT CHARSET=utf8mb4` | 保持 |
| `SIGNAL SQLSTATE '45000'` | `RAISE EXCEPTION` |
| `TIMESTAMPDIFF(MINUTE, ...)` | `EXTRACT(EPOCH FROM ...)` |
| `CEILING(...)` | `CEIL(...)` |

### 4.2 表结构

#### Users 用户表
```sql
CREATE TABLE users (
    user_id     SERIAL PRIMARY KEY,
    username    VARCHAR(50) NOT NULL UNIQUE,
    password    VARCHAR(255) NOT NULL,
    phone       VARCHAR(20) UNIQUE,
    balance     DECIMAL(10,2) DEFAULT 0 CHECK (balance >= 0),
    credit      SMALLINT DEFAULT 100 CHECK (credit >= 0 AND credit <= 200),
    role        SMALLINT DEFAULT 0 CHECK (role IN (0, 1)),
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_login  TIMESTAMP
);
```

#### Bikes 单车表
```sql
CREATE TABLE bikes (
    bike_id         VARCHAR(32) PRIMARY KEY,
    status          SMALLINT DEFAULT 0 CHECK (status IN (0, 1, 2, 3)),
    current_x       DOUBLE PRECISION NOT NULL,
    current_y       DOUBLE PRECISION NOT NULL,
    create_time     TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_maintenance TIMESTAMP,
    total_rides     INTEGER DEFAULT 0
);
CREATE INDEX idx_bikes_status ON bikes(status);
CREATE INDEX idx_bikes_location ON bikes(current_x, current_y);
```

#### Orders 订单表（满足3NF：duration/fee/distance由应用层计算，不冗余存储）
```sql
CREATE TABLE orders (
    order_id    VARCHAR(32) PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    bike_id     VARCHAR(32) NOT NULL REFERENCES bikes(bike_id) ON DELETE CASCADE,
    start_time  TIMESTAMP NOT NULL,
    end_time    TIMESTAMP,
    start_x     DOUBLE PRECISION NOT NULL,
    start_y     DOUBLE PRECISION NOT NULL,
    end_x       DOUBLE PRECISION,
    end_y       DOUBLE PRECISION,
    track       TEXT,
    status      SMALLINT DEFAULT 0 CHECK (status IN (0, 1, 2))
);
CREATE INDEX idx_orders_user_time ON orders(user_id, start_time);
CREATE INDEX idx_orders_bike ON orders(bike_id);
CREATE INDEX idx_orders_start_time ON orders(start_time);
```

#### Faults 故障报修表
```sql
CREATE TABLE faults (
    report_id   SERIAL PRIMARY KEY,
    bike_id     VARCHAR(32) NOT NULL REFERENCES bikes(bike_id) ON DELETE CASCADE,
    user_id     INTEGER REFERENCES users(user_id) ON DELETE SET NULL,
    description VARCHAR(255) NOT NULL,
    report_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    status      SMALLINT DEFAULT 0 CHECK (status IN (0, 1)),
    handle_time TIMESTAMP
);
CREATE INDEX idx_faults_bike ON faults(bike_id);
CREATE INDEX idx_faults_status ON faults(status);
```

#### Transactions 交易流水表
```sql
CREATE TABLE transactions (
    trans_id    SERIAL PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    amount      DECIMAL(10,2) NOT NULL,
    type        SMALLINT NOT NULL CHECK (type IN (1, 2)),
    related_id  VARCHAR(32),
    create_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX idx_trans_user_time ON transactions(user_id, create_time);
```

### 4.3 触发器（4个）

1. **trigger_before_order_insert**：订单插入前检查余额 ≥1 元，车辆状态为正常
2. **trigger_after_order_complete**：订单完成后更新车辆位置、扣除余额、记录交易
3. **trigger_after_fault_report**：故障报修后更新车辆状态为故障、增加信用分
4. **trigger_after_fault_fix**：故障修复后重置车辆状态为正常

### 4.4 存储过程（5个）

1. **sp_user_recharge**：用户充值
2. **sp_get_nearby_bikes**：查询附近可用车辆（经纬度范围）
3. **sp_start_order**：开始骑行
4. **sp_end_order**：结束骑行（计算费用）
5. **sp_get_heatmap_data**：获取热力图数据

### 4.5 视图（5个）

1. **v_user_order_stats**：用户骑行统计
2. **v_bike_status_summary**：车辆状态汇总
3. **v_daily_order_stats**：每日订单统计
4. **v_pending_faults**：待处理故障列表
5. **v_user_transactions**：用户交易记录

---

## 5. API 设计

### 5.1 认证相关 `/auth`

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | /auth/register | 用户注册 |
| POST | /auth/login | 用户登录，返回 JWT |
| GET | /auth/profile | 获取当前用户信息 |
| POST | /auth/change-password | 修改密码 |

### 5.2 用户相关 `/users`

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | /users/balance | 获取用户余额 |
| POST | /users/recharge | 余额充值 |
| GET | /users/transactions | 交易记录查询 |
| GET | /users/list | 用户列表（管理员） |
| GET | /users/{user_id} | 用户详情（管理员） |
| GET | /users/{user_id}/orders | 指定用户订单（管理员） |

### 5.3 车辆相关 `/bikes`

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | /bikes/nearby | 查询附近车辆 |
| GET | /bikes/{bike_id} | 车辆详情 |
| GET | /bikes/{bike_id}/history | 车辆骑行历史 |
| GET | /bikes/status-summary | 车辆状态汇总 |

### 5.4 订单相关 `/orders`

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | /orders | 开始骑行（创建订单） |
| POST | /orders/{order_id}/complete | 结束骑行 |
| GET | /orders/current | 当前进行中的订单 |
| GET | /orders/history | 订单历史 |
| GET | /orders/{order_id} | 订单详情 |

### 5.5 统计相关 `/stats`

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | /stats/heatmap | 热力图数据 |
| GET | /stats/daily | 每日统计 |
| GET | /stats/overview | 系统总览 |
| GET | /stats/user-tracks | 用户轨迹 |
| GET | /stats/bike-tracks/{bike_id} | 车辆轨迹 |

---

## 6. 项目目录结构

```
BikeDBMS/
├── data/
│   └── mobike_shanghai_sample_updated.csv    # 原始数据文件
├── docs/
│   └── proposal.md                            # 本计划书
├── backend/
│   ├── pyproject.toml                         # uv 项目配置与依赖声明
│   ├── .env.example                           # 环境变量样例（DB URL / JWT Key / 高德 Key）
│   ├── .env                           # 环境变量（DB URL / JWT Key / 高德 Key）
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py                            # FastAPI 入口
│   │   ├── config.py                          # 配置管理
│   │   ├── database.py                        # 数据库连接
│   │   ├── models.py                          # SQLModel 表模型（5 张表全部定义在此）
│   │   ├── schemas.py                          # Pydantic 请求/响应模型（按业务域分块）
│   │   ├── routers/                           # API 路由（按业务模块拆分）
│   │   │   ├── __init__.py                    # 汇总导出，便于 main.py 一次性注册
│   │   │   ├── auth.py                        # /auth/*  注册/登录/Profile/修改密码
│   │   │   ├── users.py                       # /users/* 余额/充值/交易/用户管理
│   │   │   ├── bikes.py                       # /bikes/* 附近车辆/详情/历史/状态汇总
│   │   │   ├── orders.py                      # /orders/* 开始骑行/结束骑行/历史/详情
│   │   │   └── stats.py                       # /stats/* 热力图/每日统计/总览/轨迹
│   │   ├── services.py                         # 业务逻辑层：费用计算、订单状态机、附近车辆查询、热力图聚合
│   │   └── core.py                             # 基础设施：JWT 编解码、密码哈希、当前用户依赖注入
│   ├── sql/                                   # PostgreSQL 脚本（按对象类型拆分，便于版本管理）
│   │   ├── schema.sql                         # 5 张表 + 索引 + 约束
│   │   ├── triggers.sql                       # 4 个触发器（订单检查/完成/故障报修/故障修复）
│   │   ├── procedures.sql                     # 5 个存储过程（充值/附近车辆/开始/结束/热力图）
│   │   └── views.sql                          # 5 个视图（用户统计/车辆汇总/每日统计等）
│   ├── scripts/
│   │   ├── __init__.py
│   │   └── init_db.py                        # 数据初始化：执行 SQL 脚本 + 从 CSV 导入订单数据
│   └── tests/                                 # pytest 测试（API 集成测试 + 触发器业务逻辑验证）
├── frontend/                                  # 待定（暂不开发）
└── README.md
```

---

## 8. 业务规则（与原有系统保持一致）

| 规则 | 说明 |
|------|------|
| 骑行费用 | 1 元 / 15 分钟，不足 15 分钟按 15 分钟计 |
| 最低余额 | 开始骑行前余额需 ≥1 元 |
| 车辆状态 | 0-正常, 1-骑行中, 2-故障, 3-报废 |
| 订单状态 | 0-进行中, 1-已完成, 2-异常 |
| 故障报修 | 结束骑行时可选择报修，报修后车辆状态变为故障 |
| 信用分 | 报修成功 +1 分，上限 200 分 |
| 充值限制 | 单次最多 10000 元 |

---

## 8. 实施计划

### 阶段一：数据库层（PostgreSQL）

1. 编写 `sql/schema.sql` —— 5 张表 + 索引 + CHECK 约束
2. 编写 `sql/triggers.sql` —— 4 个触发器（订单前检查 / 订单完成 / 故障报修 / 故障修复）
3. 编写 `sql/procedures.sql` —— 5 个存储过程（充值 / 附近车辆 / 开始骑行 / 结束骑行 / 热力图）
4. 编写 `sql/views.sql` —— 5 个视图（用户统计 / 车辆汇总 / 每日统计 / 待处理故障 / 用户交易）
5. 在本地 PostgreSQL 中执行整套脚本，验证无语法错误

### 阶段二：后端基础与数据层

1. 初始化 uv 项目，配置 `pyproject.toml` 依赖（fastapi、sqlmodel、asyncpg、python-jose、passlib、pydantic-settings、uvicorn）
2. 配置管理：`app/config.py` 读取 `.env`（DB URL、JWT Secret、算法、过期时间）
3. 数据库连接：`app/database.py` 异步引擎 + `AsyncSession` + `get_db` 依赖
4. 基础设施：`app/core.py` JWT 编解码、密码哈希、`get_current_user` 依赖
5. SQLModel 模型：`app/models.py` 5 张表全部定义（User / Bike / Order / Fault / Transaction）
6. Pydantic Schema：`app/schemas.py` 按业务域分块（auth / user / bike / order / stats）
7. 业务逻辑层：`app/services.py` 费用计算（1 元 / 15 分钟）、订单状态机、附近车辆查询、热力图聚合

### 阶段三：API 实现

1. `app/routers/__init__.py` —— 汇总 router 对象，便于 `main.py` 一次性注册
2. `app/routers/auth.py` —— `/auth/register` `/auth/login` `/auth/profile` `/auth/change-password`
3. `app/routers/users.py` —— `/users/balance` `/users/recharge` `/users/transactions` 等
4. `app/routers/bikes.py` —— `/bikes/nearby` `/bikes/{id}` `/bikes/{id}/history` 等
5. `app/routers/orders.py` —— `/orders` `/orders/{id}/complete` `/orders/current` 等
6. `app/routers/stats.py` —— `/stats/heatmap` `/stats/daily` `/stats/overview` 等
7. `app/main.py` —— 创建 FastAPI 实例、挂载全部路由、配置 CORS、注册全局异常处理

### 阶段四：数据初始化与导入

1. 编写 `scripts/init_db.py`：按顺序执行 `sql/schema.sql` → `triggers.sql` → `procedures.sql` → `views.sql`，并异步批量导入 `data/mobike_shanghai_sample_updated.csv`（约 76 万行）
2. 抽查触发器：手动执行「开始骑行 → 结束骑行 → 报修」完整链路，确认余额/状态/交易流水同步更新

### 阶段五：API 与触发器验证

1. 启动 `uvicorn app.main:app --reload`，访问 `/docs` 验证 OpenAPI 文档自动生成
2. 用 Postman / httpie 跑通所有 25 个接口的 happy path
3. 编写 `tests/` 下 pytest 用例：API 集成测试（每个 router 对应一个测试文件）+ 触发器业务逻辑测试（余额不足、车辆故障、报修加分等边界）
4. 性能抽查：对 `/bikes/nearby` 与 `/stats/heatmap` 做 N 次请求，确认响应 < 200ms

---

## 9. 环境要求

- Python 3.13
- PostgreSQL 14+
- uv（包管理器）
- 高德地图 Web API Key