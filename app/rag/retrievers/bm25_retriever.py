"""BM25 关键词检索器（混合检索的第二路）。

使用 jieba 中文分词 + rank-bm25 BM25Okapi。索引在内存构建，
知识库变更后调用 rebuild() 刷新；为控制启动耗时，支持从
向量库批量读取片段作为语料。
"""

from __future__ import annotations

import threading
from typing import Any

import jieba

from app.utils.logger import get_logger

logger = get_logger(__name__)

# 校园规章领域补充词典，提升分词准确率
DOMAIN_WORDS = [
    "学分", "绩点", "保研", "推免", "选课", "补考", "重修", "缓考",
    "奖学金", "助学贷款", "勤工助学", "评优", "处分", "请假", "销假",
    "毕业论文", "开题", "答辩", "实习", "社会实践", "第二课堂",
    "宿舍", "图书馆", "校园卡", "实验室", "教学计划", "培养方案",
]
for _w in DOMAIN_WORDS:
    jieba.add_word(_w, freq=1000)


def tokenize(text: str) -> list[str]:
    """中文分词，过滤空白与单字符标点。"""
    return [t for t in jieba.lcut(text) if t.strip() and not t.isspace()]


class BM25Retriever:
    """内存 BM25 索引，支持全量与增量重建。"""

    def __init__(self, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self._bm25 = None
        self._corpus: list[dict[str, Any]] = []
        self._lock = threading.Lock()

    @property
    def size(self) -> int:
        return len(self._corpus)

    def rebuild(self, corpus: list[dict[str, Any]]) -> None:
        """用 [{chunk_id, content, metadata}] 重建索引。"""
        from rank_bm25 import BM25Okapi

        with self._lock:
            self._corpus = list(corpus)
            if not self._corpus:
                self._bm25 = None
                logger.info("BM25 索引已清空")
                return
            tokenized = [tokenize(item["content"]) for item in self._corpus]
            self._bm25 = BM25Okapi(tokenized, k1=self.k1, b=self.b)
            logger.info("BM25 索引构建完成：{} 个片段", len(self._corpus))

    def load_from_vector_store(self) -> None:
        """从 Chroma 拉取全部片段并重建索引。"""
        from app.rag.retrievers.vector_store import get_vector_store

        store = get_vector_store()
        self.rebuild(store.list_documents())

    def search(self, query: str, top_n: int = 20) -> list[dict[str, Any]]:
        """返回 [{chunk_id, content, score, metadata}]，score 为 BM25 原始分。"""
        if self._bm25 is None or not self._corpus:
            return []

        tokens = tokenize(query)
        if not tokens:
            return []

        scores = self._bm25.get_scores(tokens)
        ranked = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)[:top_n]

        results: list[dict[str, Any]] = []
        for idx in ranked:
            if scores[idx] <= 0:
                continue
            item = self._corpus[idx]
            results.append(
                {
                    "chunk_id": item["chunk_id"],
                    "content": item["content"],
                    "score": float(scores[idx]),
                    "metadata": dict(item.get("metadata") or {}),
                }
            )
        return results


_bm25: BM25Retriever | None = None


def get_bm25_retriever() -> BM25Retriever:
    global _bm25
    if _bm25 is None:
        _bm25 = BM25Retriever()
    return _bm25
