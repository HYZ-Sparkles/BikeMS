"""注册 / 重置管理员账号（系统不提供管理员注册入口，见 README）。

用法（在 backend/ 下）：
    uv run python scripts/register_admin.py --username admin --password admin123

已存在同名用户时重置其密码并提升为管理员。
"""

import argparse
import asyncio

from sqlalchemy import select

from bikems.core import hash_password
from bikems.database import AsyncSessionLocal
from bikems.models import User
from bikems.timeutil import utcnow_naive


async def main(username: str, password: str) -> None:
    async with AsyncSessionLocal() as db:
        user = (
            await db.execute(select(User).where(User.username == username))
        ).scalar_one_or_none()
        if user is None:
            db.add(User(username=username, password=hash_password(password), role=1))
            action = "created"
        else:
            user.password = hash_password(password)
            user.role = 1
            user.pwd_changed_at = utcnow_naive()
            action = "reset"
        await db.commit()
    print(f"admin '{username}' {action}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="注册/重置 BikeMS 管理员")
    parser.add_argument("--username", default="admin")
    parser.add_argument("--password", default="admin123")
    args = parser.parse_args()
    if not (3 <= len(args.username) <= 20):
        raise SystemExit("用户名须 3~20 字符")
    if len(args.password) < 6:
        raise SystemExit("密码至少 6 位")
    asyncio.run(main(args.username, args.password))
