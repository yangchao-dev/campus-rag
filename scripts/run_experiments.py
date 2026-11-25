"""实验编排脚本：一键复现论文第 6 章全部对比实验。

实验列表：
  e1  切分策略对比（semantic vs fixed）
  e2  检索模式对比（vector_only / bm25_only / hybrid / hybrid_rerank）
  e3  融合权重 α 扫描
  e4  拒答阈值标定
  all 全部执行

用法：
    python scripts/run_experiments.py --exp all
    python scripts/run_experiments.py --exp e1
    python scripts/run_experiments.py --exp e3 --alpha 0.0 0.3 0.5 0.7 0.9 1.0

结果写入 output/exp/ 目录（Markdown + JSON 双份）。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import app.rag.retrievers.hybrid_retriever as hr  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.database import SessionLocal, init_db  # noqa: E402
from app.models.entities import Chunk, Document  # noqa: E402
from app.rag.retrievers.bm25_retriever import get_bm25_retriever  # noqa: E402
from app.rag.retrievers.hybrid_retriever import HybridRetriever  # noqa: E402
from app.rag.retrievers.vector_store import get_vector_store  # noqa: E402
from app.services.indexing_service import IndexingService  # noqa: E402
from app.utils.logger import get_logger  # noqa: E402
from scripts import evaluate as ev  # noqa: E402

logger = get_logger("run_experiments")

OUT_DIR = ROOT / "output" / "exp"
DATASETS = {
    "A原词": ROOT / "data" / "eval_set.gold.jsonl",
    "B改写": ROOT / "data" / "eval_set.paraphrase.gold.jsonl",
}


# ---------- 语料规模元信息 ----------

def corpus_meta() -> dict:
    """记录当前语料规模，便于对比「小语料 vs 百篇语料」的实验结论。"""
    files = sorted((ROOT / "data" / "samples").glob("*.md"))
    chars = sum(len(p.read_text(encoding="utf-8")) for p in files)
    return {
        "文档数": len(files),
        "语料总字数": chars,
        "语料来源": "原始人工 4 篇 + 自动生成 132 篇（scripts/gen_corpus.py）",
    }


# ---------- 索引管理 ----------

def build_index(strategy: str) -> int:
    """清空并按指定策略重建索引，返回片段总数。"""
    from app.models.entities import MessageSource  # noqa: PLC0415

    db = SessionLocal()
    try:
        get_vector_store().reset()
        # 引用溯源表 chunk_id 外键指向 kb_chunk，必须先清
        db.query(MessageSource).delete()
        db.query(Chunk).delete()
        db.query(Document).delete()
        db.commit()

        svc = IndexingService(db)
        total = 0
        for fp in sorted((ROOT / "data" / "samples").glob("*.md")):
            r = svc.index_file(fp, strategy=strategy, rebuild=True)
            total += r.chunk_count
        db.close()
    finally:
        pass
    get_bm25_retriever().load_from_vector_store()
    return total


def load_datasets() -> dict[str, list[dict]]:
    out = {}
    for k, p in DATASETS.items():
        out[k] = ev.load_dataset(p) if p.exists() else []
    return out


def _use_retriever(alpha: float, enable_rerank: bool = False) -> None:
    """重建检索器单例（绕过配置缓存）。"""
    s = get_settings()
    hr._hybrid = HybridRetriever(
        alpha=alpha,
        top_n=s.retrieve_top_n,
        fusion_top_n=s.fusion_top_n,
        rerank_top_k=s.rerank_top_k,
        rerank_model=s.rerank_model,
        enable_rerank=enable_rerank,
    )


def _save(name: str, payload: dict) -> None:
    """保存实验结果。

    语料规模写入独立的 `_meta` 字段而不是顶层展开：
    E1/E2/E3 的结果字典顶层是「策略名/模式名」，混入元信息会破坏遍历逻辑。
    传 `_flat=True` 的（E4，平铺结构）直接展开，保持下游读取方式不变。
    """
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if payload.pop("_flat", False):
        wrapped = {"_meta": corpus_meta(), **payload}
    else:
        wrapped = {"_meta": corpus_meta(), "result": payload}
    (OUT_DIR / f"{name}.json").write_text(
        json.dumps(wrapped, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"  已写入 {OUT_DIR / (name + '.json')}")


# ---------- E1 切分策略 ----------

def exp_e1(data: dict[str, list[dict]]) -> dict:
    print("\n" + "=" * 70)
    print(" E1 切分策略对比")
    print("=" * 70)
    s = get_settings()
    _use_retriever(s.fusion_alpha, s.rerank_enabled)

    result: dict = {}
    for strategy in ["semantic", "fixed"]:
        n = build_index(strategy)
        db = SessionLocal()
        sizes = [c.char_count for c in db.query(Chunk).all()]
        db.close()
        avg = sum(sizes) / max(len(sizes), 1)
        print(f"\n  切分策略={strategy}  片段数={n}  平均 {avg:.0f} 字/片段")

        row = {"片段数": n, "平均片段字数": round(avg, 1)}
        for k, samples in data.items():
            if not samples:
                continue
            m = ev.evaluate_mode(samples, "hybrid", top_k=5)
            row[k] = m
            print(
                f"    {k}: Hit@1={m['Hit@1']:.4f}  Hit@3={m['Hit@3']:.4f}  "
                f"MRR={m['MRR']:.4f}  上下文3条={m['上下文3条字数']:.0f}字"
            )
        result[strategy] = row

    # 恢复语义索引（系统默认状态）
    build_index("semantic")
    _save("E1_chunk_strategy", result)
    return result


# ---------- E2 检索模式 ----------

def exp_e2(data: dict[str, list[dict]]) -> dict:
    print("\n" + "=" * 70)
    print(" E2 检索模式对比")
    print("=" * 70)
    s = get_settings()
    build_index(s.chunk_strategy)
    _use_retriever(s.fusion_alpha, s.rerank_enabled)

    result: dict = {}
    for k, samples in data.items():
        if not samples:
            continue
        print(f"\n  --- 评测集 {k}（{len(samples)} 题）---")
        rows = {m: ev.evaluate_mode(samples, m, top_k=5) for m in ev.DEFAULT_MODES}
        ev.print_table(rows)
        result[k] = rows

    _save("E2_retrieve_modes", result)
    return result


# ---------- E3 α 扫描 ----------

def exp_e3(data: dict[str, list[dict]], alphas: list[float]) -> dict:
    print("\n" + "=" * 70)
    print(" E3 融合权重 α 扫描")
    print("=" * 70)
    s = get_settings()
    build_index(s.chunk_strategy)

    header = f"{'α':>8} | " + " | ".join(f"{k} Hit@1  {k} MRR" for k in data)
    print("\n" + header)
    print("-" * len(header))

    rows: dict[str, dict] = {}
    for a in alphas:
        _use_retriever(a, enable_rerank=False)
        entry: dict = {}
        cells = []
        for k, samples in data.items():
            if not samples:
                continue
            m = ev.evaluate_mode(samples, "hybrid", top_k=5)
            entry[k] = {"Hit@1": m["Hit@1"], "MRR": m["MRR"]}
            cells.append(f"{m['Hit@1']:>10.4f} {m['MRR']:>9.4f}")
        label = f"{a:.1f}"
        if abs(a) < 1e-9:
            label += "(BM25)"
        elif abs(a - 1.0) < 1e-9:
            label += "(向量)"
        print(f"{label:>8} | " + " | ".join(cells))
        rows[f"{a:.1f}"] = entry

    _use_retriever(s.fusion_alpha, s.rerank_enabled)
    _save("E3_alpha_sweep", rows)
    return rows


# ---------- E4 拒答阈值 ----------

def exp_e4(data: dict[str, list[dict]]) -> dict:
    print("\n" + "=" * 70)
    print(" E4 拒答阈值标定")
    print("=" * 70)
    s = get_settings()
    build_index(s.chunk_strategy)
    _use_retriever(s.fusion_alpha, s.rerank_enabled)

    retriever = hr.get_hybrid_retriever()
    inside: list[float] = []
    outside: list[float] = []
    for smp in data.get("A原词", []):
        hits = retriever.retrieve(smp["question"], mode=s.retrieve_mode, top_k=3)
        # 用 confidence 而非 vec_raw：启用重排后实际拒答判定依据重排分，
        # 标定必须测同一个信号，否则阈值与实际行为不一致。
        best = max((h.confidence for h in hits), default=0.0)
        (inside if smp.get("gold_doc") else outside).append(best)

    if not inside or not outside:
        print("  ! 评测集不足，跳过")
        return {}

    print(f"\n  知识库内（{len(inside)} 条）min={min(inside):.4f} 中位={_pct(inside,0.5):.4f} max={max(inside):.4f}")
    print(f"  知识库外（{len(outside)} 条）min={min(outside):.4f} 中位={_pct(outside,0.5):.4f} max={max(outside):.4f}")

    lo = min(inside + outside)
    hi = max(inside + outside)
    grid = [lo + (hi - lo) * i / 400 for i in range(401)]
    accs = []
    for t in grid:
        correct = sum(1 for v in inside if v >= t) + sum(1 for v in outside if v < t)
        accs.append(correct / (len(inside) + len(outside)))

    best_acc = max(accs)
    # 取「最优平台」的中点，而不是第一个达到最大值的点：
    # 在平台内任意取值准确率相同，取中点对分布漂移更稳健。
    plateau = [grid[i] for i, a in enumerate(accs) if abs(a - best_acc) < 1e-12]
    p_lo, p_hi = plateau[0], plateau[-1]
    best_t = (p_lo + p_hi) / 2

    print(f"\n  最优阈值平台 [{p_lo:.4f}, {p_hi:.4f}]，分类准确率 {best_acc:.1%}")
    print(f"  采用平台中点 {best_t:.4f}（对分布漂移更稳健）")
    print(f"  当前配置 REFUSE_THRESHOLD={s.refuse_threshold}")

    out = {
        "inside": {"min": min(inside), "median": _pct(inside, 0.5), "max": max(inside), "n": len(inside)},
        "outside": {"min": min(outside), "median": _pct(outside, 0.5), "max": max(outside), "n": len(outside)},
        "plateau": [round(p_lo, 4), round(p_hi, 4)],
        "suggested_threshold": round(best_t, 4),
        "accuracy": round(best_acc, 4),
        "configured": s.refuse_threshold,
        "signal": "rerank_score" if s.rerank_enabled else "vec_raw_cosine",
    }
    _save("E4_refuse_threshold", {"_flat": True, **out})
    return out


def _pct(values: list[float], p: float) -> float:
    s = sorted(values)
    return s[min(int(len(s) * p), len(s) - 1)]


# ---------- 入口 ----------

def main() -> int:
    p = argparse.ArgumentParser(description="复现论文对比实验")
    p.add_argument("--exp", default="all", choices=["e1", "e2", "e3", "e4", "all"])
    p.add_argument(
        "--alpha",
        nargs="*",
        type=float,
        default=[0.0, 0.3, 0.5, 0.7, 0.9, 1.0],
        help="E3 扫描的 α 取值",
    )
    args = p.parse_args()

    init_db()
    data = load_datasets()
    meta = corpus_meta()
    print("=" * 70)
    print(" CampusRAG 实验复现")
    print(f"   语料规模：{meta['文档数']} 篇 / {meta['语料总字数']} 字")
    for k, v in data.items():
        n_eff = sum(1 for x in v if x.get("gold_doc"))
        print(f"   评测集 {k}: {len(v)} 题（其中可检索 {n_eff} 题，越界"
              f" {len(v) - n_eff} 题）")
    print("=" * 70)

    todo = ["e1", "e2", "e3", "e4"] if args.exp == "all" else [args.exp]
    for name in todo:
        if name == "e1":
            exp_e1(data)
        elif name == "e2":
            exp_e2(data)
        elif name == "e3":
            exp_e3(data, args.alpha)
        elif name == "e4":
            exp_e4(data)

    print("\n全部实验完成。结果目录：" + str(OUT_DIR))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
