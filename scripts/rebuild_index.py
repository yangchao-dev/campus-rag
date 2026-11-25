# -*- coding: utf-8 -*-
"""在百篇级语料上重建索引，并输出规模统计。

用法：
    python scripts/rebuild_index.py [--strategy semantic|fixed]
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.core.database import SessionLocal, init_db  # noqa: E402
from app.models.entities import Chunk, Document  # noqa: E402
from app.rag.retrievers.bm25_retriever import get_bm25_retriever  # noqa: E402
from app.rag.retrievers.vector_store import get_vector_store  # noqa: E402
from app.services.indexing_service import IndexingService  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--strategy", default="semantic", choices=["semantic", "fixed"])
    args = ap.parse_args()

    init_db()
    t0 = time.time()

    db = SessionLocal()
    get_vector_store().reset()
    db.query(Chunk).delete()
    db.query(Document).delete()
    db.commit()

    svc = IndexingService(db)
    files = sorted((ROOT / "data" / "samples").glob("*.md"))
    total = 0
    for i, fp in enumerate(files, 1):
        r = svc.index_file(fp, strategy=args.strategy, rebuild=True)
        total += r.chunk_count
        # 每篇都输出进度：早期版本只在每 20 篇打一次，
        # 一旦某篇卡住（如模型联网超时）就完全看不到进展。
        print(f"  [{i:>3}/{len(files)}] {fp.stem} -> {r.chunk_count} 片段 "
              f"(累计 {total})", flush=True)
    db.close()

    get_bm25_retriever().load_from_vector_store()
    elapsed = time.time() - t0

    db = SessionLocal()
    sizes = sorted(c.char_count for c in db.query(Chunk).all())
    n_doc = db.query(Document).count()
    db.close()

    if not sizes:
        print("!! 未生成任何片段")
        return 1

    print("\n" + "=" * 60)
    print(f"策略={args.strategy}  耗时={elapsed:.1f}s")
    print(f"文档数={n_doc}   片段数={len(sizes)}")
    print(f"片段字数 min={sizes[0]}  中位={sizes[len(sizes)//2]}  max={sizes[-1]}  "
          f"均值={sum(sizes)/len(sizes):.0f}")
    print(f"片段总字数={sum(sizes)}")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
