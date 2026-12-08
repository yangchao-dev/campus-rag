"""配对 A/B：同一时刻、同一问题，分别测「开卡片提示」与「关卡片提示」。

为什么不用前后两次独立跑：大模型 API 的抖动比改动本身大得多。
我实测过按时间先后跑两轮，结论会变成「改了以后更慢」——
其实同一时段连纯规章题都慢了 1~2 秒，是外部抖动。

配对法：每题连跑 A/B 两次，偶数题先 A 后 B、奇数题先 B 后 A，
把时间漂移平均到两臂上，再看每题自己的差值。
"""

from __future__ import annotations

import json
import statistics
import time
from pathlib import Path

import requests

BASE = "http://127.0.0.1:8030"
SID, NAME, PWD = "3125160144", "雍远睿", "campus2026"

QUESTIONS = [
    "我绩点多少",
    "我这学期课表怎么排的",
    "我高等数学考了多少分",
    "我在班里排第几名",
    "图书馆几点开门",
    "期末考试安排在什么时候",
    "重修要办什么手续",
    "宿舍能用大功率电器吗",
    "旷课多少学时会被处分",
    "我绩点不高，还能保研吗",
    "我各学期成绩趋势怎么样",
    "我哪门课最弱，学校有什么补救办法",
]


def login() -> requests.Session:
    s = requests.Session()
    r = s.post(f"{BASE}/api/auth/login", json={"account": SID, "password": PWD}, timeout=30)
    if r.status_code != 200:
        s.post(f"{BASE}/api/auth/register",
               json={"student_id": SID, "name": NAME, "password": PWD}, timeout=30)
        s.post(f"{BASE}/api/auth/login", json={"account": SID, "password": PWD}, timeout=30)
    return s


def one(s: requests.Session, q: str, sid: str, no_cards: bool) -> dict:
    h = {"X-CSRF-Token": s.cookies.get("ca_csrf", "")}
    t0 = time.time()
    d = s.post(f"{BASE}/api/ask",
               json={"question": q, "session_id": sid, "no_cards": no_cards},
               headers=h, timeout=300).json()
    return {
        "sec": time.time() - t0,
        "chars": len(d.get("answer") or ""),
        "compose": (d.get("timings") or {}).get("compose", 0),
        "query": (d.get("timings") or {}).get("query", 0),
        "route": d.get("route"),
        "cards": len(d.get("cards") or []),
    }


def pct(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    k = max(1, min(len(xs), int(-(-p * len(xs) // 1))))
    return xs[k - 1]


def main() -> None:
    s = login()
    rounds = 2
    rows = []
    # 预热
    one(s, "图书馆几点开门", "ab-warm", False)

    for r in range(rounds):
        for i, q in enumerate(QUESTIONS):
            order = [False, True] if i % 2 == 0 else [True, False]   # False=关卡片
            got = {}
            for nc in order:
                got["off" if nc else "on"] = one(s, q, f"ab{r}-{i}-{int(nc)}", nc)
            a, b = got["off"], got["on"]
            rows.append({"q": q, "off": a, "on": b,
                         "d_sec": round(b["sec"] - a["sec"], 2),
                         "d_chars": b["chars"] - a["chars"]})
            print(f"  {q[:16]:18} 关卡片 {a['sec']:5.2f}s/{a['chars']:4d}字  "
                  f"开卡片 {b['sec']:5.2f}s/{b['chars']:4d}字  "
                  f"差 {rows[-1]['d_sec']:+5.2f}s / {rows[-1]['d_chars']:+5d}字")

    off = [r["off"]["sec"] for r in rows]
    on = [r["on"]["sec"] for r in rows]
    diffs = [r["d_sec"] for r in rows]
    dchars = [r["d_chars"] for r in rows]
    carded = [r for r in rows if r["on"]["cards"]]

    print("\n" + "=" * 62)
    print(f"配对样本 {len(rows)} 对（每题各跑开/关一次）")
    print(f"关卡片：P50 {pct(off,.5):.2f}s  P95 {pct(off,.95):.2f}s  均值 {statistics.fmean(off):.2f}s")
    print(f"开卡片：P50 {pct(on,.5):.2f}s  P95 {pct(on,.95):.2f}s  均值 {statistics.fmean(on):.2f}s")
    print(f"每题差值中位数 {statistics.median(diffs):+.2f}s   "
          f"平均 {statistics.fmean(diffs):+.2f}s   "
          f"变快 {sum(1 for d in diffs if d < 0)}/{len(diffs)} 题")
    print(f"字数：开卡片平均 {statistics.fmean([r['on']['chars'] for r in rows]):.0f} 字，"
          f"关卡片 {statistics.fmean([r['off']['chars'] for r in rows]):.0f} 字，"
          f"平均少 {-statistics.fmean(dchars):.0f} 字")
    if carded:
        d2 = [r["d_sec"] for r in carded]
        dc = [r["d_chars"] for r in carded]
        print(f"只看有卡片的 {len(carded)} 对：耗时 {statistics.median(d2):+.2f}s（中位），"
              f"字数 {-statistics.fmean(dc):.0f} 字")
    print("=" * 62)

    Path("bench_ab.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1),
                                     encoding="utf-8")


if __name__ == "__main__":
    main()
