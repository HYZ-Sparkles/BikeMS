# BikeMS 详细实施手册

> 本文档基于 [proposal.md](proposal.md) 展开，把 5 个阶段拆分为可独立执行、可验收的子任务。
> 每个子任务包含：**目标 → 操作步骤 → 关键代码/SQL → 验收标准**。

> 数据库约定：用户名 `bikemanager`，数据库名 `bikedatabase`，密码在 `.env` 中配置（开发期可设为 `bikemanager_dev`，部署时务必替换）。

---

## 阶段一：数据库层（PostgreSQL）

> 4 个 SQL 文件 + 1 次本地验证。预估 1 天。

### 1.1 `backend/sql/schema.sql`

**目标**：创建 5 张表 + 索引 + CHECK 约束。

**关键 SQL**（直接落盘）：

```sql
-- 1.1 schema.sql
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

**验收**：
```bash
psql -U bikemanager -d bikedatabase -f backend/sql/schema.sql
psql -U bikemanager -d bikedatabase -c "\dt"   # 列出 5 张表
psql -U bikemanager -d bikedatabase -c "\di"   # 列出所有索引
```

### 1.2 `backend/sql/triggers.sql`

**目标**：4 个触发器，订单全生命周期与故障全生命周期自动化。

| # | 触发器名 | 时机 | 关键逻辑 |
|---|---------|------|---------|
| 1 | `trigger_before_order_insert` | BEFORE INSERT ON orders | 检查用户 `balance >= 1`；检查单车 `status = 0`；不通过则 `RAISE EXCEPTION` |
| 2 | `trigger_after_order_complete` | AFTER UPDATE OF end_time ON orders | 当订单 `status` 由 0→1 时：更新单车位置为订单结束点、`status = 1`；扣减用户余额；写入 `transactions` |
| 3 | `trigger_after_fault_report` | AFTER INSERT ON faults | 对应单车 `status = 2`（故障）；报修用户 `credit = LEAST(credit + 1, 200)` |
| 4 | `trigger_after_fault_fix` | AFTER UPDATE OF status ON faults | 当 fault `status` 由 0→1 时：对应单车 `status = 0`，并更新 `last_maintenance = now()` |

**关键 SQL 模板（trigger #1 示例）**：

```sql
CREATE OR REPLACE FUNCTION check_order_preconditions() RETURNS TRIGGER AS $$
DECLARE
    v_balance DECIMAL(10,2);
    v_bike_status SMALLINT;
BEGIN
    SELECT balance INTO v_balance FROM users WHERE user_id = NEW.user_id;
    IF v_balance < 1 THEN
        RAISE EXCEPTION '余额不足：当前 % 元，至少需要 1 元', v_balance;
    END IF;

    SELECT status INTO v_bike_status FROM bikes WHERE bike_id = NEW.bike_id;
    IF v_bike_status != 0 THEN
        RAISE EXCEPTION '车辆不可用：当前状态 %', v_bike_status;
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trigger_before_order_insert
BEFORE INSERT ON orders
FOR EACH ROW EXECUTE FUNCTION check_order_preconditions();
```

**验收**（手动跑测试 SQL）：

```sql
-- 准备：插入余额 0.5 的用户和一辆正常车辆
INSERT INTO users(username, password, balance) VALUES ('low_balance', 'x', 0.5);
INSERT INTO bikes(bike_id, current_x, current_y, status) VALUES ('bike_test_01', 121.0, 31.0, 0);

-- 预期：抛出 "余额不足"
INSERT INTO orders(order_id, user_id, bike_id, start_time, start_x, start_y)
VALUES ('order_test_01', currval('users_user_id_seq'), 'bike_test_01', now(), 121.0, 31.0);
```

### 1.3 `backend/sql/procedures.sql`

**目标**：5 个存储过程。

| # | 存储过程 | 入参 | 出参/返回 |
|---|---------|------|----------|
| 1 | `sp_user_recharge(p_user_id, p_amount)` | user_id, amount | 更新 `users.balance`，写一条 `transactions(type=1)` |
| 2 | `sp_get_nearby_bikes(p_x, p_y, p_radius_km)` | 经纬度 + 半径 | 返回 `bike_id, current_x, current_y, status, distance_km` |
| 3 | `sp_start_order(p_user_id, p_bike_id, p_start_x, p_start_y)` | 见名 | 插入 `orders`，更新 `bikes.status = 1` |
| 4 | `sp_end_order(p_order_id, p_end_x, p_end_y, p_fault_desc)` | 订单 + 终点 + 可选报修 | 计算 fee、更新 `orders.end_time/status/fee/duration`、更新单车位置、扣减余额、写交易流水 |
| 5 | `sp_get_heatmap_data(p_date)` | 日期 | 返回 `(grid_x, grid_y, order_count)` 聚合结果 |

**关键 SQL 片段（sp_user_recharge 示例）**：

```sql
CREATE OR REPLACE PROCEDURE sp_user_recharge(p_user_id INT, p_amount DECIMAL(10,2))
LANGUAGE plpgsql AS $$
BEGIN
    IF p_amount <= 0 OR p_amount > 10000 THEN
        RAISE EXCEPTION '充值金额必须在 (0, 10000] 区间';
    END IF;

    UPDATE users SET balance = balance + p_amount WHERE user_id = p_user_id;

    INSERT INTO transactions(user_id, amount, type)
    VALUES (p_user_id, p_amount, 1);  -- 1 = 充值
END;
$$;
```

**费用计算（sp_end_order 内部使用）**：
```sql
-- 1 元 / 15 分钟，不足 15 分钟按 15 分钟计
v_minutes := CEIL(EXTRACT(EPOCH FROM (p_end_time - start_time)) / 60.0);
v_fee := CEIL(v_minutes / 15.0);
```

**验收**：
```sql
CALL sp_user_recharge(1, 100.00);
SELECT * FROM transactions WHERE user_id = 1 ORDER BY create_time DESC LIMIT 1;
```

### 1.4 `backend/sql/views.sql`

**目标**：5 个视图，覆盖统计查询。

```sql
-- v_user_order_stats
CREATE VIEW v_user_order_stats AS
SELECT user_id,
       COUNT(*) AS total_orders,
       SUM(duration_minutes) AS total_minutes,  -- 见 §1.3 sp_end_order
       SUM(fee) AS total_fee
FROM orders
WHERE status = 1
GROUP BY user_id;

-- v_bike_status_summary
CREATE VIEW v_bike_status_summary AS
SELECT status, COUNT(*) AS cnt FROM bikes GROUP BY status;

-- v_daily_order_stats
CREATE VIEW v_daily_order_stats AS
SELECT DATE(start_time) AS day,
       COUNT(*) AS order_count,
       COUNT(DISTINCT user_id) AS active_users
FROM orders GROUP BY DATE(start_time);

-- v_pending_faults
CREATE VIEW v_pending_faults AS
SELECT f.*, b.current_x, b.current_y
FROM faults f JOIN bikes b ON f.bike_id = b.bike_id
WHERE f.status = 0;

-- v_user_transactions
CREATE VIEW v_user_transactions AS
SELECT t.*, u.username
FROM transactions t JOIN users u ON t.user_id = u.user_id;
```

**验收**：
```sql
\dv                              -- 列出 5 个视图
SELECT * FROM v_bike_status_summary;  -- 空表返回 0 行或 4 个 status 计数
```

### 1.5 阶段一总验收

```bash
cd backend
psql -U bikemanager -d bikedatabase -f sql/schema.sql
psql -U bikemanager -d bikedatabase -f sql/triggers.sql
psql -U bikemanager -d bikedatabase -f sql/procedures.sql
psql -U bikemanager -d bikedatabase -f sql/views.sql
psql -U bikemanager -d bikedatabase -c "\dt"   -- 5 张表
psql -U bikemanager -d bikedatabase -c "\df"   -- 5 个函数/过程
psql -U bikemanager -d bikedatabase -c "\dv"   -- 5 个视图
```

所有命令退出码为 0，且对象数量符合预期 → 阶段一完成。

---

## 阶段二：后端基础与数据层

> 7 个文件，按依赖顺序编写。预估 1.5 天。

### 2.1 初始化 uv 项目并安装依赖

```bash
cd backend
uv init --no-readme --no-pin-python .        # 已存在 pyproject.toml 时可跳过
uv add fastapi[standard] sqlmodel asyncpg python-jose[cryptography] \
       passlib[bcrypt] pydantic-settings uvicorn[standard]
uv add --dev pytest pytest-asyncio httpx ruff mypy
```

**验收**：`pyproject.toml` 的 `dependencies` 包含上述 8 个运行时依赖，`uv.lock` 生成。

### 2.1.1 配置 ruff 与 mypy

**目标**：用 ruff 统一格式 + 静态检查，用 mypy 在编辑器/提交前发现类型错误。

**`backend/pyproject.toml` 中追加**：

```toml
[tool.ruff]
line-length = 100
target-version = "py313"
extend-exclude = [".venv", "migrations"]

[tool.ruff.lint]
select = [
    "E",   # pycodestyle
    "W",   # pycodestyle warnings
    "F",   # pyflakes
    "I",   # isort（import 排序）
    "B",   # bugbear（常见 bug）
    "UP",  # pyupgrade（升级到新语法）
    "N",   # pep8-naming
    "SIM", # simplify
]
ignore = [
    "E501",   # 行长度（ruff format 会处理）
    "B008",   # 函数调用出现在默认参数（FastAPI Depends 常用）
]

[tool.ruff.lint.per-file-ignores]
"tests/*" = ["B011"]   # 测试里允许 assert False

[tool.ruff.format]
quote-style = "double"
indent-style = "space"

[tool.mypy]
python_version = "3.13"
strict = false
plugins = ["pydantic.mypy"]
ignore_missing_imports = true
disallow_untyped_defs = true
warn_unused_ignores = true
warn_redundant_casts = true
no_implicit_optional = true
check_untyped_defs = true
```

**常用命令**：

```bash
cd backend

# ruff：自动修复 + 格式化
uv run ruff check . --fix
uv run ruff format .

# mypy：类型检查
uv run mypy app/

# 一键运行（在 CI 或提交前）
uv run ruff check . && uv run ruff format --check . && uv run mypy app/
```

**验收**：
- `uv run ruff check .` 输出 `All checks passed!`
- `uv run mypy app/` 无 `error:` 行
- `uv run ruff format --check .` 无 diff

### 2.2 `backend/.env.example` 与 `backend/.env`

**目标**：分离敏感配置。

```bash
# .env.example（提交到 git）
DATABASE_URL=postgresql+asyncpg://bikemanager:<your-password>@localhost:5432/bikedatabase
JWT_SECRET=replace-me-with-a-32-byte-random-string
JWT_ALGORITHM=HS256
JWT_EXPIRE_MINUTES=1440
AMAP_KEY=your-amap-web-js-key
```

```bash
# .env（加入 .gitignore）
cp .env.example .env
# 编辑 .env：替换 JWT_SECRET 为 `python -c "import secrets;print(secrets.token_hex(32))"` 输出
```

### 2.3 `backend/app/config.py`

```python
from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str
    jwt_secret: str
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 1440
    amap_key: str

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()
```

**验收**：
```bash
cd backend && uv run python -c "from app.config import get_settings; print(get_settings().jwt_algorithm)"
# 输出：HS256
```

### 2.4 `backend/app/database.py`

```python
from collections.abc import AsyncIterator
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlmodel import SQLModel
from app.config import get_settings

settings = get_settings()

engine = create_async_engine(
    settings.database_url,
    echo=False,
    pool_size=10,
    max_overflow=20,
)

AsyncSessionLocal = async_sessionmaker(
    engine, class_=AsyncSession, expire_on_commit=False
)


async def init_db() -> None:
    """启动时由 main.py 调用：仅创建尚未存在的表（生产环境表由 SQL 脚本管理）。"""
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)


async def get_db() -> AsyncIterator[AsyncSession]:
    async with AsyncSessionLocal() as session:
        yield session
```

**验收**：`uv run python -c "from app.database import engine; print(engine.url)"` 输出合法 URL。

### 2.5 `backend/app/core.py`

```python
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from passlib.context import CryptContext
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import get_db
from app.models import User

settings = get_settings()
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")


def hash_password(plain: str) -> str:
    return pwd_context.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


def create_access_token(subject: str) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=settings.jwt_expire_minutes)
    payload = {"sub": subject, "exp": expire}
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


async def get_current_user(
    token: Annotated[str, Depends(oauth2_scheme)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> User:
    cred_exc = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="无效的认证凭据",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        user_id = int(payload.get("sub", 0))
    except (JWTError, ValueError):
        raise cred_exc

    user = await db.get(User, user_id)
    if user is None:
        raise cred_exc
    return user


async def require_admin(
    user: Annotated[User, Depends(get_current_user)],
) -> User:
    if user.role != 1:
        raise HTTPException(status_code=403, detail="需要管理员权限")
    return user
```

**验收**：
```bash
uv run python -c "from app.core import hash_password, verify_password; \
  h=hash_password('test'); print(verify_password('test', h))"
# 输出：True
```

### 2.6 `backend/app/models.py`

5 张表的 SQLModel 定义（与 schema.sql 一一对应）：

```python
from datetime import datetime
from decimal import Decimal

from sqlalchemy import Column, DECIMAL, SmallInteger, Text
from sqlmodel import Field, Relationship, SQLModel


class User(SQLModel, table=True):
    __tablename__ = "users"
    user_id: int | None = Field(default=None, primary_key=True)
    username: str = Field(unique=True, index=True, max_length=50)
    password: str = Field(max_length=255)
    phone: str | None = Field(default=None, max_length=20)
    balance: Decimal = Field(default=0, sa_column=Column(DECIMAL(10, 2)))
    credit: int = Field(default=100, ge=0, le=200)
    role: int = Field(default=0, ge=0, le=1)
    created_at: datetime | None = Field(default_factory=datetime.utcnow)
    last_login: datetime | None = None


class Bike(SQLModel, table=True):
    __tablename__ = "bikes"
    bike_id: str = Field(primary_key=True, max_length=32)
    status: int = Field(default=0, ge=0, le=3)
    current_x: float
    current_y: float
    create_time: datetime | None = Field(default_factory=datetime.utcnow)
    last_maintenance: datetime | None = None
    total_rides: int = Field(default=0)


class Order(SQLModel, table=True):
    __tablename__ = "orders"
    order_id: str = Field(primary_key=True, max_length=32)
    user_id: int = Field(foreign_key="users.user_id", index=True)
    bike_id: str = Field(foreign_key="bikes.bike_id", index=True)
    start_time: datetime
    end_time: datetime | None = None
    start_x: float
    start_y: float
    end_x: float | None = None
    end_y: float | None = None
    track: str | None = Field(default=None, sa_column=Column(Text))
    status: int = Field(default=0, ge=0, le=2)


class Fault(SQLModel, table=True):
    __tablename__ = "faults"
    report_id: int | None = Field(default=None, primary_key=True)
    bike_id: str = Field(foreign_key="bikes.bike_id", index=True)
    user_id: int | None = Field(default=None, foreign_key="users.user_id")
    description: str = Field(max_length=255)
    report_time: datetime | None = Field(default_factory=datetime.utcnow)
    status: int = Field(default=0, ge=0, le=1)
    handle_time: datetime | None = None


class Transaction(SQLModel, table=True):
    __tablename__ = "transactions"
    trans_id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.user_id", index=True)
    amount: Decimal = Field(sa_column=Column(DECIMAL(10, 2)))
    type: int  # 1 = 充值, 2 = 消费
    related_id: str | None = Field(default=None, max_length=32)
    create_time: datetime | None = Field(default_factory=datetime.utcnow)
```

**验收**：`uv run python -c "from app.models import User, Bike, Order, Fault, Transaction; print(User.__tablename__)"` 输出 `users`。

### 2.7 `backend/app/schemas.py`

按业务域分块定义 Pydantic 模型。每个域给出 Request / Response 各 1~3 个：

```python
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


# ============ Auth ============
class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=50)
    password: str = Field(min_length=6, max_length=128)
    phone: str | None = None


class LoginRequest(BaseModel):
    username: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


# ============ User ============
class UserPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    user_id: int
    username: str
    phone: str | None
    balance: Decimal
    credit: int
    role: int
    created_at: datetime
    last_login: datetime | None


class RechargeRequest(BaseModel):
    amount: Decimal = Field(gt=0, le=10000)


# ============ Bike ============
class BikeNearby(BaseModel):
    bike_id: str
    current_x: float
    current_y: float
    status: int
    distance_km: float


# ============ Order ============
class StartOrderRequest(BaseModel):
    bike_id: str


class CompleteOrderRequest(BaseModel):
    end_x: float
    end_y: float
    fault_description: str | None = None


class OrderPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    order_id: str
    user_id: int
    bike_id: str
    start_time: datetime
    end_time: datetime | None
    start_x: float
    start_y: float
    end_x: float | None
    end_y: float | None
    status: int


# ============ Stats ============
class HeatmapPoint(BaseModel):
    grid_x: float
    grid_y: float
    order_count: int


class DailyStat(BaseModel):
    day: str
    order_count: int
    active_users: int
```

**验收**：`uv run python -c "from app.schemas import RegisterRequest; print(RegisterRequest.model_fields.keys())"` 无报错。

### 2.8 `backend/app/services.py`

业务逻辑层。把跨表、跨文件、需复用的规则抽离：

```python
import math
from datetime import datetime
from decimal import Decimal, ROUND_CEILING

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


# ---------- 费用 ----------
def calc_fee(start: datetime, end: datetime) -> Decimal:
    """1 元 / 15 分钟，不足 15 分钟按 15 分钟计"""
    seconds = (end - start).total_seconds()
    minutes = math.ceil(seconds / 60)
    units = math.ceil(minutes / 15)
    return Decimal(units).quantize(Decimal("0.01"), rounding=ROUND_CEILING)


# ---------- 经纬度 ----------
def haversine_km(x1: float, y1: float, x2: float, y2: float) -> float:
    """球面距离，单位 km"""
    R = 6371.0
    p1, p2 = math.radians(x1), math.radians(x2)
    dp = math.radians(x2 - x1)
    dy = math.radians(y2 - y1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dy / 2) ** 2
    return 2 * R * math.asin(math.sqrt(a))


# ---------- 附近车辆 ----------
async def find_nearby_bikes(
    db: AsyncSession, x: float, y: float, radius_km: float = 2.0, limit: int = 50
) -> list[dict]:
    """简化：使用经纬度矩形粗筛 + Python 端 haversine 精筛"""
    deg = radius_km / 111.0
    rows = (await db.execute(text("""
        SELECT bike_id, current_x, current_y, status
        FROM bikes
        WHERE status = 0
          AND current_x BETWEEN :x1 AND :x2
          AND current_y BETWEEN :y1 AND :y2
        LIMIT :lim * 4
    """), {"x1": x - deg, "x2": x + deg, "y1": y - deg, "y2": y + deg, "lim": limit})).mappings().all()

    result = []
    for r in rows:
        d = haversine_km(x, y, r.current_x, r.current_y)
        if d <= radius_km:
            result.append({**dict(r), "distance_km": round(d, 4)})
    result.sort(key=lambda b: b["distance_km"])
    return result[:limit]


# ---------- 热力图 ----------
async def heatmap_data(db: AsyncSession, date_str: str, grid_size: float = 0.01) -> list[dict]:
    """按 grid_size 度把当天的起止点聚合到网格"""
    rows = (await db.execute(text("""
        SELECT
            FLOOR(start_x / :gs) * :gs AS grid_x,
            FLOOR(start_y / :gs) * :gs AS grid_y,
            COUNT(*) AS order_count
        FROM orders
        WHERE DATE(start_time) = :d AND status = 1
        GROUP BY 1, 2
    """), {"gs": grid_size, "d": date_str})).mappings().all()
    return [dict(r) for r in rows]
```

**验收**：
```bash
uv run python -c "from app.services import calc_fee; \
  from datetime import datetime, timedelta; \
  print(calc_fee(datetime(2024,1,1,10,0), datetime(2024,1,1,10,14,59)))"
# 输出：1.00（14 分 59 秒按 15 分钟计）
```

### 2.9 阶段二总验收

```bash
cd backend
uv run python -c "from app.config import get_settings; from app.database import engine; \
  from app.models import User, Bike, Order, Fault, Transaction; from app.schemas import RegisterRequest; \
  from app.services import calc_fee, haversine_km, find_nearby_bikes, heatmap_data; \
  from app.core import hash_password, create_access_token, get_current_user, require_admin; \
  print('all imports ok')"
# 输出：all imports ok
```

---

## 阶段三：API 实现

> 6 个 router 文件 + 1 个 main.py。预估 2 天。

### 3.1 `backend/app/routers/__init__.py`

```python
from fastapi import APIRouter
from app.routers import auth, bikes, orders, stats, users

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(bikes.router)
api_router.include_router(orders.router)
api_router.include_router(stats.router)
```

### 3.2 `backend/app/routers/auth.py`

4 个端点：`/auth/register` `/auth/login` `/auth/profile` `/auth/change-password`

```python
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import create_access_token, get_current_user, hash_password, verify_password
from app.database import get_db
from app.models import User
from app.schemas import LoginRequest, RegisterRequest, TokenResponse, UserPublic

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=UserPublic, status_code=201)
async def register(req: RegisterRequest, db: Annotated[AsyncSession, Depends(get_db)]):
    if (await db.execute(select(User).where(User.username == req.username))).scalar_one_or_none():
        raise HTTPException(409, "用户名已存在")
    user = User(username=req.username, password=hash_password(req.password), phone=req.phone)
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


@router.post("/login", response_model=TokenResponse)
async def login(req: LoginRequest, db: Annotated[AsyncSession, Depends(get_db)]):
    user = (await db.execute(select(User).where(User.username == req.username))).scalar_one_or_none()
    if not user or not verify_password(req.password, user.password):
        raise HTTPException(401, "用户名或密码错误")
    return TokenResponse(access_token=create_access_token(str(user.user_id)))


@router.get("/profile", response_model=UserPublic)
async def profile(user: Annotated[User, Depends(get_current_user)]):
    return user


@router.post("/change-password", status_code=204)
async def change_password(
    body: dict,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    old, new = body.get("old_password"), body.get("new_password")
    if not old or not new or not verify_password(old, user.password):
        raise HTTPException(400, "原密码错误")
    user.password = hash_password(new)
    db.add(user)
    await db.commit()
```

### 3.3 `backend/app/routers/users.py`

6 个端点：`/users/balance` `/users/recharge` `/users/transactions` `/users/list` `/users/{id}` `/users/{id}/orders`

要点：
- `balance` / `recharge` / `transactions` 用 `get_current_user`
- `list` / `{id}` / `{id}/orders` 用 `require_admin`
- `recharge` 调用 `CALL sp_user_recharge(:uid, :amt)`，或在 Python 层 `UPDATE + INSERT`

### 3.4 `backend/app/routers/bikes.py`

4 个端点：`/bikes/nearby` `/bikes/{id}` `/bikes/{id}/history` `/bikes/status-summary`

- `nearby` 接收 `lat` `lng` `radius`（默认 2km），调用 `services.find_nearby_bikes`
- `history` 分页（`limit` `offset`），返回该车历史订单
- `status-summary` 直接查 `v_bike_status_summary` 视图

### 3.5 `backend/app/routers/orders.py`

5 个端点：`/orders`（POST 开始）/ `/orders/{id}/complete`（POST 结束）/ `/orders/current` / `/orders/history` / `/orders/{id}`

**开始骑行**关键代码：
```python
@router.post("", response_model=OrderPublic, status_code=201)
async def start(req: StartOrderRequest, user: Annotated[User, Depends(get_current_user)],
                db: Annotated[AsyncSession, Depends(get_db)]):
    bike = await db.get(Bike, req.bike_id)
    if not bike or bike.status != 0:
        raise HTTPException(400, "车辆不可用")
    order_id = uuid.uuid4().hex
    order = Order(
        order_id=order_id, user_id=user.user_id, bike_id=req.bike_id,
        start_time=datetime.utcnow(), start_x=bike.current_x, start_y=bike.current_y,
    )
    bike.status = 1  # 骑行中
    db.add_all([order, bike])
    await db.commit()
    await db.refresh(order)
    return order
```

**结束骑行**关键代码：
```python
@router.post("/{order_id}/complete", response_model=OrderPublic)
async def complete(order_id: str, req: CompleteOrderRequest,
                   user: Annotated[User, Depends(get_current_user)],
                   db: Annotated[AsyncSession, Depends(get_db)]):
    order = await db.get(Order, order_id)
    if not order or order.user_id != user.user_id:
        raise HTTPException(404, "订单不存在")
    if order.status != 0:
        raise HTTPException(400, "订单已结束")
    fee = calc_fee(order.start_time, datetime.utcnow())
    order.end_time = datetime.utcnow()
    order.end_x, order.end_y = req.end_x, req.end_y
    order.status = 1
    bike = await db.get(Bike, order.bike_id)
    bike.current_x, bike.current_y, bike.status, bike.total_rides = req.end_x, req.end_y, 0, bike.total_rides + 1
    user.balance -= fee
    db.add(Transaction(user_id=user.user_id, amount=-fee, type=2, related_id=order_id))
    db.add_all([order, bike, user])
    await db.commit()
    # 可选：故障报修
    if req.fault_description:
        db.add(Fault(bike_id=order.bike_id, user_id=user.user_id, description=req.fault_description))
        await db.commit()
    return order
```

### 3.6 `backend/app/routers/stats.py`

5 个端点：`/stats/heatmap` `/stats/daily` `/stats/overview` `/stats/user-tracks` `/stats/bike-tracks/{id}`

- `heatmap` 调 `services.heatmap_data(db, date_str)`
- `daily` 查 `v_daily_order_stats`
- `overview` 聚合：用户数 / 车辆数 / 今日订单数 / 待处理故障数
- `tracks` 返回经纬度点列表（user-tracks = 当前用户最近 N 订单的起止点）

### 3.7 `backend/app/main.py`

```python
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.database import init_db
from app.routers import api_router

settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI):
    await init_db()
    yield


app = FastAPI(
    title="BikeDBMS",
    version="0.1.0",
    description="共享单车数据库管理系统 API",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],       # 生产环境应限定域名
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router)


@app.get("/health")
async def health():
    return {"status": "ok"}
```

### 3.8 阶段三总验收

```bash
cd backend
uv run uvicorn app.main:app --reload --port 8000
# 浏览器访问 http://localhost:8000/docs，看到 25 个接口且无 5xx
```

---

## 阶段四：数据初始化与导入

> 1 个 init_db.py + 手动抽查。预估 0.5 天。

### 4.1 `backend/scripts/init_db.py`

```python
import asyncio
import csv
from pathlib import Path

import asyncpg

from app.config import get_settings

settings = get_settings()
SQL_DIR = Path(__file__).parent.parent / "sql"
DATA_FILE = Path(__file__).parent.parent.parent / "data" / "mobike_shanghai_sample_updated.csv"


async def execute_sql_file(conn: asyncpg.Connection, path: Path) -> None:
    sql = path.read_text(encoding="utf-8")
    await conn.execute(sql)
    print(f"  executed: {path.name}")


async def run_sql_scripts() -> None:
    print("==> 执行 SQL 脚本")
    conn = await asyncpg.connect(settings.database_url.replace("+asyncpg", ""))
    try:
        for f in ["schema.sql", "triggers.sql", "procedures.sql", "views.sql"]:
            await execute_sql_file(conn, SQL_DIR / f)
    finally:
        await conn.close()


async def import_orders() -> None:
    """CSV 列：orderid, userid, bikeid, start_time, end_time, start_x, start_y, end_x, end_y, track"""
    print("==> 导入 CSV（约 76 万行，分批 INSERT）")
    conn = await asyncpg.connect(settings.database_url.replace("+asyncpg", ""))
    try:
        # 清空旧数据（幂等）
        await conn.execute("TRUNCATE orders RESTART IDENTITY;")

        batch: list[asyncpg.Record] = []
        BATCH_SIZE = 5000

        with DATA_FILE.open(encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for i, row in enumerate(reader, 1):
                batch.append((
                    row["orderid"], int(row["userid"]), row["bikeid"],
                    row["start_time"], row["end_time"],
                    float(row["start_x"]), float(row["start_y"]),
                    float(row["end_x"]) if row["end_x"] else None,
                    float(row["end_y"]) if row["end_y"] else None,
                    row.get("track"),
                    1 if row["end_time"] else 0,
                ))
                if len(batch) >= BATCH_SIZE:
                    await conn.executemany("""
                        INSERT INTO orders(order_id,user_id,bike_id,start_time,end_time,
                                           start_x,start_y,end_x,end_y,track,status)
                        VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)
                        ON CONFLICT DO NOTHING
                    """, batch)
                    print(f"  ... 已导入 {i} 行")
                    batch.clear()

            if batch:
                await conn.executemany("""
                    INSERT INTO orders(order_id,user_id,bike_id,start_time,end_time,
                                       start_x,start_y,end_x,end_y,track,status)
                    VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)
                    ON CONFLICT DO NOTHING
                """, batch)
                print(f"  ... 已导入 {i} 行")
    finally:
        await conn.close()


async def main() -> None:
    await run_sql_scripts()
    await import_orders()
    print("==> 完成")


if __name__ == "__main__":
    asyncio.run(main())
```

**验收**：
```bash
cd backend
uv run python scripts/init_db.py
psql -U bikemanager -d bikedatabase -c "SELECT COUNT(*) FROM orders;"
# 输出：约 760000（与原始 CSV 行数一致）
```

### 4.2 触发器抽查（手工链路）

```sql
-- 准备数据
INSERT INTO users(username, password, balance) VALUES ('demo', 'x', 5.0)
  RETURNING user_id;   -- 假设 = 1
INSERT INTO bikes(bike_id, current_x, current_y, status)
  VALUES ('BIKE_DEMO', 121.5, 31.2, 0);

-- 1) 余额不足场景：预期 RAISE EXCEPTION
UPDATE users SET balance = 0.5 WHERE user_id = 1;
INSERT INTO orders(order_id,user_id,bike_id,start_time,start_x,start_y)
VALUES ('O_TEST_FAIL', 1, 'BIKE_DEMO', now(), 121.5, 31.2);  -- 应失败

-- 2) 正常开始骑行
UPDATE users SET balance = 5.0 WHERE user_id = 1;
INSERT INTO orders(order_id,user_id,bike_id,start_time,start_x,start_y)
VALUES ('O_TEST_OK', 1, 'BIKE_DEMO', now(), 121.5, 31.2);
SELECT * FROM bikes WHERE bike_id = 'BIKE_DEMO';   -- status 应 = 1

-- 3) 结束订单（触发 trigger_after_order_complete）
UPDATE orders SET end_time = now() + interval '20 minute',
                  end_x = 121.6, end_y = 31.3, status = 1
WHERE order_id = 'O_TEST_OK';
SELECT balance FROM users WHERE user_id = 1;        -- 应扣 2 元（20 分钟 = 2 个 15 分钟单位）
SELECT * FROM transactions WHERE related_id = 'O_TEST_OK';  -- 应有 1 条 type=2 流水
SELECT status, current_x FROM bikes WHERE bike_id = 'BIKE_DEMO';  -- status=0, x=121.6
```

---

## 阶段五：API 与触发器验证

> 启动 + 接口冒烟 + pytest + 性能。预估 1 天。

### 5.1 启动服务

```bash
cd backend
uv run uvicorn app.main:app --reload --port 8000
```

浏览器访问 [http://localhost:8000/docs](http://localhost:8000/docs)：
- 应看到 25 个接口
- 顶部标题为 `BikeDBMS`
- 左侧分 5 个 tag（auth / users / bikes / orders / stats）

### 5.2 接口冒烟测试（用 httpie 或 curl）

```bash
# 注册
http POST :8000/auth/register username=test1 password=test123 phone=13800000000

# 登录拿 token
TOKEN=$(http POST :8000/auth/login username=test1 password=test123 | jq -r .access_token)

# 充值
http POST :8000/users/recharge amount=100.0 Authorization:"Bearer $TOKEN"

# 查看余额
http GET :8000/users/balance Authorization:"Bearer $TOKEN"

# 查附近车辆
http GET ":8000/bikes/nearby?lat=121.5&lng=31.2&radius=2" Authorization:"Bearer $TOKEN"

# 开始骑行
http POST :8000/orders bike_id=BIKE_DEMO Authorization:"Bearer $TOKEN"

# 结束骑行
http POST :8000/orders/O_TEST_OK/complete end_x=121.6 end_y=31.3 Authorization:"Bearer $TOKEN"
```

**验收**：上述 6 条命令全部 2xx。

### pytest测试
这一部分具体的测试尚且没有确定，之后再讨论

### 5.4 性能抽查

```bash
# 安装 wrk 或使用 hey
hey -n 500 -c 50 ":8000/bikes/nearby?lat=121.5&lng=31.2&radius=2" \
    -H "Authorization: Bearer $TOKEN"
hey -n 500 -c 50 ":8000/stats/heatmap?date=2016-08-01" \
    -H "Authorization: Bearer $TOKEN"
```

**验收**：
- `/bikes/nearby` 平均延迟 < 200ms
- `/stats/heatmap` 平均延迟 < 300ms（含网格聚合）

如果达不到，检查：
1. `idx_bikes_location` 索引是否生效（`EXPLAIN ANALYZE`）
2. 网格聚合的 `grid_size` 是否过小（导致分组数爆炸）

### 5.5 阶段五总验收 Checklist

- [ ] `/docs` 页面打开正常，列出 25 个接口
- [ ] 6 条冒烟测试全过
- [ ] pytest 全部用例通过（目标覆盖率：services.py ≥ 80%）
- [ ] 触发器 4 个场景全部符合预期（余额不足、车辆故障、报修加分、修复重置）
- [ ] 性能抽查达标

---

## 附录 A：文件交付清单

| 路径 | 行数估计 | 状态 |
|------|---------|------|
| `backend/pyproject.toml` | ~25 | 待生成 |
| `backend/.env.example` | ~10 | 待生成 |
| `backend/.env` | ~10 | 待生成（不入 git） |
| `backend/app/__init__.py` | 1 | 已存在 |
| `backend/app/main.py` | ~40 | 阶段三 |
| `backend/app/config.py` | ~20 | 阶段二 |
| `backend/app/database.py` | ~30 | 阶段二 |
| `backend/app/core.py` | ~70 | 阶段二 |
| `backend/app/models.py` | ~80 | 阶段二 |
| `backend/app/schemas.py` | ~90 | 阶段二 |
| `backend/app/services.py` | ~80 | 阶段二 |
| `backend/app/routers/__init__.py` | ~10 | 阶段三 |
| `backend/app/routers/auth.py` | ~60 | 阶段三 |
| `backend/app/routers/users.py` | ~80 | 阶段三 |
| `backend/app/routers/bikes.py` | ~70 | 阶段三 |
| `backend/app/routers/orders.py` | ~110 | 阶段三 |
| `backend/app/routers/stats.py` | ~70 | 阶段三 |
| `backend/sql/schema.sql` | ~70 | 阶段一 |
| `backend/sql/triggers.sql` | ~100 | 阶段一 |
| `backend/sql/procedures.sql` | ~120 | 阶段一 |
| `backend/sql/views.sql` | ~50 | 阶段一 |
| `backend/scripts/init_db.py` | ~80 | 阶段四 |
| `backend/tests/conftest.py` | ~50 | 阶段五 |
| `backend/tests/test_*.py` × 6 | ~60 ea | 阶段五 |

**总文件数**：~25 个，总代码量 ~1700 行（含 SQL）。

---

## 代码规范

> 已经与项目所有者对齐，正式生效。下面条目是动手写代码时的强约束。

### A. 命名与文件组织

- **模块命名**：snake_case 文件名，本项目统一为单文件 `services.py`，所有业务函数集中在内
- **类命名**：PascalCase（`User`、`OrderPublic`）；Pydantic schema 以用途后缀（`Request` / `Response` / `Public`）结尾
- **函数命名**：动词开头（`create_access_token`、`find_nearby_bikes`、`calc_fee`）；布尔返回用 `is_` / `has_` / `can_` 前缀
- **常量**：模块顶层 `UPPER_SNAKE_CASE`（如 `MAX_RECHARGE = 10000`）

### B. 类型注解

- **函数签名必须标注**：所有 `def` 的参数与返回值都要写类型（包括 `-> None`）
- **可选/可空**：用 `X | None`（PEP 604），不用 `Optional[X]`
- **泛型容器**：用 `list[X]`、`dict[K, V]`，不用 `List[X]`、`Dict[K, V]`（Python 3.9+）
- **第三方库无类型时**：用 `from typing import Any as _Any`，并在最小作用域内使用
- **SQLModel 模型字段**：`int | None = Field(default=None, primary_key=True)`（明确标 `| None` 表示 SERIAL 自增）

### C. 错误处理

- **业务校验失败**：抛 `HTTPException(status_code=4xx, detail="...")`，不要返回 `{"error": ...}` JSON
- **数据库异常**：让 SQLAlchemy/asyncpg 的异常自然向上抛，由 FastAPI 全局异常处理转 500
- **关键边界值**：余额不足、车辆状态非 0、订单已结束——这三类必须给出**精确的中文错误文案**，与触发器 / 存储过程里的 `RAISE EXCEPTION` 文案一致
- **不吞异常**：禁止 `except: pass`，即使吞也要写明理由并 `logger.warning(...)`

### D. 日志

- **库**：使用 [loguru](https://github.com/Delgan/loguru)，不用 stdlib logging
- **文件划分**：按日期（`{YYYY-MM-DD}`）+ 级别（`DEBUG` / `INFO` / `WARNING` / `ERROR`）分别落到 `logs/{date}/{level}.log`
- **初始化位置**：`app/main.py` 启动时一次性 `logger.add(...)` 配置多个 sink
- **使用**：`from loguru import logger`，直接 `logger.info("...")` / `logger.exception("...")`
- **禁止**：把敏感信息（密码、token、身份证）写入日志

### E. 注释与文档字符串

- **模块顶部**：每个文件顶部一行 docstring 说明职责（已在 proposal.md 中给出）
- **公开函数**：用 Google 风格 docstring 写 Args / Returns / Raises
- **内部函数**：可省略 docstring，但**所有非显然的 SQL / 算法**必须有 1~2 行注释解释为什么这样做
- **TODO 标记**：`# TODO(username): 说明` 格式，便于后续追踪

### F. 数据库访问

- **统一走 SQLModel ORM**：不在 `routers/` 里直接写 SQL
- **复杂查询放 `services.py`**：routers 只调用 services 函数，不直接碰 `db.execute()`
- **N+1 防范**：列表接口用 `selectinload` / `joinedload` 预加载关联对象
- **事务边界**：单次 `await db.commit()` 在 service 层完成；不要让 router 跨多次 commit

### G. ruff 与 mypy 守门

- **CI / 提交前**：`ruff check . && ruff format --check . && mypy app/` 三件套必须全过
- **不允许 `# type: ignore`**：除非有明确注释说明绕过原因
- **不允许 `# noqa`**：ruff 规则如果误报，宁可 `ignore = [...]` 配在 pyproject.toml

---

## 附录：loguru 初始化片段（阶段二 §2.1 依赖安装时同步引入）

```bash
uv add loguru
```

`backend/app/main.py` 启动时：

```python
import sys
from datetime import datetime
from pathlib import Path

from loguru import logger

LOG_DIR = Path(__file__).parent.parent / "logs"
LOG_DIR.mkdir(exist_ok=True)

# 控制台：INFO 及以上
logger.add(sys.stderr, level="INFO", enqueue=True)

# 文件：按日期与级别分流，rotation=每天 00:00，retention=14 天
for level in ("DEBUG", "INFO", "WARNING", "ERROR"):
    logger.add(
        LOG_DIR / "{date}" / f"{level}.log",
        level=level,
        rotation="00:00",
        retention="14 days",
        encoding="utf-8",
        enqueue=True,
        filter=lambda record, lvl=level: record["level"].name == lvl,
        format="{time:YYYY-MM-DD HH:mm:ss} | {level:<8} | {name}:{function}:{line} | {message}",
    )
```
