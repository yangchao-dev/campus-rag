"""Chroma 向量库封装。

单集合 `kb_chunks` 存储全部知识库片段，元数据携带 document_id、
chunk_id、section_path，用于结果回填与按文档删除。
"""

from __future__ import annotations

from typing import Any, Sequence

import numpy as np

from app.core.config import get_settings
from app.utils.logger import get_logger

logger = get_logger(__name__)

COLLECTION_NAME = "kb_chunks"


class VectorStore:
    """基于 Chroma PersistentClient 的向量检索。"""

    def __init__(self, persist_dir: str, collection_name: str = COLLECTION_NAME) -> None:
        import chromadb
        from chromadb.config import Settings as ChromaSettings

        self.persist_dir = persist_dir
        self.collection_name = collection_name
        self._client = chromadb.PersistentClient(
            path=persist_dir,
            settings=ChromaSettings(anonymized_telemetry=False, allow_reset=True),
        )
        self._collection = self._client.get_or_create_collection(
            name=collection_name,
            metadata={"hnsw:space": "cosine"},
        )
        logger.info("向量库就绪：{} ({} 条)", persist_dir, self.count())

    @property
    def collection(self):
        return self._collection

    def count(self) -> int:
        return int(self._collection.count())

    def add(
        self,
        ids: Sequence[str],
        embeddings: np.ndarray,
        documents: Sequence[str],
        metadatas: Sequence[dict[str, Any]],
    ) -> None:
        """批量写入（upsert 语义，重复 id 覆盖）。"""
        if not ids:
            return
        self._collection.upsert(
            ids=list(ids),
            embeddings=[v.tolist() for v in np.asarray(embeddings)],
            documents=list(documents),
            metadatas=list(metadatas),
        )

    def query(
        self,
        query_embedding: np.ndarray,
        top_n: int = 20,
        where: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """向量检索，返回 [{id, content, score, metadata}]，score 为余弦相似度。"""
        if self.count() == 0:
            return []

        result = self._collection.query(
            query_embeddings=[np.asarray(query_embedding).tolist()],
            n_results=min(top_n, self.count()),
            where=where or None,
            include=["documents", "metadatas", "distances"],
        )

        ids = result.get("ids", [[]])[0]
        docs = result.get("documents", [[]])[0]
        metas = result.get("metadatas", [[]])[0]
        dists = result.get("distances", [[]])[0]

        items: list[dict[str, Any]] = []
        for cid, content, meta, dist in zip(ids, docs, metas, dists):
            # cosine 空间下 distance = 1 - similarity
            items.append(
                {
                    "chunk_id": cid,
                    "content": content,
                    "score": float(1.0 - dist),
                    "metadata": dict(meta or {}),
                }
            )
        return items

    def list_documents(self) -> list[dict[str, Any]]:
        """列出集合内所有片段（用于离线构建 BM25 索引）。"""
        if self.count() == 0:
            return []
        result = self._collection.get(include=["documents", "metadatas"])
        ids = result.get("ids", [])
        docs = result.get("documents", [])
        metas = result.get("metadatas", [])
        return [
            {"chunk_id": cid, "content": doc, "metadata": dict(meta or {})}
            for cid, doc, meta in zip(ids, docs, metas)
        ]

    def delete_by_document(self, document_id: int) -> int:
        """按文档删除其全部片段，返回删除条数。"""
        result = self._collection.get(where={"document_id": int(document_id)}, include=[])
        ids = result.get("ids", [])
        if ids:
            self._collection.delete(ids=ids)
        logger.info("删除文档 {} 的 {} 个片段", document_id, len(ids))
        return len(ids)

    def reset(self) -> None:
        """清空集合（实验重跑用）。"""
        self._client.delete_collection(self.collection_name)
        self._collection = self._client.get_or_create_collection(
            name=self.collection_name,
            metadata={"hnsw:space": "cosine"},
        )


_vector_store = None


class VectorStoreProtocol:
    """向量库接口约定（Chroma 实现与 numpy 降级实现均满足）。

    方法：count / add / query / list_documents / delete_by_document / reset
    """


def get_vector_store():
    """获取向量库单例。

    优先使用 Chroma；若因缺少 C++ 编译环境导致导入失败，
    自动降级到 numpy 暴力检索实现（接口一致，实验规模下性能足够）。
    """
    global _vector_store
    if _vector_store is not None:
        return _vector_store

    settings = get_settings()
    persist_dir = str(settings.chroma_abs_path)

    if settings.vector_backend == "numpy":
        from app.rag.retrievers.numpy_vector_store import NumpyVectorStore

        _vector_store = NumpyVectorStore(persist_dir)
        return _vector_store

    if settings.vector_backend == "chroma":
        _vector_store = VectorStore(persist_dir)
        return _vector_store

    # auto：先试 Chroma，失败降级
    try:
        _vector_store = VectorStore(persist_dir)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Chroma 初始化失败（{}），降级为 numpy 向量库", exc)
        from app.rag.retrievers.numpy_vector_store import NumpyVectorStore

        _vector_store = NumpyVectorStore(persist_dir)
    return _vector_store


def get_vector_backend_name() -> str:
    """返回当前实际使用的向量库后端名（写入实验记录）。"""
    return type(get_vector_store()).__name__
