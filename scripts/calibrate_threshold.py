"""拒答阈值标定脚本（支撑实验四 E4）。

原理：拒答判定基于「最高原始余弦相似度」。知识库内问题与知识库外问题
的相似度分布通常存在可分离的间隔，本脚本实测两者分布并给出建议阈值。

用法：
    python scripts/calibrate_threshold.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.core.config import get_settings  # noqa: E402
from app.core.database import SessionLocal, init_db  # noqa: E402
from app.models.entities import Chunk, Document  # noqa: E402
from app.rag.retrievers.bm25_retriever import get_bm25_retriever  # noqa: E402
from app.rag.retrievers.hybrid_retriever import get_hybrid_retriever  # noqa: E402
from app.rag.retrievers.vector_store import get_vector_store  # noqa: E402
from app.services.indexing_service import IndexingService  # noqa: E402


def reindex_all(strategy: str = "semantic") -> None:
    """清空并重建索引。"""
    db = SessionLocal()
    try:
        store = get_vector_store()
        store.reset()
        db.query(Chunk).delete()
        db.query(Document).delete()
        db.commit()

        svc = IndexingService(db)
        for fp in sorted((ROOT / "data" / "samples").glob("*.md")):
            r = svc.index_file(fp, strategy=strategy, rebuild=True)
            print(f"  {r.title}: {r.chunk_count} 片段")
        get_bm25_retriever().load_from_vector_store()
    finally:
        db.close()


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    idx = min(int(len(s) * p), len(s) - 1)
    return s[idx]


def main() -> int:
    settings = get_settings()
    ds = ROOT / "data" / "eval_set.jsonl"
    samples = [json.loads(line) for line in ds.read_text(encoding="utf-8").splitlines() if line.strip()]

    init_db()
    print("=" * 68)
    print(" 重建索引")
    print("=" * 68)
    reindex_all(settings.chunk_strategy)

    retriever = get_hybrid_retriever()
    inside: list[float] = []
    outside: list[float] = []

    print("\n" + "=" * 68)
    print(f" 置信度实测（模式 {settings.retrieve_mode}，指标 = 最高原始余弦相似度）")
    print("=" * 68)

    for s in samples:
        hits = retriever.retrieve(s["question"], mode=settings.retrieve_mode, top_k=3)
        best = max((h.vec_raw for h in hits), default=0.0)
        if s.get("gold_doc"):
            inside.append(best)
        else:
            outside.append(best)

    print(f"\n知识库内问题（{len(inside)} 条）")
    print(f"  min={min(inside, default=0):.4f}  P10={percentile(inside,0.1):.4f}  "
          f"中位={percentile(inside,0.5):.4f}  max={max(inside, default=0):.4f}")
    print(f"\n知识库外问题（{len(outside)} 条）")
    print(f"  min={min(outside, default=0):.4f}  P50={percentile(outside,0.5):.4f}  "
          f"P90={percentile(outside,0.9):.4f}  max={max(outside, default=0):.4f}")

    # 用「最大化分类准确率」的方式搜索阈值
    lo = min(inside + outside, default=0.0)
    hi = max(inside + outside, default=1.0)
    best_t, best_acc = lo, -1.0
    steps = 200
    for i in range(steps + 1):
        t = lo + (hi - lo) * i / steps
        # 阈值 t：低于 t 判为「知识库外」
        correct = sum(1 for v in inside if v >= t) + sum(1 for v in outside if v < t)
        acc = correct / max(len(inside) + len(outside), 1)
        if acc > best_acc:
            best_acc, best_t = acc, t

    print(f"\n建议阈值：{best_t:.3f}（在该评测集上分类准确率 {best_acc:.1%}）")
    print(f"当前配置 REFUSE_THRESHOLD={settings.refuse_threshold}")

    print("\n各问题最高相似度明细：")
    for s in samples:
        hits = retriever.retrieve(s["question"], mode=settings.retrieve_mode, top_k=1)
        best = hits[0].vec_raw if hits else 0.0
        tag = "内" if s.get("gold_doc") else "外"
        print(f"  [{tag}] {best:.4f}  {s['question'][:34]}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
