"""多轮对话历史的外置存储。

为什么把会话从进程内存搬出来
----------------------------
之前用 `SESSIONS: dict[tuple[int, str], list[tuple[str, str]]]`，三个硬伤：

1. **重启即丢**。改个配置、崩一次、发个版，用户刚聊到第二轮的上下文就没了，
   追问「那门课多少分」会答成「你说的是哪门课」。
2. **多 worker 不共享**。`uvicorn --workers 4` 是四个独立进程，第二轮请求
   负载均衡到另一个进程时，它看到的历史是空的——追问直接失效。
3. **多机不共享**。以后挂两台机器做负载均衡，同样失效。

为什么不用 Redis
----------------
Redis 是标准答案，但它是一个要额外安装、额外运维、额外监控的独立服务。
这个项目的数据量（一个学校几千人、每人几轮对话）用 SQLite 一张表绰绰有余，
而且它已经在磁盘上——加张表就走完了，没有新增任何部署依赖。
真到了要多机共享的那天，把本模块的三个函数换成一个 Redis 实现即可，
调用方（`unified_app.stream_answer`）不用改——这就是把存储抽成模块的意义。

只存两句话
----------
一行 = 一轮问答，存「用户原话」和「最终回答」。
不存改写后的问题（`condense()` 的产物）——那是中间态，重放历史时不该
污染模型的判断；也不存检索片段（体积大、且每次检索结果本就不同）。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

BASE = Path(__file__).resolve().parent
DB = BASE / "data" / "campus.db"

LOAD_LIMIT = 6          # 喂给模型的历史轮数，多了既贵又容易跑偏
KEEP_LIMIT = 60         # 每个会话在库里最多留多少轮，防止无限长


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 5000")   # 和成绩/课表查询抢锁时等一会儿
    return conn


def init_schema() -> None:
    with _conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS chat_turns (
                turn_id    INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id    INTEGER NOT NULL,
                session_id TEXT    NOT NULL,
                question   TEXT    NOT NULL,
                answer     TEXT    NOT NULL,
                created_at TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
            )
        """)
        # 查询永远是「某用户某会话的最近 N 条」，这个复合索引正好覆盖
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_turns_lookup
                ON chat_turns(user_id, session_id, turn_id DESC)
        """)


def load(user_id: int, session_id: str, limit: int = LOAD_LIMIT) -> list[tuple[str, str]]:
    """取最近 limit 轮，按时间正序返回 [(问题, 回答), ...]。"""
    with _conn() as conn:
        rows = conn.execute(
            """SELECT question, answer FROM chat_turns
                WHERE user_id = ? AND session_id = ?
                ORDER BY turn_id DESC LIMIT ?""",
            (user_id, session_id, limit),
        ).fetchall()
    return [(r["question"], r["answer"]) for r in reversed(rows)]


def append(user_id: int, session_id: str, question: str, answer: str,
           keep: int = KEEP_LIMIT) -> None:
    """写入一轮，并把该会话超量的旧记录删掉。"""
    with _conn() as conn:
        conn.execute(
            "INSERT INTO chat_turns (user_id, session_id, question, answer) VALUES (?, ?, ?, ?)",
            (user_id, session_id, question, answer),
        )
        conn.execute(
            """DELETE FROM chat_turns
                WHERE user_id = ? AND session_id = ?
                  AND turn_id NOT IN (
                      SELECT turn_id FROM chat_turns
                       WHERE user_id = ? AND session_id = ?
                       ORDER BY turn_id DESC LIMIT ?)""",
            (user_id, session_id, user_id, session_id, keep),
        )


def clear(user_id: int, session_id: str) -> int:
    """清空某个会话（前端「新对话」按钮用）。"""
    with _conn() as conn:
        cur = conn.execute(
            "DELETE FROM chat_turns WHERE user_id = ? AND session_id = ?",
            (user_id, session_id),
        )
    return cur.rowcount


def purge(days: int = 30) -> int:
    """清掉超过 N 天的历史。启动时跑一次，别让表无限长。"""
    with _conn() as conn:
        cur = conn.execute(
            "DELETE FROM chat_turns WHERE created_at < datetime('now', 'localtime', ?)",
            (f"-{int(days)} days",),
        )
    return cur.rowcount


def stats() -> dict:
    with _conn() as conn:
        row = conn.execute(
            """SELECT COUNT(*) AS turns,
                      COUNT(DISTINCT user_id || '/' || session_id) AS sessions
                 FROM chat_turns"""
        ).fetchone()
    return {"turns": row["turns"], "sessions": row["sessions"]}


if __name__ == "__main__":
    init_schema()
    print("chat_turns 表已就绪：", stats())
