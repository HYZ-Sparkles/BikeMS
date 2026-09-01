"""一键初始化主库：重建 → 导入历史订单 → 注册管理员（工单 03）。

可重复执行：幂等 = 每次全量重建再导入。

用法（在 backend/ 下）：
    uv run python scripts/init_db.py
    uv run python scripts/init_db.py --csv <路径> --admin-username admin --admin-password admin123
"""

import argparse
import asyncio
import time
from pathlib import Path

import asyncpg

from bikems.config import postgres_dsn
from bikems.initdb import import_history, rebuild_database, register_admin

_REPO_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_CSV = _REPO_ROOT / "data" / "mobike_shanghai_sample_updated.csv"

_DSN = postgres_dsn()


async def main(csv_path: Path, admin_username: str, admin_password: str) -> None:
    started = time.perf_counter()
    conn = await asyncpg.connect(_DSN)
    try:
        await rebuild_database(conn)
        summary = await import_history(conn, csv_path)
        await register_admin(conn, admin_username, admin_password)
    finally:
        await conn.close()

    print(
        f"CSV 读入 {summary['rows_read']} 行："
        f"哨兵终点丢弃 {summary['dropped_sentinel']}、超速丢弃 {summary['dropped_overspeed']}"
        f"（两规则重叠 {summary['dropped_overlap']}）"
    )
    print(
        f"导入订单 {summary['orders']}、派生用户 {summary['users']}、派生车辆 {summary['bikes']}，"
        f"管理员 '{admin_username}' 就绪，总耗时 {time.perf_counter() - started:.1f}s"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="BikeMS 一键初始化：重建 + 历史导入 + 管理员")
    parser.add_argument("--csv", type=Path, default=_DEFAULT_CSV, help="历史订单 CSV 路径")
    parser.add_argument("--admin-username", default="admin")
    parser.add_argument("--admin-password", default="admin123")
    args = parser.parse_args()
    # 与 scripts/register_admin.py 同一约束，避免注册出违反校验的管理员
    if not (3 <= len(args.admin_username) <= 20):
        raise SystemExit("用户名须 3~20 字符")
    if len(args.admin_password) < 6:
        raise SystemExit("密码至少 6 位")
    if not args.csv.is_file():
        raise SystemExit(f"CSV 不存在：{args.csv}")
    asyncio.run(main(args.csv, args.admin_username, args.admin_password))
