"""30 题质量评测：检索召回、出数正确、拒答边界、引用精度。

为什么要有这个脚本
------------------
之前只有 `bench.py` / `bench_ab.py`，它们测的是**耗时**——快不快。
但"快"和"答对"是两件事：一个把资料全都答错的系统也可以很快。
所以这里补另一条轴：答对了没有。

三组题，三种判定方式
--------------------
· knowledge（20 题）：gold 用「文档标题」标，不看片段序号。
  为什么不用 chunk_id：切分策略一改，序号全变，标注就失效了。
  同一主题常有 3~5 篇高度相似的文档（宿舍族 20 篇、图书馆族 10 篇），
  所以 gold_docs 是**多值**的，命中任意一篇都算对——这是标注口径，不是放水。

· data（7 题）：gold 是**从 SQLite 独立算出**的事实，不调被测工具。
  如果拿工具自己的输出当真值，那测的只是"工具稳不稳定"，
  测不出"工具算得对不对"。独立性是这个指标唯一的价值来源。

· refuse（3 题）：库里确实没有的内容（推免/职称/校车均 0 命中）。
  正确行为是说"资料不足"。这类题专抓"硬编"——宁可编一个答案也不认输。

离线 vs 线上
------------
默认离线：只跑检索与工具，不调用大模型，秒级完成，可进 CI。
`--online`：走真实 HTTP 全链路，多出路由准确率与引用精度两项，
但每题要等生成，30 题要几分钟，且会消耗 token。

用法
----
    python bench_quality.py                      # 离线评测
    python bench_quality.py -k 5                 # 换 top_k
    python bench_quality.py --no-rewrite         # 关掉低置信时的检索词改写
    python bench_quality.py --json out.json      # 落盘，便于 diff
    python bench_quality.py --baseline old.json  # 与上一版比对，报回退
    python bench_quality.py --online --password xxx
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))

EVAL_FILE = BASE / "eval_set.json"
CITE_RE = re.compile(r"\[(\d{1,2})\]")
# 拒答题的"诚实表述"。判拒答看这个，而不是看有没有引用：
# 一个负责任的回答常会列出"库里只有这些"来佐证确实没有，
# 那是负责任，不是硬凑。真正危险的是编出具体条款。
REFUSE_WORDS = ("没有找到", "未找到", "没能找到", "无法根据", "资料不足",
                "没有关于", "没有相关", "查不到", "没有规定", "暂无相关")


# ==========================================================================
# 工具函数
# ==========================================================================

def norm_title(text: str) -> str:
    """标题规范化：去空白、去书名号。

    检索结果的 document_title 来自索引时的元数据，标注里是文档表标题，
    两者偶尔差一个空格或书名号，直接字符串相等会制造假失败。
    """
    s = "".join(str(text or "").split())
    return s.replace("《", "").replace("》", "").replace("“", "").replace("”", "")


def load_set() -> dict:
    return json.loads(EVAL_FILE.read_text(encoding="utf-8"))


def hit_ranks(gold_docs: list[str], sources: list[dict], k: int) -> list[int]:
    """返回命中 gold 的名次列表（1 起）。"""
    gold = {norm_title(t) for t in gold_docs}
    return [i for i, s in enumerate(sources[:k], start=1) if norm_title(s.get("title")) in gold]


# ==========================================================================
# 离线评测
# ==========================================================================

async def eval_retrieval(item: dict, k: int, rewrite: bool, threshold: float) -> dict:
    from unified_app import retrieve, retrieve_knowledge       # 延迟导入：避免一开就跑模型

    t0 = time.perf_counter()
    if rewrite:
        _ctx, sources, best = await retrieve_knowledge(item["q"], k, threshold)
    else:
        _ctx, sources, best = await retrieve(item["q"], k)
    cost = time.perf_counter() - t0

    ranks = hit_ranks(item["gold_docs"], sources, k)
    top = ranks[0] if ranks else 0
    return {
        "id": item["id"], "type": item["type"], "q": item["q"],
        "hit1": top == 1, "hitk": bool(ranks),
        "mrr": (1.0 / top) if top else 0.0,
        "rank": top,
        "best_conf": round(float(best), 3),
        "refused": float(best) < threshold,
        "got": [f"{s.get('title')} / {s.get('section')}" for s in sources[:k]],
        "sec": round(cost, 2),
    }


def eval_data(item: dict, student_id: str) -> dict:
    from campus_tools import call_tool_ex

    t0 = time.perf_counter()
    text, card = call_tool_ex(item["tool"], dict(item.get("args") or {}), student_id)
    cost = time.perf_counter() - t0

    missing = [m for m in item["must"] if m not in text]
    return {
        "id": item["id"], "type": item["type"], "q": item["q"],
        "ok": not missing, "missing": missing,
        "has_card": bool(card),
        "preview": text.replace("\n", " ")[:150],
        "sec": round(cost, 2),
    }


async def run_offline(args) -> dict:
    from unified_app import kb_threshold

    data = load_set()
    sid = data["meta"]["student_id"]
    th = kb_threshold()
    k = args.k

    print(f"评测集：{EVAL_FILE.name}　共 {len(data['items'])} 题　top_k={k}　"
          f"拒答阈值={th}　改写={'开' if not args.no_rewrite else '关'}")
    print("-" * 68)

    rows: list[dict] = []
    t_all = time.perf_counter()

    for item in data["items"]:
        if item["type"] == "knowledge":
            r = await eval_retrieval(item, k, not args.no_rewrite, th)
            r["ok"] = r["hitk"] and not r["refused"]
            flag = "ok  " if r["ok"] else ("误拒" if r["refused"] else "miss")
            print(f"  {item['id']} {flag}  命中@{r['rank'] or '-'}  "
                  f"conf={r['best_conf']:.2f}  {item['q'][:22]}")
        elif item["type"] == "refuse":
            # 拒答题单独判：置信度低于阈值 = 正确拒答
            r = await eval_retrieval({**item, "gold_docs": []}, k, not args.no_rewrite, th)
            r["ok"] = r["refused"]
            print(f"  {item['id']} {'ok  ' if r['ok'] else '硬答'}  最高conf={r['best_conf']:.2f}"
                  f"  {item['q'][:22]}")
        else:
            r = eval_data(item, sid)
            print(f"  {item['id']} {'ok  ' if r['ok'] else 'FAIL'}  "
                  f"缺 {r['missing'] or '-'}  {item['q'][:22]}")
        rows.append(r)

    # 一次预热会让第一题偏慢，统计时剔除
    elapsed = time.perf_counter() - t_all
    summary = summarize(rows, k)
    summary["wall_sec"] = round(elapsed, 1)
    return {"meta": {"k": k, "threshold": th, "rewrite": not args.no_rewrite,
                     "built": time.strftime("%Y-%m-%d %H:%M")},
            "summary": summary, "items": rows}


def summarize(rows: list[dict], k: int) -> dict:
    kn = [r for r in rows if r["type"] == "knowledge"]
    rf = [r for r in rows if r["type"] == "refuse"]
    dt = [r for r in rows if r["type"] == "data"]

    def ratio(num: int, den: int) -> float:
        return round(num / den, 3) if den else 0.0

    return {
        "k": k,
        "n": len(rows),
        "knowledge": {
            "n": len(kn),
            "hit@1": ratio(sum(1 for r in kn if r["hit1"]), len(kn)),
            f"hit@{k}": ratio(sum(1 for r in kn if r["hitk"]), len(kn)),
            "mrr": round(sum(r["mrr"] for r in kn) / len(kn), 3) if kn else 0.0,
            "false_refuse": ratio(sum(1 for r in kn if r["refused"]), len(kn)),
        },
        "refuse": {
            "n": len(rf),
            "correct": sum(1 for r in rf if r["ok"]),
            "acc": ratio(sum(1 for r in rf if r["ok"]), len(rf)),
        },
        "data": {
            "n": len(dt),
            "passed": sum(1 for r in dt if r["ok"]),
            "acc": ratio(sum(1 for r in dt if r["ok"]), len(dt)),
            "card_rate": ratio(sum(1 for r in dt if r.get("has_card")), len(dt)),
        },
        "overall_ok": ratio(sum(1 for r in rows if r["ok"]), len(rows)),
    }


# ==========================================================================
# 线上评测（真实链路）
# ==========================================================================

def run_online(args, rows_offline: list[dict]) -> list[dict]:
    """走 HTTP 全链路：真实路由 + 真实回答 + 真实来源，算引用精度。

    只对 knowledge / refuse 题跑：出数题在离线档已经验过工具，再花一次生成
    没有新信息。
    """
    import requests

    port = args.port
    s = requests.Session()
    r = s.post(f"http://127.0.0.1:{port}/api/auth/login",
               json={"account": args.account, "password": args.password}, timeout=15)
    r.raise_for_status()
    csrf = s.cookies.get("ca_csrf", "")

    data = load_set()
    out: list[dict] = []
    for item in data["items"]:
        if item["type"] == "data":
            continue
        t0 = time.perf_counter()
        resp = s.post(f"http://127.0.0.1:{port}/api/ask",
                      json={"question": item["q"]},
                      headers={"X-CSRF-Token": csrf}, timeout=180)
        resp.raise_for_status()
        d = resp.json()
        cost = time.perf_counter() - t0

        answer = d.get("answer") or ""
        sources = d.get("sources") or []
        cites = sorted({int(x) for x in CITE_RE.findall(answer)})
        gold = {norm_title(t) for t in item.get("gold_docs", [])}
        cited_titles = [sources[n - 1].get("title") for n in cites if 0 < n <= len(sources)]
        good_cites = [t for t in cited_titles if norm_title(t) in gold]

        # 拒答题：看有没有明确承认答不了；可答题：看有没有一处引用落在 gold 里
        if item["type"] == "refuse":
            cite_ok = any(w in answer for w in REFUSE_WORDS)
        else:
            cite_ok = bool(cites) and bool(good_cites)
        # strict 是更严的口径：所有引用都必须落在 gold 里。
        # 主题族文档本来就多篇并列相关，strict 会低估，所以只作参考值报出。
        strict = bool(cites) and len(good_cites) == len(cited_titles)

        out.append({
            "id": item["id"], "q": item["q"], "route": d.get("route"),
            "answer_chars": len(answer), "cites": cites,
            "cited_titles": cited_titles, "cite_ok": cite_ok, "cite_strict": strict,
            "answer": answer[:400], "sec": round(cost, 2),
        })
        print(f"  {item['id']} route={str(d.get('route')):<9} 引用{len(cites)}处 "
              f"{'对' if cite_ok else '错':<2} {len(answer)}字 {item['q'][:18]}")
    return out


def summarize_online(rows: list[dict], items_by_id: dict) -> dict:
    kn = [r for r in rows if items_by_id[r["id"]]["type"] == "knowledge"]
    rf = [r for r in rows if items_by_id[r["id"]]["type"] == "refuse"]
    right_route = sum(1 for r in kn if r["route"] in ("knowledge", "both"))
    return {
        "route_acc": round(right_route / len(kn), 3) if kn else 0.0,
        "citation_hit": round(sum(1 for r in kn if r["cite_ok"]) / len(kn), 3) if kn else 0.0,
        "citation_strict": round(sum(1 for r in kn if r["cite_strict"]) / len(kn), 3) if kn else 0.0,
        "refuse_honest": round(sum(1 for r in rf if r["cite_ok"]) / len(rf), 3) if rf else 0.0,
        "avg_chars": round(sum(r["answer_chars"] for r in rows) / len(rows), 0) if rows else 0,
    }


# ==========================================================================
# 与基线比对
# ==========================================================================

def compare(prev: dict, cur: dict) -> None:
    print("\n与基线比对：" + str(prev.get("meta", {}).get("built", "?")))
    pairs = [
        ("hit@1", prev["summary"]["knowledge"].get("hit@1"), cur["summary"]["knowledge"]["hit@1"]),
        ("hit@k", prev["summary"]["knowledge"].get(f"hit@{cur['summary']['k']}"),
         cur["summary"]["knowledge"][f"hit@{cur['summary']['k']}"]),
        ("MRR", prev["summary"]["knowledge"]["mrr"], cur["summary"]["knowledge"]["mrr"]),
        ("出数准确率", prev["summary"]["data"]["acc"], cur["summary"]["data"]["acc"]),
        ("拒答准确率", prev["summary"]["refuse"]["acc"], cur["summary"]["refuse"]["acc"]),
    ]
    for name, a, b in pairs:
        if a is None:
            continue
        arrow = "持平" if abs(b - a) < 0.005 else ("↑ 改善" if b > a else "↓ 回退")
        print(f"  {name:<10} {a:.3f} → {b:.3f}  {arrow}")

    before = {r["id"]: r["ok"] for r in prev.get("items", [])}
    broke = [r["id"] for r in cur["items"] if before.get(r["id"]) and not r["ok"]]
    fixed = [r["id"] for r in cur["items"] if before.get(r["id"]) is False and r["ok"]]
    if broke:
        print(f"  变差：{'、'.join(broke)}")
    if fixed:
        print(f"  修好：{'、'.join(fixed)}")


# ==========================================================================
# 入口
# ==========================================================================

def print_report(res: dict) -> None:
    s = res["summary"]
    kn, rf, dt = s["knowledge"], s["refuse"], s["data"]
    k = s["k"]
    hitk = kn[f"hit@{k}"]
    print("\n" + "=" * 68)
    print(f"  知识库召回  {kn['n']:>2} 题   hit@1 {kn['hit@1']:.3f}   "
          f"hit@{k} {hitk:.3f}   MRR {kn['mrr']:.3f}   "
          f"误拒 {kn['false_refuse']:.3f}")
    print(f"  拒答边界    {rf['n']:>2} 题   正确拒答 {rf['correct']}/{rf['n']}   "
          f"准确率 {rf['acc']:.3f}")
    print(f"  出数正确    {dt['n']:>2} 题   通过 {dt['passed']}/{dt['n']}   "
          f"准确率 {dt['acc']:.3f}   带卡片 {dt['card_rate']:.3f}")
    print(f"  总计通过率  {s['overall_ok']:.3f}   耗时 {s['wall_sec']}s")
    if "online" in res:
        o = res["online"]
        print(f"  线上路由准确率 {o['route_acc']:.3f}   引用命中 {o['citation_hit']:.3f}"
              f"（严格全中 {o['citation_strict']:.3f}）   拒答诚实 {o['refuse_honest']:.3f}"
              f"   平均 {o['avg_chars']} 字")
    print("=" * 68)

    bad = [r for r in res["items"] if not r["ok"]]
    if bad:
        print("\n失败明细：")
        for r in bad:
            if r["type"] == "knowledge":
                golds = next(i["gold_docs"] for i in load_set()["items"] if i["id"] == r["id"])
                # 召回成功但被阈值拒掉，和压根没召回，是两种病，不能混着报
                if r.get("refused") and r["hitk"]:
                    print(f"  {r['id']} 召回正确却判成『资料不足』(conf={r['best_conf']:.2f} < 阈值)，"
                          f"期望{'|'.join(golds)}，实际排名 {r['rank']}")
                else:
                    print(f"  {r['id']} 期望{'|'.join(golds)}")
                    print(f"       实际 {r['got']}")
            elif r["type"] == "refuse":
                print(f"  {r['id']} 该拒答却答了，最高 conf={r['best_conf']:.2f}，检索到 {r['got'][:1]}")
            else:
                print(f"  {r['id']} 缺 {r['missing']}　输出：{r['preview'][:70]}")
    else:
        print("\n全部通过。")


def main() -> None:
    p = argparse.ArgumentParser(description="30 题质量评测")
    p.add_argument("-k", type=int, default=3, help="检索 top_k，默认 3")
    p.add_argument("--no-rewrite", action="store_true", help="关闭低置信时的检索词改写")
    p.add_argument("--json", default="", help="结果落盘路径")
    p.add_argument("--baseline", default="", help="与上一版结果比对")
    p.add_argument("--online", action="store_true", help="额外跑真实 HTTP 全链路")
    p.add_argument("--port", type=int, default=8030)
    p.add_argument("--account", default="3125160144")
    p.add_argument("--password", default="campus2026")
    args = p.parse_args()

    res = asyncio.run(run_offline(args))

    if args.online:
        print("\n线上全链路（会调用大模型，每题几秒）：")
        online_rows = run_online(args, res["items"])
        by_id = {i["id"]: i for i in load_set()["items"]}
        res["online"] = summarize_online(online_rows, by_id)
        res["online_items"] = online_rows

    print_report(res)

    if args.baseline and Path(args.baseline).exists():
        compare(json.loads(Path(args.baseline).read_text(encoding="utf-8")), res)

    if args.json:
        path = Path(args.json)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\n结果已写入 {path}")


if __name__ == "__main__":
    main()
