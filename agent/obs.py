"""请求级耗时记录：一行 = 一次问答。

为什么要落库而不是只打印日志：日志只能事后 grep，算不出 P95，
也回答不了「慢在路由还是慢在生成」。有了这张表，
`GET /api/stats/latency` 就能直接给出分位数和分阶段拆解。

只记耗时与路由，不记回答正文——日志表里存全文会迅速膨胀，
而且正文属于学生隐私，没必要为算延迟而留存。
"""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timedelta
from pathlib import Path

DB = Path(__file__).resolve().parent / "data" / "campus.db"
_lock = threading.Lock()

STAGES = ("history", "condense", "route", "query", "compose")


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init_schema() -> None:
    with _lock, _conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS request_log (
                rid         TEXT PRIMARY KEY,
                user_id     INTEGER,
                question    TEXT,
                route       TEXT,
                history_ms  INTEGER,
                condense_ms INTEGER,
                route_ms    INTEGER,
                query_ms    INTEGER,
                compose_ms  INTEGER,
                total_ms    INTEGER,
                chars       INTEGER,
                cards       INTEGER,
                ok          INTEGER DEFAULT 1,
                created_at  TEXT
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_req_created ON request_log(created_at)")


def log(rid: str, user_id: int, question: str, route: str,
        timings: dict, chars: int, cards: int, ok: bool = True) -> None:
    """写一行。任何异常都吞掉：埋点失败不该让用户的提问失败。"""
    try:
        with _lock, _conn() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO request_log
                   (rid, user_id, question, route, history_ms, condense_ms, route_ms,
                    query_ms, compose_ms, total_ms, chars, cards, ok, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (rid, user_id, (question or "")[:120], route,
                 int(timings.get("history", 0) * 1000),
                 int(timings.get("condense", 0) * 1000),
                 int(timings.get("route", 0) * 1000),
                 int(timings.get("query", 0) * 1000),
                 int(timings.get("compose", 0) * 1000),
                 int(timings.get("total", 0) * 1000),
                 chars, cards, 1 if ok else 0,
                 datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
            )
    except Exception as exc:                       # noqa: BLE001
        print(f"[obs] 埋点写入失败（忽略）：{exc}", flush=True)


def _pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    xs = sorted(values)
    k = max(1, min(len(xs), int(-(-p * len(xs) // 1))))
    return xs[k - 1]


def _summary(values: list[float]) -> dict:
    if not values:
        return {"n": 0, "p50": 0, "p95": 0, "p99": 0, "mean": 0, "max": 0}
    return {
        "n": len(values),
        "p50": round(_pct(values, .50), 1),
        "p95": round(_pct(values, .95), 1),
        "p99": round(_pct(values, .99), 1),
        "mean": round(sum(values) / len(values), 1),
        "max": round(max(values), 1),
    }


def latency(days: int = 7, limit: int = 2000) -> dict:
    """返回分位数、分阶段、分路由与最慢若干条。单位毫秒。"""
    since = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    with _conn() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM request_log WHERE created_at >= ? ORDER BY created_at DESC LIMIT ?",
            (since, limit))]

    totals = [r["total_ms"] for r in rows if r["total_ms"]]
    by_route: dict[str, list[float]] = {}
    for r in rows:
        if r["total_ms"]:
            by_route.setdefault(r["route"] or "-", []).append(r["total_ms"])

    # 注意：这里必须保留 0。之前写成 `if r.get(k)` 会把「没走这一步」的样本过滤掉，
    # 单轮对话的 condense 本来就是 0，一过滤就会显示成「改写要 1 秒」，
    # 让人误以为那里有优化空间。分位数统计里，0 也是数据。
    stages = {s: _summary([r[f"{s}_ms"] or 0 for r in rows]) for s in STAGES}

    slowest = sorted(rows, key=lambda r: -(r["total_ms"] or 0))[:8]
    return {
        "window_days": days,
        "overall": _summary(totals),
        "stages": stages,
        "by_route": {k: _summary(v) for k, v in sorted(by_route.items())},
        "slowest": [{"rid": r["rid"], "question": r["question"], "route": r["route"],
                     "total_ms": r["total_ms"], "compose_ms": r["compose_ms"],
                     "created_at": r["created_at"]} for r in slowest],
        "avg_chars": round(sum(r["chars"] or 0 for r in rows) / len(rows), 0) if rows else 0,
        "cards_rate": round(sum(1 for r in rows if r["cards"]) / len(rows) * 100, 1) if rows else 0,
    }


def purge(days: int = 90) -> int:
    cut = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    with _lock, _conn() as conn:
        return conn.execute("DELETE FROM request_log WHERE created_at < ?", (cut,)).rowcount


if __name__ == "__main__":
    init_schema()
    print("request_log 已就绪：", latency(30))
