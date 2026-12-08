"""问答接口延迟基准：同一组问题跑 N 遍，输出 P50 / P95 / 均值 / 最大值。

为什么要跑两遍取多个样本：单次耗时受大模型网络抖动影响极大，
只测一次得出的“快了多少”基本是噪音。

用法：
    python bench.py --tag before --passes 2
    python bench.py --tag after  --passes 2

每题用独立 session_id，保证是「单轮」场景，前后可比。
"""

from __future__ import annotations

import argparse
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
    r = s.post(f"{BASE}/api/auth/register",
               json={"student_id": SID, "name": NAME, "password": PWD}, timeout=30)
    if r.status_code != 200:
        r = s.post(f"{BASE}/api/auth/login",
                   json={"account": SID, "password": PWD}, timeout=30)
    r.raise_for_status()
    return s


def pct(values: list[float], p: float) -> float:
    """最近秩法分位数：n 个样本里第 ceil(p*n) 个。"""
    if not values:
        return 0.0
    xs = sorted(values)
    k = max(1, min(len(xs), int(-(-p * len(xs) // 1))))
    return xs[k - 1]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="run")
    ap.add_argument("--passes", type=int, default=2)
    args = ap.parse_args()

    s = login()
    csrf = {"X-CSRF-Token": s.cookies.get("ca_csrf", "")}

    # 预热：第一题会触发 bge-m3 / reranker 加载，排除掉
    s.post(f"{BASE}/api/ask", json={"question": "图书馆几点开门", "session_id": "warm"},
           headers=csrf, timeout=300)

    rows: list[dict] = []
    for p in range(args.passes):
        for i, q in enumerate(QUESTIONS):
            t0 = time.time()
            try:
                r = s.post(f"{BASE}/api/ask",
                           json={"question": q, "session_id": f"b{p}-{i}"},
                           headers=csrf, timeout=300)
                d = r.json()
                cost = time.time() - t0
                rows.append({
                    "q": q, "sec": round(cost, 2), "route": d.get("route"),
                    "chars": len(d.get("answer") or ""),
                    "cards": len(d.get("cards") or []),
                    "err": None if r.status_code == 200 else f"HTTP {r.status_code}",
                })
            except Exception as exc:                    # noqa: BLE001
                rows.append({"q": q, "sec": time.time() - t0, "route": "-",
                             "chars": 0, "cards": 0, "err": f"{type(exc).__name__}"})
            last = rows[-1]
            print(f"  [{p}.{i:02d}] {last['sec']:5.2f}s  {str(last['route']):9} "
                  f"{last['chars']:4d}字  卡片{last['cards']}  {q}")

    ok = [r for r in rows if not r["err"]]
    secs = [r["sec"] for r in ok]
    summary = {
        "tag": args.tag,
        "n": len(secs),
        "failed": len(rows) - len(ok),
        "p50": round(pct(secs, 0.50), 2),
        "p95": round(pct(secs, 0.95), 2),
        "mean": round(statistics.fmean(secs), 2) if secs else 0,
        "min": round(min(secs), 2) if secs else 0,
        "max": round(max(secs), 2) if secs else 0,
        "avg_chars": round(statistics.fmean([r["chars"] for r in ok]), 0) if ok else 0,
        "with_cards": sum(1 for r in ok if r["cards"]),
    }

    print("\n" + "=" * 58)
    print(f"tag={summary['tag']}  样本 {summary['n']}  失败 {summary['failed']}")
    print(f"P50 {summary['p50']}s   P95 {summary['p95']}s   "
          f"均值 {summary['mean']}s   区间 {summary['min']}~{summary['max']}s")
    print(f"平均回答长度 {summary['avg_chars']:.0f} 字；带结构化卡片 {summary['with_cards']}/{summary['n']}")
    print("=" * 58)

    out = Path(f"bench_{args.tag}.json")
    out.write_text(json.dumps({"summary": summary, "rows": rows},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"明细已写入 {out}")


if __name__ == "__main__":
    main()
