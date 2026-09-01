"""SQL 脚本装载：schema → seed → 触发器 → 存储过程 → 视图，按固定顺序执行。

init_db（工单 03 起）与测试基座共用本装载器。triggers.sql / views.sql
随后续工单逐步补齐，不存在的文件跳过。
"""

from pathlib import Path

import asyncpg

SQL_DIR = Path(__file__).resolve().parents[2] / "sql"

ORDERED_SQL_FILES = ("schema.sql", "seed.sql", "triggers.sql", "procedures.sql", "views.sql")

# 配置种子单独暴露：测试基座每测复位 app_config / app_state 时单独重放（幂等 upsert）
SEED_SQL_FILE = "seed.sql"


def existing_sql_files() -> list[Path]:
    """按执行顺序返回当前存在的 SQL 脚本路径。"""
    return [path for path in (SQL_DIR / name for name in ORDERED_SQL_FILES) if path.is_file()]


def seed_sql() -> str:
    """配置种子脚本内容（schema 重建后与每测复位共用）。"""
    return (SQL_DIR / SEED_SQL_FILE).read_text(encoding="utf-8")


async def apply_all(conn: asyncpg.Connection) -> None:
    """在给定连接上按序执行现存 SQL 脚本（脚本自身 DROP+CREATE，幂等重建）。"""
    for path in existing_sql_files():
        await conn.execute(path.read_text(encoding="utf-8"))
