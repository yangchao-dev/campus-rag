"""数据库初始化脚本：建表 + 默认用户。

用法：
    python scripts/init_db.py            # 建表（幂等）
    python scripts/init_db.py --drop     # 先删表再建（清空数据）
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.core.config import get_settings  # noqa: E402
from app.core.database import SessionLocal, engine, init_db  # noqa: E402
from app.models.entities import Base, User  # noqa: E402
from app.utils.logger import get_logger  # noqa: E402
from app.utils.security import hash_password  # noqa: E402

logger = get_logger("init_db")


def seed_users() -> None:
    """写入管理员与演示学生账号。"""
    db = SessionLocal()
    try:
        presets = [
            ("admin", "admin123", "系统管理员", "admin"),
            ("student", "student123", "演示学生", "student"),
        ]
        created = 0
        for username, pwd, real_name, role in presets:
            if db.query(User).filter(User.username == username).first():
                continue
            db.add(
                User(
                    username=username,
                    password_hash=hash_password(pwd),
                    real_name=real_name,
                    role=role,
                    status=1,
                )
            )
            created += 1
            print(f"  + 用户 {username} / {pwd}（{role}）")
        db.commit()
        if created == 0:
            print("  用户已存在，跳过")
    finally:
        db.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="初始化数据库")
    parser.add_argument("--drop", action="store_true", help="先删除所有表")
    args = parser.parse_args()

    settings = get_settings()
    print("=" * 60)
    print(f" 数据库：{settings.sqlite_abs_path}")
    print("=" * 60)

    if args.drop:
        print("[1/3] 删除现有表…")
        Base.metadata.drop_all(bind=engine)

    print("[2/3] 创建表结构…")
    for name in sorted(Base.metadata.tables.keys()):
        print(f"  - {name}")
    init_db()

    print("[3/3] 写入初始用户…")
    seed_users()

    print("\n完成。接下来：")
    print("  python scripts/verify_mvp.py --no-llm   # 验证检索链路")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
