"""认证工具：pbkdf2 密码哈希 + HMAC 签名 token。

不引入第三方依赖（bcrypt/pyjwt），满足毕设单机演示与教学场景。
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time

from app.utils.logger import get_logger

logger = get_logger(__name__)

# 生产环境可通过环境变量覆盖
_SECRET = os.environ.get("CAMPUSRAG_SECRET", "campus-rag-thesis-secret")
_TOKEN_TTL = 7 * 24 * 3600  # token 有效期 7 天


def hash_password(password: str) -> str:
    """pbkdf2 哈希，格式：pbkdf2$<iterations>$<salt_hex>$<hash_hex>。"""
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000)
    return f"pbkdf2$100000${salt}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """校验密码与存储哈希是否匹配。"""
    try:
        _, iters, salt, hash_hex = stored.split("$")
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(iters))
        return hmac.compare_digest(digest.hex(), hash_hex)
    except (ValueError, AttributeError):
        return False


def _sign(payload: str) -> str:
    return hmac.new(_SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()


def create_token(user_id: int) -> str:
    """生成 token：<uid>.<过期时间戳>.<签名>。"""
    exp = int(time.time()) + _TOKEN_TTL
    payload = f"{user_id}.{exp}"
    return f"{payload}.{_sign(payload)}"


def parse_token(token: str) -> int | None:
    """校验 token，合法返回 user_id，否则 None。"""
    try:
        uid_str, exp_str, sig = token.split(".")
        payload = f"{uid_str}.{exp_str}"
        if not hmac.compare_digest(_sign(payload), sig):
            return None
        if int(exp_str) < time.time():
            return None
        return int(uid_str)
    except (ValueError, TypeError):
        return None
