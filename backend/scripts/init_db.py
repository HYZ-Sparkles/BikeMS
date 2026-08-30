"""数据库初始化脚本。

按顺序执行：
1. ``sql/schema.sql``     —— 5 张表 + 索引 + CHECK 约束
2. ``sql/triggers.sql``   —— 4 个触发器
3. ``sql/procedures.sql`` —— 5 个存储过程 / 函数
4. ``sql/views.sql``      —— 5 个视图
5. 导入 ``data/mobike_shanghai_sample_updated.csv`` 到 ``orders`` 表
6. 派生 ``users`` 与 ``bikes``：从 orders 提取不重复的 userid 与 bikeid，
   UPSERT 到对应表（balance 默认 0 / status 默认 0、位置取首条订单起点）

使用方式：
    cd backend
    uv run python scripts/init_db.py

注意：
- 该脚本假设使用者有创建 / 重建以上数据库对象的权限。
- 默认会先 TRUNCATE 已有 orders；其他表使用 INSERT...ON CONFLICT。
- 派生用户密码暂用 ``changeme``，提示管理员首次登录后修改。
"""

import asyncio
import csv
from datetime import datetime
from pathlib import Path

import asyncpg

from app.config import get_settings

settings = get_settings()

# 路径
ROOT_DIR = Path(__file__).resolve().parent.parent.parent  # BikeMS/
BACKEND_DIR = Path(__file__).resolve().parent.parent  # backend/
SQL_DIR = BACKEND_DIR / "sql"
DATA_FILE = ROOT_DIR / "data" / "mobike_shanghai_sample_updated.csv"

BATCH_SIZE = 5000  # 单批 INSERT 行数


def _pg_dsn() -> str:
    """从 ``DATABASE_URL`` 剥掉 SQLAlchemy 前缀得到 asyncpg DSN。"""
    url = settings.database_url
    if url.startswith("postgresql+asyncpg://"):
        url = url.replace("postgresql+asyncpg://", "postgresql://", 1)
    return url


async def _execute_sql_file(conn: asyncpg.Connection, path: Path) -> None:
    """读取并执行一个 SQL 文件（整段一次性提交，DDL/DML 都需要）。"""
    sql = path.read_text(encoding="utf-8")
    await conn.execute(sql)


async def run_sql_scripts() -> None:
    """按顺序执行 sql/ 下的 4 个脚本（幂等：先 DROP 所有对象再 CREATE）。"""
    print("==> 执行 SQL 脚本")
    conn = await asyncpg.connect(_pg_dsn())
    try:
        # 幂等清理：删除本项目涉及的表 / 视图 / 函数，让 schema.sql 可以无脑 CREATE
        print("  drop old objects...")
        await conn.execute(
            """
            DROP TABLE IF EXISTS orders, faults, transactions, bikes, users CASCADE;
            DROP VIEW  IF EXISTS v_user_order_stats, v_bike_status_summary,
                           v_daily_order_stats, v_pending_faults, v_user_transactions CASCADE;
            DROP FUNCTION IF EXISTS sp_get_nearby_bikes, sp_get_heatmap_data CASCADE;
            DROP PROCEDURE IF EXISTS sp_user_recharge, sp_start_order, sp_end_order CASCADE;
            """
        )

        for filename in ("schema.sql", "triggers.sql", "procedures.sql", "views.sql"):
            path = SQL_DIR / filename
            if not path.exists():
                print(f"  [WARN] 缺失: {path}")
                continue
            await _execute_sql_file(conn, path)
            print(f"  executed: {filename}")
    finally:
        await conn.close()


def _parse_float(s: str | None) -> float | None:
    """解析浮点（空串返回 None）。"""
    if s is None or s.strip() == "":
        return None
    try:
        return float(s)
    except (ValueError, TypeError):
        return None


def _parse_timestamp(s: str | None) -> datetime | None:
    """CSV 时间格式：``YYYY-MM-DD HH:MM[:SS]``。返回 naive datetime 对象。

    注：asyncpg 会将 naive datetime 视为 UTC；
    由于本批 CSV 均为上海 2016-08 时区，本工作直接视作本地无时区即可。
    """
    if s is None or s.strip() == "":
        return None
    cleaned = s.strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(cleaned, fmt)
        except ValueError:
            continue
    return None


def _scan_csv_for_users_bikes() -> tuple[set[int], dict[str, tuple[float, float]]]:
    """扫描 CSV：返回 (unique user_id set, {bike_id: (first_start_x, first_start_y)})。"""
    users: set[int] = set()
    bikes: dict[str, tuple[float, float]] = {}
    bikes_first_seen: dict[str, str] = {}  # bike_id -> earliest start_time

    with DATA_FILE.open(encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            try:
                uid = int(row["userid"])
            except (ValueError, TypeError):
                continue
            users.add(uid)

            bid = (row.get("bikeid") or "").strip()
            st = _parse_timestamp(row.get("start_time"))
            if not bid or st is None:
                continue
            prev = bikes_first_seen.get(bid)
            if prev is None or st < prev:
                bikes_first_seen[bid] = st
                sx = _parse_float(row.get("start_location_x"))
                sy = _parse_float(row.get("start_location_y"))
                if sx is not None and sy is not None:
                    bikes[bid] = (sx, sy)
    return users, bikes


async def _derive_users_and_bikes(
    conn: asyncpg.Connection,
    users: set[int],
    bikes: dict[str, tuple[float, float]],
) -> None:
    """用预扫描得到的 user/bike 集合填充 users / bikes 表（ON CONFLICT 跳过）。"""
    print(f"==> 派生 users ({len(users)}) / bikes ({len(bikes)})")

    # 先批量插入 users（带临时密码哈希，提示管理员修改）
    user_records = [
        (uid, f"u_{uid}", "$2b$12$placeholderplaceholderplaceholderplaceho", 0, 100, 0)
        for uid in users
    ]
    if user_records:
        await conn.executemany(
            """
            INSERT INTO users(user_id, username, password, balance, credit, role)
            VALUES($1, $2, $3, $4, $5, $6)
            ON CONFLICT (user_id) DO NOTHING
            """,
            user_records,
        )

    # bikes：取首条订单起点为初始位置
    bike_records = [
        (bid, 0, x, y, 0) for bid, (x, y) in bikes.items()
    ]
    if bike_records:
        await conn.executemany(
            """
            INSERT INTO bikes(bike_id, status, current_x, current_y, total_rides)
            VALUES($1, $2, $3, $4, $5)
            ON CONFLICT (bike_id) DO NOTHING
            """,
            bike_records,
        )

    # 同步：orders 中已存在的字段触发 trigger_after_order_complete? 安全起见，再次校验
    # （首次导入时 orders 仍为空，本步实际无影响；保留为防御性代码）
    await conn.execute(
        """
        UPDATE bikes SET last_maintenance = NULL WHERE last_maintenance IS NULL
        """
    )

    # 关键：派生时显式 INSERT 了 user_id，未经过 SERIAL；推进 users_user_id_seq 至最大值，
    # 确保后续插入新用户时 SERIAL 不会撞 1..max(id)
    await conn.execute(
        """
        SELECT setval(pg_get_serial_sequence('users', 'user_id'),
                      GREATEST((SELECT MAX(user_id) FROM users), 1));
        """
    )


async def import_orders() -> None:
    """导入 CSV（约 10 万行；分批 INSERT，使用 ON CONFLICT 跳过重复 order_id）。

    历史数据导入期间临时禁用 4 个触发器，导入完成后恢复——避免用户余额和单车状态
    在回放时被 trigger 阻断。运行期业务接口不受影响。
    """
    print(f"==> 导入 CSV: {DATA_FILE.name}")
    if not DATA_FILE.exists():
        print(f"  [ERROR] 数据文件不存在: {DATA_FILE}")
        return

    conn = await asyncpg.connect(_pg_dsn())
    try:
        # 幂等清空
        await conn.execute("TRUNCATE orders RESTART IDENTITY CASCADE;")

        # 临时禁用 4 个业务触发器（FK 触发器由 users/bikes 预先填充后即可通过）
        await conn.execute(
            """
            ALTER TABLE orders DISABLE TRIGGER trigger_before_order_insert;
            ALTER TABLE orders DISABLE TRIGGER trigger_after_order_complete;
            ALTER TABLE faults DISABLE TRIGGER trigger_after_fault_report;
            ALTER TABLE faults DISABLE TRIGGER trigger_after_fault_fix;
            """
        )

        try:
            batch: list[tuple] = []
            total = 0
            with DATA_FILE.open(encoding="utf-8") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    end_time = _parse_timestamp(row.get("end_time"))
                    batch.append(
                        (
                            row.get("orderid", "").strip() or None,
                            int(row["userid"]),
                            row.get("bikeid", "").strip() or None,
                            _parse_timestamp(row.get("start_time")),
                            end_time,
                            _parse_float(row.get("start_location_x")),
                            _parse_float(row.get("start_location_y")),
                            _parse_float(row.get("end_location_x")),
                            _parse_float(row.get("end_location_y")),
                            row.get("track"),
                            1 if end_time else 0,  # 已完成/进行中
                        )
                    )
                    if len(batch) >= BATCH_SIZE:
                        await conn.executemany(
                            """
                            INSERT INTO orders(
                                order_id, user_id, bike_id,
                                start_time, end_time,
                                start_x, start_y, end_x, end_y,
                                track, status
                            ) VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)
                            ON CONFLICT (order_id) DO NOTHING
                            """,
                            batch,
                        )
                        total += len(batch)
                        batch.clear()
                        print(f"  ... 已导入 {total} 行")

                if batch:
                    await conn.executemany(
                        """
                        INSERT INTO orders(
                            order_id, user_id, bike_id,
                            start_time, end_time,
                            start_x, start_y, end_x, end_y,
                            track, status
                        ) VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)
                        ON CONFLICT (order_id) DO NOTHING
                        """,
                        batch,
                    )
                    total += len(batch)
                    print(f"  ... 已导入 {total} 行")
        finally:
            # 恢复 4 个业务触发器（无论成功失败）
            await conn.execute(
                """
                ALTER TABLE orders ENABLE TRIGGER trigger_before_order_insert;
                ALTER TABLE orders ENABLE TRIGGER trigger_after_order_complete;
                ALTER TABLE faults ENABLE TRIGGER trigger_after_fault_report;
                ALTER TABLE faults ENABLE TRIGGER trigger_after_fault_fix;
                """
            )
            print("  triggers re-enabled")
    finally:
        await conn.close()


async def main() -> None:
    print(f"DSN: {_pg_dsn()}")
    await run_sql_scripts()

    # 1) 先扫描 CSV，预先填充 users / bikes（让 FK 约束在 CSV 导入时能通过）
    print("==> 扫描 CSV 收集 user_id / bike_id")
    users, bikes = _scan_csv_for_users_bikes()

    conn = await asyncpg.connect(_pg_dsn())
    try:
        await _derive_users_and_bikes(conn, users, bikes)
    finally:
        await conn.close()

    # 2) 再导入 orders（期间禁用 4 个业务触发器即可；FK 由 users/bikes 已就绪而通过）
    await import_orders()

    print("==> 完成")


if __name__ == "__main__":
    asyncio.run(main())
