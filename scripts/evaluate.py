"""检索评测脚本（毕业论文第 6 章实验载体）。

指标：
  Hit@K           正确片段出现在前 K 条中的比例
  MRR             首个正确片段排名的倒数均值
  NDCG@K          考虑排序位置的归一化折损累积增益
  平均上下文3条字数  实际送入 LLM 的 Top-3 上下文总字数（噪声量指标）

⚠️ 相关性命中的两个坑（都已修复，写论文时可作为"实验方法"细节）：
  1. 不能用 `"" in gold_section` 判断章节命中——section_path 为空时恒为真，
     会让「固定长度切分」（无结构信息）虚假地 100% 命中。现改用 gold_text
     内容匹配，仅当无 gold_text 时才退回章节匹配。
  2. 匹配前必须做空白归一化。条文正文切分后保留换行（「：\\n（一）」），
     而 gold_text 不含换行，直接 `in` 匹配会产生大量假阴性——
     实测曾把「Top-1 就是正确答案」的样本误判为未命中，Hit@5 虚低 20 个百分点。

评测集格式（JSONL）：
  {"question": "...", "gold_doc": "本科生学籍管理规定",
   "gold_sections": ["第三章 学制与学习年限 > 第六条"],
   "gold_text": "本科生标准学制为四年。学生可以在标准学制基础上延长学",
   "type": "fact"}
  gold_doc 为空表示知识库外问题，不计入检索指标（用于拒答评测）。

用法：
  python scripts/evaluate.py --dataset data/eval_set.gold.jsonl --compare
  python scripts/evaluate.py --dataset data/eval_set.gold.jsonl --modes vector_only hybrid
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.core.config import get_settings  # noqa: E402
from app.rag.retrievers.hybrid_retriever import get_hybrid_retriever  # noqa: E402
from app.utils.logger import get_logger  # noqa: E402

logger = get_logger("evaluate")

DEFAULT_MODES = ["vector_only", "bm25_only", "hybrid", "hybrid_rerank"]

_WS_RE = re.compile(r"\s+")
# 实际送入 LLM 的上下文条数（用于噪声量统计）
SERVED_TOP_K = 3


def _norm(text: str) -> str:
    """移除全部空白字符，用于跨换行的稳健子串匹配。"""
    return _WS_RE.sub("", text)


def load_dataset(path: Path) -> list[dict[str, Any]]:
    samples = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            samples.append(json.loads(line))
    return samples


def is_relevant(hit, sample: dict[str, Any]) -> bool:
    """判定某条召回是否命中标准答案。"""
    gold_doc = sample.get("gold_doc", "")
    if not gold_doc:
        return False  # 知识库外问题不参与检索指标

    doc_title = str(hit.metadata.get("document_title", ""))
    if gold_doc not in doc_title:
        return False

    gold_text = sample.get("gold_text", "")
    if gold_text:
        return _norm(gold_text) in _norm(hit.content)

    gold_sections = sample.get("gold_sections") or []
    if not gold_sections:
        return True  # 只要求文档级命中

    section = hit.section_path or ""
    if not section:
        return False  # 无结构信息，无法做章节级判定
    return any(gs in section or section in gs for gs in gold_sections)


def hit_at_k(flags: list[bool], k: int) -> float:
    return 1.0 if any(flags[:k]) else 0.0


def mrr(flags: list[bool]) -> float:
    for i, f in enumerate(flags, start=1):
        if f:
            return 1.0 / i
    return 0.0


def ndcg_at_k(flags: list[bool], k: int) -> float:
    """二值相关性下的 NDCG。"""
    dcg = sum((1.0 / math.log2(i + 1)) for i, f in enumerate(flags[:k], start=1) if f)
    ideal = sum((1.0 / math.log2(i + 1)) for i in range(1, min(sum(flags), k) + 1))
    return dcg / ideal if ideal > 0 else 0.0


def evaluate_mode(
    samples: list[dict[str, Any]],
    mode: str,
    top_k: int = 5,
) -> dict[str, float]:
    """对单一检索模式跑完整评测集。"""
    retriever = get_hybrid_retriever()
    acc = {"Hit@1": 0.0, "Hit@3": 0.0, "Hit@5": 0.0, "MRR": 0.0, "NDCG@5": 0.0}
    ctx_chars = 0
    n = 0

    for s in samples:
        if not s.get("gold_doc"):
            continue
        hits = retriever.retrieve(s["question"], mode=mode, top_k=top_k)
        flags = [is_relevant(h, s) for h in hits]

        acc["Hit@1"] += hit_at_k(flags, 1)
        acc["Hit@3"] += hit_at_k(flags, 3)
        acc["Hit@5"] += hit_at_k(flags, 5)
        acc["MRR"] += mrr(flags)
        acc["NDCG@5"] += ndcg_at_k(flags, 5)
        ctx_chars += sum(len(h.content) for h in hits[:SERVED_TOP_K])
        n += 1

    if n == 0:
        return acc
    out = {k: round(v / n, 4) for k, v in acc.items()}
    out[f"上下文{SERVED_TOP_K}条字数"] = round(ctx_chars / n, 1)
    out["样本数"] = n
    return out


def print_table(results: dict[str, dict[str, float]]) -> None:
    """打印对比表格（Markdown，可直接贴进论文）。"""
    ctx_col = f"上下文{SERVED_TOP_K}条字数"
    cols = ["Hit@1", "Hit@3", "Hit@5", "MRR", "NDCG@5", ctx_col]
    print()
    print("| 检索模式 | " + " | ".join(cols) + " |")
    print("|---" * (len(cols) + 1) + "|")
    for mode, m in results.items():
        cells = []
        for c in cols:
            v = m.get(c, 0)
            cells.append(f"{v:.0f}" if c == ctx_col else f"{v:.4f}")
        print(f"| {mode} | " + " | ".join(cells) + " |")
    print()


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="CampusRAG 检索评测")
    p.add_argument("--dataset", default="data/eval_set.gold.jsonl", help="评测集路径")
    p.add_argument("--modes", nargs="*", default=None, help="检索模式列表")
    p.add_argument("--top-k", type=int, default=5, help="截断深度")
    p.add_argument("--compare", action="store_true", help="多模式对比（E2 实验）")
    p.add_argument("--out", default=None, help="结果写入 JSON 文件")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    ds_path = Path(args.dataset)
    if not ds_path.is_absolute():
        ds_path = ROOT / ds_path
    if not ds_path.exists():
        print(f"!! 评测集不存在：{ds_path}")
        print("   请先运行 python scripts/build_eval_gold.py 生成带 gold_text 的评测集")
        return 1

    samples = load_dataset(ds_path)
    settings = get_settings()
    print("=" * 68)
    print(f" 检索评测：{ds_path.name}（{len(samples)} 个样本）")
    print(
        f" 切分策略={settings.chunk_strategy}  α={settings.fusion_alpha}  "
        f"重排={'on' if settings.rerank_enabled else 'off'}  "
        f"嵌入={settings.embedding_model}"
    )
    print("=" * 68)

    modes = args.modes or DEFAULT_MODES
    results = {m: evaluate_mode(samples, m, args.top_k) for m in modes}
    print_table(results)

    if args.out:
        out_path = Path(args.out)
        if not out_path.is_absolute():
            out_path = ROOT / out_path
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(
                {
                    "dataset": ds_path.name,
                    "chunk_strategy": settings.chunk_strategy,
                    "fusion_alpha": settings.fusion_alpha,
                    "rerank_enabled": settings.rerank_enabled,
                    "embedding_model": settings.embedding_model,
                    "results": results,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"结果已写入：{out_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
