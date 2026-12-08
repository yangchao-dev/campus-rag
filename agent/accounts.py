"""账号体系：注册、登录、令牌校验、角色。

设计取舍
--------
1. **注册必须对得上学籍**：填的学号 + 姓名要和 `students` 表完全一致才能建号。
   校园系统不能开放注册——否则任何人都能编个学号进来，查不到数据还占坑。

2. **不引第三方依赖**：密码用 hashlib.pbkdf2_hmac(sha256, 10 万次) 加盐哈希，
   令牌用 hmac-sha256 自己签。这两个都是标准库，部署时少装两个包。
   （与 campus-rag/app/core/security.py 同一套思路，这里独立实现是为了
    让 campus-agent 不依赖 campus-rag 的 logger/配置。）

3. **令牌密钥落盘**：不写在代码里。优先读环境变量 CAMPUS_SECRET，
   没有就生成一次存到 data/.secret_key——保证重启后已发出的令牌不失效，
   又不会把密钥提交进 Git。

4. **登录失败限流**：同一账号连续错 5 次锁 60 秒，挡掉最朴素的撞库。
   进程内字典即可，多 worker 部署时应换成 Redis。
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import time
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent
DB = BASE / "data" / "campus.db"
SECRET_FILE = BASE / "data" / ".secret_key"

TOKEN_TTL = int(os.getenv("CAMPUS_TOKEN_TTL", str(7 * 24 * 3600)))   # 令牌 7 天
MIN_PWD_LEN = 6
MAX_PWD_LEN = 64
FAIL_LIMIT = 5                     # 连续失败次数上限
LOCK_SECONDS = 60                  # 超限后锁定时间

# 这几个是撞库脚本第一批就试的，校园系统里出现率也不低，直接拦掉
WEAK_PASSWORDS = {"123456", "654321", "111111", "000000", "abc123", "password", "qwerty"}


class AuthError(Exception):
    """业务层可预期的认证错误，路由里转成 400/401 返回给前端。"""


# ==========================================================================
# 存储
# ==========================================================================

def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB, timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


def init_schema() -> None:
    """建表（幂等，含存量库字段迁移）。users 与学籍库同库不同表，学生画像仍在 students 里。"""
    with _conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id       INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id    TEXT UNIQUE,
                account       TEXT UNIQUE NOT NULL,
                display_name  TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                role          TEXT NOT NULL DEFAULT 'student',
                created_at    TEXT,
                last_login    TEXT
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_users_account ON users(account)")

        # 老库升级：token_version 用来让「改密码后旧令牌立刻失效」，
        # pwd_changed_at 只是给人看的审计信息。
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)")}
        if "token_version" not in cols:
            conn.execute("ALTER TABLE users ADD COLUMN token_version INTEGER NOT NULL DEFAULT 0")
        if "pwd_changed_at" not in cols:
            conn.execute("ALTER TABLE users ADD COLUMN pwd_changed_at TEXT")


def _row_to_user(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    return {
        "user_id": row["user_id"],
        "student_id": row["student_id"],
        "account": row["account"],
        "display_name": row["display_name"],
        "role": row["role"],
    }


# ==========================================================================
# 密码与令牌
# ==========================================================================

def hash_password(password: str) -> str:
    """pbkdf2 加盐哈希，格式：pbkdf2$迭代次数$盐$哈希。"""
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000)
    return f"pbkdf2$100000${salt}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, iters, salt, hash_hex = stored.split("$")
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(iters))
        return hmac.compare_digest(digest.hex(), hash_hex)
    except (ValueError, AttributeError):
        return False


def _secret() -> bytes:
    env = os.getenv("CAMPUS_SECRET", "").strip()
    if env:
        return env.encode()
    if SECRET_FILE.exists():
        return SECRET_FILE.read_bytes()
    SECRET_FILE.parent.mkdir(parents=True, exist_ok=True)
    key = secrets.token_bytes(32)
    SECRET_FILE.write_bytes(key)
    try:                                   # 尽量收紧权限（Windows 上无效也不报错）
        SECRET_FILE.chmod(0o600)
    except OSError:
        pass
    return key


def _sign(payload: str) -> str:
    return hmac.new(_secret(), payload.encode(), hashlib.sha256).hexdigest()


def make_token(user_id: int, version: int = 0) -> str:
    """令牌格式：<uid>.<过期时间戳>.<版本号>.<签名>。

    版本号取自 users.token_version：改密码或被管理员重置时 +1，
    旧令牌随即失效。无状态令牌没有服务端会话表可删，这是唯一能撤销的办法。
    """
    exp = int(time.time()) + TOKEN_TTL
    payload = f"{user_id}.{exp}.{version}"
    return f"{payload}.{_sign(payload)}"


def parse_token(token: str) -> tuple[int, int] | None:
    """校验签名与有效期，返回 (用户ID, 令牌版本)；任何一项不过返回 None。"""
    try:
        uid, exp, ver, sig = token.split(".")
        if not hmac.compare_digest(_sign(f"{uid}.{exp}.{ver}"), sig):
            return None
        if int(exp) < time.time():
            return None
        return int(uid), int(ver)
    except (ValueError, TypeError):
        return None


def token_exp_left(token: str) -> int:
    """令牌剩余有效秒数（已过期或格式不对返回 0）。滑动续期用。"""
    try:
        return max(0, int(token.split(".")[1]) - int(time.time()))
    except (ValueError, IndexError):
        return 0


# ==========================================================================
# 登录失败限流
# ==========================================================================

_ATTEMPTS: dict[str, dict] = {}


def _check_locked(account: str) -> None:
    rec = _ATTEMPTS.get(account)
    if not rec:
        return
    left = rec.get("until", 0) - time.time()
    if left > 0:
        raise AuthError(f"密码错误次数过多，请 {int(left) + 1} 秒后再试")


def _mark_fail(account: str) -> None:
    rec = _ATTEMPTS.setdefault(account, {"fails": 0, "until": 0})
    rec["fails"] += 1
    if rec["fails"] >= FAIL_LIMIT:
        rec["until"] = time.time() + LOCK_SECONDS
        rec["fails"] = 0


def _mark_ok(account: str) -> None:
    _ATTEMPTS.pop(account, None)


# ==========================================================================
# 注册 / 登录
# ==========================================================================

def _admin_ids() -> set[str]:
    raw = os.getenv("ADMIN_STUDENT_IDS", "")
    return {x.strip() for x in re.split(r"[,; ]+", raw) if x.strip()}


def _student_exists(student_id: str, name: str) -> bool:
    with _conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM students WHERE student_id = ? AND name = ?", (student_id, name)
        ).fetchone()
    return row is not None


def register(student_id: str, name: str, password: str) -> tuple[dict, str]:
    """学号 + 姓名 + 密码注册。姓名必须与学籍库一致。"""
    student_id = student_id.strip()
    name = name.strip()
    if not re.fullmatch(r"\d{6,20}", student_id):
        raise AuthError("学号格式不对，应为 6~20 位数字")
    if len(name) < 2:
        raise AuthError("请填写真实姓名")
    if not (MIN_PWD_LEN <= len(password) <= MAX_PWD_LEN):
        raise AuthError(f"密码长度需 {MIN_PWD_LEN}~{MAX_PWD_LEN} 位")
    if password.lower() in WEAK_PASSWORDS:
        raise AuthError("这个密码太容易被猜到，换一个")
    if password == student_id:
        raise AuthError("密码不能和学号相同")
    if not _student_exists(student_id, name):
        raise AuthError("学号与姓名不匹配，请对照学生证或教务系统再输一次")

    with _conn() as conn:
        if conn.execute("SELECT 1 FROM users WHERE student_id = ?", (student_id,)).fetchone():
            raise AuthError("这个学号已经注册过了，直接登录即可")

        role = "admin" if student_id in _admin_ids() else "student"
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur = conn.execute(
            """INSERT INTO users (student_id, account, display_name, password_hash,
                                  role, created_at, last_login)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (student_id, student_id, name, hash_password(password), role, now, now),
        )
        uid = cur.lastrowid
        row = conn.execute("SELECT * FROM users WHERE user_id = ?", (uid,)).fetchone()
    return _row_to_user(row), make_token(uid, row["token_version"] or 0)


def login(account: str, password: str) -> tuple[dict, str]:
    """账号可以是学号，也可以是 admin 这类管理员账号。"""
    account = account.strip()
    if not account or not password:
        raise AuthError("请输入账号和密码")
    _check_locked(account)

    with _conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE account = ?", (account,)).fetchone()
    if row is None or not verify_password(password, row["password_hash"]):
        _mark_fail(account)
        raise AuthError("账号或密码不正确")

    _mark_ok(account)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _conn() as conn:
        conn.execute("UPDATE users SET last_login = ? WHERE user_id = ?", (now, row["user_id"]))
    return _row_to_user(row), make_token(row["user_id"], row["token_version"] or 0)


def user_from_token(token: str) -> dict | None:
    if not token:
        return None
    parsed = parse_token(token)
    if parsed is None:
        return None
    uid, ver = parsed
    with _conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE user_id = ?", (uid,)).fetchone()
    if row is None or int(row["token_version"] or 0) != ver:
        return None                      # 改过密码 → 旧令牌一律不认
    return _row_to_user(row)


# ==========================================================================
# 密码维护
#
# 两条路：学生自己改（要验旧密码）、管理员重置（不要旧密码，但只能
# 管理员调）。两者都做同一件事——把 token_version +1，让所有旧令牌立刻失效。
# 不这么做的话，"改密码踢掉别人"就是个摆设：令牌是无状态的，服务端没有
# 会话表可以删，只能靠版本号让它对不上。
# ==========================================================================

def _check_new_password(password: str, student_id: str | None) -> None:
    if not isinstance(password, str):
        raise AuthError("密码格式不对")
    if not (MIN_PWD_LEN <= len(password) <= MAX_PWD_LEN):
        raise AuthError(f"密码长度需 {MIN_PWD_LEN}~{MAX_PWD_LEN} 位")
    if password.lower() in WEAK_PASSWORDS:
        raise AuthError("这个密码太容易被猜到，换一个")
    if student_id and password == student_id:
        raise AuthError("密码不能和学号相同")


def renew_token(user_id: int) -> str:
    """给活跃用户换一张新令牌（滑动续期用）。版本号必须取库里最新的，
    否则刚改过密码的用户会拿到一张即时作废的令牌。
    """
    with _conn() as conn:
        row = conn.execute("SELECT token_version FROM users WHERE user_id = ?",
                           (user_id,)).fetchone()
    return make_token(user_id, int(row["token_version"] or 0) if row else 0)


def _set_password(conn: sqlite3.Connection, user_id: int, new_password: str) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        """UPDATE users
              SET password_hash = ?, pwd_changed_at = ?, token_version = token_version + 1
            WHERE user_id = ?""",
        (hash_password(new_password), now, user_id),
    )


def change_password(user_id: int, old_password: str, new_password: str) -> None:
    """学生自助改密码：必须验旧密码。"""
    with _conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
        if row is None:
            raise AuthError("账号不存在")
        if not verify_password(old_password or "", row["password_hash"]):
            raise AuthError("原密码不正确")
        if old_password == new_password:
            raise AuthError("新密码和原密码相同")
        _check_new_password(new_password, row["student_id"])
        _set_password(conn, user_id, new_password)


def reset_password(target: str, new_password: str) -> dict:
    """管理员重置指定账号的密码：target 可以是学号，也可以是 admin 这类账号名。"""
    target = (target or "").strip()
    if not target:
        raise AuthError("请填写要重置的学号或账号")
    with _conn() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE account = ? OR student_id = ?", (target, target)
        ).fetchone()
        if row is None:
            raise AuthError(f"没有找到「{target}」的账号，请确认他是否已经注册")
        _check_new_password(new_password, row["student_id"])
        _set_password(conn, row["user_id"], new_password)
    return {"user_id": row["user_id"], "account": row["account"],
            "display_name": row["display_name"], "role": row["role"]}


# ==========================================================================
# 管理员账号种子
# ==========================================================================

def ensure_admin() -> dict | None:
    """确保存在一个独立的管理员账号（不绑学号，只做知识库维护）。

    密码取环境变量 CAMPUS_ADMIN_PASSWORD，默认 admin@2026。
    已存在则只同步密码策略不改动，返回该账号信息。
    """
    password = os.getenv("CAMPUS_ADMIN_PASSWORD", "admin@2026")
    with _conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE role = 'admin' AND student_id IS NULL"
                           ).fetchone()
        if row:
            return _row_to_user(row)
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            """INSERT INTO users (student_id, account, display_name, password_hash,
                                  role, created_at)
               VALUES (NULL, 'admin', '知识库管理员', ?, 'admin', ?)""",
            (hash_password(password), now),
        )
        row = conn.execute("SELECT * FROM users WHERE account = 'admin'").fetchone()
    return _row_to_user(row)


def promote(student_id: str, role: str = "admin") -> bool:
    """把某个学生账号提为管理员（命令行用）。"""
    with _conn() as conn:
        cur = conn.execute("UPDATE users SET role = ? WHERE student_id = ?", (role, student_id))
    return cur.rowcount > 0


def count_users() -> dict:
    with _conn() as conn:
        rows = conn.execute("SELECT role, COUNT(*) AS n FROM users GROUP BY role").fetchall()
    return {r["role"]: r["n"] for r in rows}


if __name__ == "__main__":
    import sys

    init_schema()
    ensure_admin()
    print("users 表已就绪：", count_users())
    if len(sys.argv) >= 3 and sys.argv[1] == "promote":
        ok = promote(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "admin")
        print("提升成功" if ok else "没找到该学号的账号（先让他注册）")
    if len(sys.argv) >= 4 and sys.argv[1] == "reset":
        try:
            info = reset_password(sys.argv[2], sys.argv[3])
            print(f"已重置：{info['display_name']}（{info['account']}），旧令牌全部作废")
        except AuthError as exc:
            print("失败：", exc)
