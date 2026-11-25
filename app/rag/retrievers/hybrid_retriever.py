"""混合检索与重排（创新点 2 核心实现）。

两阶段检索流程：
  Stage 1 召回：向量检索 Top-N 与 BM25 检索 Top-N 并行执行；
  Stage 2 融合：min-max 归一化后加权求和
                final_score = alpha * norm(vec) + (1 - alpha) * norm(bm25)
                取融合后 Top-F 进入重排候选；
  Stage 3 重排：CrossEncoder（bge-reranker）精排，取 Top-K 作为最终上下文。

⚠️ 关于拒答阈值的重要说明：
  min-max 归一化会让最高分**恒为 1.0**，因此归一化后的融合分不能用作
  绝对置信度（早期版本直接拿融合分判拒答，导致阈值永远触发不了）。
  本模块额外保留 `vec_raw`（原始余弦相似度，具有绝对意义），
  拒答判定一律基于 vec_raw。这是把「排序分」与「置信度分」分离的设计。
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any, Literal

from app.core.config import get_settings
from app.utils.logger import get_logger

logger = get_logger(__name__)

RetrieveMode = Literal["vector_only", "bm25_only", "hybrid", "hybrid_rerank"]

_reranker = None
_reranker_lock = threading.Lock()


@dataclass
class RetrievedChunk:
    """统一检索结果结构。

    score / vec_score / bm25_score 为**归一化**分值，仅用于排序与展示；
    vec_raw 为**原始余弦相似度**，用于拒答判定与实验分析。
    """

    chunk_id: str
    content: str
    score: float
    metadata: dict[str, Any] = field(default_factory=dict)
    vec_score: float = 0.0
    bm25_score: float = 0.0
    rerank_score: float = 0.0
    vec_raw: float = 0.0
    bm25_raw: float = 0.0

    @property
    def document_id(self) -> int:
        return int(self.metadata.get("document_id", 0))

    @property
    def chunk_no(self) -> int:
        return int(self.metadata.get("seq_no", 0))

    @property
    def section_path(self) -> str:
        return str(self.metadata.get("section_path", "") or "")

    @property
    def confidence(self) -> float:
        """置信度：优先用重排分（若有），否则用原始向量余弦相似度。

        该值具有绝对意义，是拒答判定的唯一依据。
        """
        if self.rerank_score:
            return float(self.rerank_score)
        return float(self.vec_raw)


def _minmax(values: list[float]) -> list[float]:
    """min-max 归一化；全相同则归为 1.0。"""
    if not values:
        return []
    lo, hi = min(values), max(values)
    if hi - lo < 1e-9:
        return [1.0] * len(values)
    return [(v - lo) / (hi - lo) for v in values]


class HybridRetriever:
    """向量 + BM25 混合检索，可选 CrossEncoder 重排。"""

    def __init__(
        self,
        alpha: float = 0.7,
        top_n: int = 20,
        fusion_top_n: int = 10,
        rerank_top_k: int = 3,
        rerank_model: str = "",
        enable_rerank: bool = False,
    ) -> None:
        self.alpha = alpha
        self.top_n = top_n
        self.fusion_top_n = fusion_top_n
        self.rerank_top_k = rerank_top_k
        self.rerank_model = rerank_model
        self.enable_rerank = enable_rerank

    # ---------- 重排模型 ----------

    @property
    def reranker(self):
        """惰性加载 CrossEncoder 重排模型。"""
        global _reranker
        if not self.enable_rerank or not self.rerank_model:
            return None
        if _reranker is None:
            with _reranker_lock:
                if _reranker is None:
                    from sentence_transformers import CrossEncoder

                    logger.info("加载重排模型 {}", self.rerank_model)
                    _reranker = CrossEncoder(self.rerank_model, device="cpu")
                    logger.info("重排模型加载完成")
        return _reranker

    # ---------- 单路检索 ----------

    def _vector_search(self, query: str, top_n: int) -> list[dict[str, Any]]:
        from app.rag.retrievers.embedding_service import get_embedding_service
        from app.rag.retrievers.vector_store import get_vector_store

        emb = get_embedding_service().encode_query(query)
        return get_vector_store().query(emb, top_n=top_n)

    def _bm25_search(self, query: str, top_n: int) -> list[dict[str, Any]]:
        from app.rag.retrievers.bm25_retriever import get_bm25_retriever

        retriever = get_bm25_retriever()
        if retriever.size == 0:
            retriever.load_from_vector_store()
        return retriever.search(query, top_n=top_n)

    # ---------- 融合 ----------

    def _fuse(
        self,
        vec_results: list[dict[str, Any]],
        bm25_results: list[dict[str, Any]],
        alpha: float,
    ) -> list[RetrievedChunk]:
        """加权融合两路召回结果，同时保留各自原始分。"""
        vec_scores = _minmax([r["score"] for r in vec_results])
        bm25_scores = _minmax([r["score"] for r in bm25_results])

        merged: dict[str, RetrievedChunk] = {}

        for r, norm in zip(vec_results, vec_scores):
            cid = r["chunk_id"]
            merged[cid] = RetrievedChunk(
                chunk_id=cid,
                content=r["content"],
                score=alpha * norm,
                metadata=r.get("metadata") or {},
                vec_score=norm,
                vec_raw=float(r["score"]),
            )

        for r, norm in zip(bm25_results, bm25_scores):
            cid = r["chunk_id"]
            raw = float(r["score"])
            if cid in merged:
                merged[cid].score += (1 - alpha) * norm
                merged[cid].bm25_score = norm
                merged[cid].bm25_raw = raw
            else:
                merged[cid] = RetrievedChunk(
                    chunk_id=cid,
                    content=r["content"],
                    score=(1 - alpha) * norm,
                    metadata=r.get("metadata") or {},
                    bm25_score=norm,
                    bm25_raw=raw,
                )

        return sorted(merged.values(), key=lambda x: x.score, reverse=True)

    # ---------- 重排 ----------

    def _rerank(self, query: str, candidates: list[RetrievedChunk]) -> list[RetrievedChunk]:
        model = self.reranker
        if model is None or not candidates:
            return candidates

        pairs = [(query, c.content) for c in candidates]
        scores = model.predict(pairs, show_progress_bar=False)
        for c, s in zip(candidates, scores):
            c.rerank_score = float(s)
        return sorted(candidates, key=lambda x: x.rerank_score, reverse=True)

    # ---------- 主入口 ----------

    def retrieve(
        self,
        query: str,
        mode: RetrieveMode | None = None,
        top_k: int | None = None,
    ) -> list[RetrievedChunk]:
        """执行检索，返回最终 Top-K 片段。"""
        settings = get_settings()
        mode = mode or settings.retrieve_mode  # type: ignore[assignment]
        top_k = top_k or self.rerank_top_k

        if mode == "vector_only":
            raw = self._vector_search(query, self.top_n)
            chunks = [
                RetrievedChunk(
                    chunk_id=r["chunk_id"],
                    content=r["content"],
                    score=float(r["score"]),
                    metadata=r.get("metadata") or {},
                    vec_score=float(r["score"]),
                    vec_raw=float(r["score"]),
                )
                for r in raw
            ]
            return chunks[:top_k]

        if mode == "bm25_only":
            raw = self._bm25_search(query, self.top_n)
            chunks = [
                RetrievedChunk(
                    chunk_id=r["chunk_id"],
                    content=r["content"],
                    score=float(r["score"]),
                    metadata=r.get("metadata") or {},
                    bm25_score=float(r["score"]),
                    bm25_raw=float(r["score"]),
                )
                for r in raw
            ]
            return chunks[:top_k]

        # hybrid / hybrid_rerank
        vec_results = self._vector_search(query, self.top_n)
        bm25_results = self._bm25_search(query, self.top_n)
        fused = self._fuse(vec_results, bm25_results, self.alpha)[: self.fusion_top_n]

        if mode == "hybrid_rerank":
            fused = self._rerank(query, fused)

        return fused[:top_k]

    def retrieve_for_experiment(
        self, query: str, mode: RetrieveMode, top_k: int
    ) -> list[RetrievedChunk]:
        """对比实验入口：显式指定检索模式与 Top-K，不受配置影响。"""
        return self.retrieve(query, mode=mode, top_k=top_k)


_hybrid: HybridRetriever | None = None


def get_hybrid_retriever() -> HybridRetriever:
    global _hybrid
    if _hybrid is None:
        s = get_settings()
        _hybrid = HybridRetriever(
            alpha=s.fusion_alpha,
            top_n=s.retrieve_top_n,
            fusion_top_n=s.fusion_top_n,
            rerank_top_k=s.rerank_top_k,
            rerank_model=s.rerank_model,
            enable_rerank=s.rerank_enabled,
        )
    return _hybrid


def reset_hybrid_retriever() -> None:
    """配置变更后重建（实验脚本用）。"""
    global _hybrid
    _hybrid = None
