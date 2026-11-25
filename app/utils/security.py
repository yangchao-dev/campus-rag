"""密码哈希工具。

直接使用 bcrypt 库，绕开 passlib 与 bcrypt 4.x 的 `__about__` 兼容告警。
密码存储格式为标准 bcrypt（$2b$...），可直接被其他语言/框架校验。
"""

from __future__ import annotations

import bcrypt

ROUNDS = 12


def hash_password(raw: str) -> str:
    """生成 bcrypt 哈希。"""
    salt = bcrypt.gensalt(rounds=ROUNDS)
    return bcrypt.hashpw(raw.encode("utf-8"), salt).decode("utf-8")


def verify_password(raw: str, hashed: str) -> bool:
    """校验明文与哈希是否匹配。"""
    try:
        return bcrypt.checkpw(raw.encode("utf-8"), hashed.encode("utf-8"))
    except (ValueError, TypeError):
        return False
