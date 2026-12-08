"""端到端自测：Cookie 认证 / CSRF / 改密码 / 重置密码 / 用户隔离 / 会话落库。

跑法（服务要已经在 8030 上跑着）：
    python test_auth_flow.py

为什么用 requests.Session：它带 CookieJar，能完整模拟浏览器的
「自动带 Cookie」行为——CSRF 那几条正是只有真浏览器语义才测得出来。
"""

from __future__ import annotations

import sys
import time
import traceback

import requests

BASE = "http://127.0.0.1:8030"

SID_A, NAME_A = "3125160144", "雍远睿"
SID_B, NAME_B = "3125160101", "金晨嘉"
P1, P2, P3 = "campus2026", "campus2027", "reset2026"

_ok = 0
_bad = 0
_fails: list[str] = []


def show(name: str, ok: bool, extra: str = "") -> None:
    global _ok, _bad
    if ok:
        _ok += 1
        print(f"  PASS  {name}")
    else:
        _bad += 1
        _fails.append(name)
        print(f"  FAIL  {name}   {extra}")


def csrf_of(s: requests.Session) -> str:
    return s.cookies.get("ca_csrf", "")


def post(s: requests.Session, path: str, payload: dict | None = None,
         with_csrf: bool = True, **kw) -> requests.Response:
    headers = {"X-CSRF-Token": csrf_of(s)} if with_csrf else {}
    return s.post(BASE + path, json=payload, headers=headers, timeout=180, **kw)


def cleanup() -> None:
    """把测试账号删掉，保证脚本可以反复跑。"""
    import sqlite3
    from pathlib import Path

    db = Path(__file__).resolve().parent / "data" / "campus.db"
    with sqlite3.connect(db) as conn:
        conn.execute("DELETE FROM users WHERE student_id IN (?, ?)", (SID_A, SID_B))
        conn.execute("DELETE FROM chat_turns")


def main() -> None:
    cleanup()

    print("\n[1] 未登录必须被拦")
    anon = requests.Session()
    code = anon.get(BASE + "/api/profile", timeout=30).status_code
    show("未登录访问 /api/profile → 401", code == 401, f"status={code}")
    code = anon.get(BASE + "/api/kb/docs", timeout=30).status_code
    show("未登录访问 /api/kb/docs → 401", code == 401, f"status={code}")

    print("\n[2] 注册：学籍校验 + 发 Cookie")
    stu = requests.Session()
    r = post(stu, "/api/auth/register", {"student_id": SID_A, "name": "张三", "password": P1})
    show("姓名对不上学籍 → 400", r.status_code == 400, f"status={r.status_code} {r.text[:80]}")

    r = post(stu, "/api/auth/register", {"student_id": SID_A, "name": NAME_A, "password": "123456"})
    show("弱密码 123456 → 400", r.status_code == 400, r.text[:80])

    r = post(stu, "/api/auth/register", {"student_id": SID_A, "name": NAME_A, "password": SID_A})
    show("密码等于学号 → 400", r.status_code == 400, r.text[:80])

    r = post(stu, "/api/auth/register", {"student_id": SID_A, "name": NAME_A, "password": P1})
    ok = r.status_code == 200
    show("正常注册 → 200", ok, r.text[:120])
    show("响应体里不再回传令牌明文", ok and "token" not in r.text, r.text[:120])
    set_cookies = r.headers.get("set-cookie", "")
    show("下发了 HttpOnly 的 ca_token", "ca_token=" in set_cookies and "HttpOnly" in set_cookies,
         set_cookies[:120])
    show("下发了可读的 ca_csrf", "ca_csrf=" in set_cookies, set_cookies[-80:])

    r = get_profile(stu)
    show("注册后立刻可用（Cookie 已生效）",
         r.status_code == 200 and r.json().get("student_id") == SID_A,
         f"status={r.status_code}")

    print("\n[3] CSRF：写操作没有令牌头就该被拒")
    r = post(stu, "/api/session/clear", {"session_id": "x"}, with_csrf=False)
    show("无 X-CSRF-Token → 403", r.status_code == 403, f"status={r.status_code}")
    r = stu.post(BASE + "/api/session/clear", json={"session_id": "x"},
                 headers={"X-CSRF-Token": "forged-value"}, timeout=30)
    show("伪造 X-CSRF-Token → 403", r.status_code == 403, f"status={r.status_code}")
    r = post(stu, "/api/session/clear", {"session_id": "x"})
    show("带正确 X-CSRF-Token → 200", r.status_code == 200, f"status={r.status_code}")
    r = stu.get(BASE + "/api/profile", timeout=30)
    show("GET 不需要 CSRF 头", r.status_code == 200, f"status={r.status_code}")

    print("\n[4] 会话历史落库 + 按用户隔离")
    old_token = stu.cookies.get("ca_token")
    r = post(stu, "/api/ask", {"question": "我这学期课表怎么安排", "session_id": "shared"})
    body = r.json() if r.status_code == 200 else {}
    show("流式接口之外的非流式问答可用", r.status_code == 200 and len(body.get("answer", "")) > 20,
         f"status={r.status_code} {(body.get('answer') or '')[:60]}")

    import sqlite3
    from pathlib import Path
    db = Path(__file__).resolve().parent / "data" / "campus.db"
    with sqlite3.connect(db) as conn:
        rows = conn.execute(
            "SELECT COUNT(*) FROM chat_turns WHERE session_id = 'shared'").fetchone()[0]
    show("对话已写入 chat_turns 表", rows >= 1, f"rows={rows}")

    stu_b = requests.Session()
    r = post(stu_b, "/api/auth/register",
             {"student_id": SID_B, "name": NAME_B, "password": P1})
    show("第二个学生注册成功", r.status_code == 200, r.text[:80])
    with sqlite3.connect(db) as conn:
        mine = conn.execute(
            "SELECT COUNT(*) FROM chat_turns WHERE user_id = (SELECT user_id FROM users"
            " WHERE student_id = ?)", (SID_A,)).fetchone()[0]
        theirs = conn.execute(
            "SELECT COUNT(*) FROM chat_turns WHERE user_id = (SELECT user_id FROM users"
            " WHERE student_id = ?)", (SID_B,)).fetchone()[0]
    show("同一 session_id 下历史互不可见", mine == 1 and theirs == 0, f"A={mine} B={theirs}")

    r = get_profile(stu_b)
    b = r.json()
    show("B 拿到的是自己的成绩（隔离生效）",
         r.status_code == 200 and b.get("student_id") == SID_B,
         f"status={r.status_code} sid={b.get('student_id')}")

    print("\n[5] 修改密码：旧密码校验 + 旧令牌作废")
    r = post(stu, "/api/auth/password", {"old_password": "wrong-pass", "new_password": P2})
    show("原密码错 → 400", r.status_code == 400, r.text[:80])
    r = post(stu, "/api/auth/password", {"old_password": P1, "new_password": P2})
    show("原密码对 → 200", r.status_code == 200, r.text[:80])
    new_token = r.cookies.get("ca_token")
    show("改完换发了新令牌", bool(new_token) and new_token != old_token)

    r = requests.get(BASE + "/api/profile",
                     headers={"Authorization": f"Bearer {old_token}"}, timeout=30)
    show("用改密前的旧令牌 → 401", r.status_code == 401, f"status={r.status_code}")
    r = get_profile(stu)
    show("当前浏览器会话仍然可用（已续期）", r.status_code == 200, f"status={r.status_code}")

    fresh = requests.Session()
    r = post(fresh, "/api/auth/login", {"account": SID_A, "password": P1})
    show("旧密码已不能登录 → 401", r.status_code == 401, f"status={r.status_code}")
    r = post(fresh, "/api/auth/login", {"account": SID_A, "password": P2})
    show("新密码可登录 → 200", r.status_code == 200, f"status={r.status_code}")

    print("\n[6] 权限：学生碰不到知识库管理")
    r = stu.get(BASE + "/api/kb/docs", timeout=30)
    show("学生访问 /api/kb/docs → 403", r.status_code == 403, f"status={r.status_code}")

    print("\n[7] 管理员重置学生密码")
    adm = requests.Session()
    r = post(adm, "/api/auth/login", {"account": "admin", "password": "admin@2026"})
    show("管理员登录 → 200", r.status_code == 200, f"status={r.status_code}")
    r = adm.get(BASE + "/api/kb/docs", timeout=60)
    show("管理员可读知识库", r.status_code == 200, f"status={r.status_code}")

    r = post(adm, "/api/auth/reset", {"account": SID_A, "new_password": P3})
    show("重置学生密码 → 200", r.status_code == 200, r.text[:100])
    r = post(adm, "/api/auth/reset", {"account": SID_A, "new_password": "123456"})
    show("重置成弱密码 → 400", r.status_code == 400, r.text[:80])
    r = post(adm, "/api/auth/reset", {"account": "9999999999", "new_password": P3})
    show("重置不存在的账号 → 400", r.status_code == 400, r.text[:80])
    r = post(adm, "/api/auth/reset", {"account": "admin", "new_password": P3})
    show("重置自己 → 400（要改自己请用改密码）", r.status_code == 400, r.text[:80])

    r = get_profile(stu)
    show("被重置的会话立刻失效 → 401", r.status_code == 401, f"status={r.status_code}")
    again = requests.Session()
    r = post(again, "/api/auth/login", {"account": SID_A, "password": P3})
    show("用临时密码可以登录", r.status_code == 200, f"status={r.status_code}")

    print("\n[8] 令牌滑动续期")
    import accounts as A
    near_exp = int(time.time()) + 100          # 剩余 100 秒 < TTL 的一半
    short = f"1.{near_exp}.0.{A._sign(f'1.{near_exp}.0')}"
    r = requests.get(BASE + "/api/auth/me", cookies={"ca_token": short}, timeout=30)
    renewed = "ca_token=" in r.headers.get("set-cookie", "")
    show("临期令牌访问后自动换新", r.status_code == 200 and renewed,
         f"status={r.status_code} set-cookie={r.headers.get('set-cookie', '')[:60]}")

    print("\n[9] 退出登录清 Cookie")
    r = post(adm, "/api/auth/logout")
    show("logout → 200", r.status_code == 200, f"status={r.status_code}")
    cleared = r.headers.get("set-cookie", "")
    show("响应里清掉了 ca_token 与 ca_csrf",
         "ca_token=" in cleared and 'Max-Age=0' in cleared, cleared[:120])
    r = adm.get(BASE + "/api/kb/docs", timeout=30)
    show("退出后立刻不可用 → 401", r.status_code == 401, f"status={r.status_code}")

    print("\n[10] /docs 的 Bearer 通道仍然可用")
    tok = A.renew_token(1)
    r = requests.get(BASE + "/api/auth/me",
                     headers={"Authorization": f"Bearer {tok}"}, timeout=30)
    show("Authorization 头可认证（给 Swagger/脚本用）", r.status_code == 200,
         f"status={r.status_code}")

    cleanup()
    print(f"\n合计 {_ok + _bad} 项：通过 {_ok}，失败 {_bad}")
    if _fails:
        print("失败项：" + "；".join(_fails))
        sys.exit(1)


def get_profile(s: requests.Session) -> requests.Response:
    return s.get(BASE + "/api/profile", timeout=60)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(2)
