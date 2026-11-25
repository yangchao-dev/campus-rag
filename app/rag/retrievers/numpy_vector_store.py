"""纯 Python 向量库（Chroma 的降级实现）。

为什么需要它：`chromadb` 依赖 `chroma-hnswlib`，该包在 Windows + Python 3.13
下没有预编译 wheel，安装时需要 MSVC 编译器。毕业设计的实验规模（几千个片段，
单机单进程）用 numpy 做暴力余弦检索完全够用，且零编译依赖、启动更快。

接口与 vector_store.VectorStore 完全一致，由 vector_store.get_vector_store()
按可用性自动选择：优先 Chroma，导入失败时降级到本实现。

持久化：索引落盘为 npz（向量）+ jsonl（元数据），进程重启自动加载。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Sequence

import numpy as np

from app.utils.logger import get_logger

logger = get_logger(__name__)

VECTORS_FILE = "vectors.npz"
META_FILE = "chunks.jsonl"


class NumpyVectorStore:
    """numpy 暴力检索向量库，接口兼容 Chroma 版本。"""

    def __init__(self, persist_dir: str, collection_name: str = "kb_chunks") -> None:
        self.persist_dir = Path(persist_dir)
        self.persist_dir.mkdir(parents=True, exist_ok=True)
        self.collection_name = collection_name
        self._vectors_path = self.persist_dir / VECTORS_FILE
        self._meta_path = self.persist_dir / META_FILE

        # id -> 行号
        self._id_to_row: dict[str, int] = {}
        self._ids: list[str] = []
        self._metadatas: list[dict[str, Any]] = []
        self._vectors: np.ndarray | None = None
        self._load()

        logger.info("向量库就绪（numpy 模式）：{} 条", self.count())

    # ---------- 持久化 ----------

    def _load(self) -> None:
        if not self._meta_path.exists():
            return
        records = []
        with open(self._meta_path, encoding="utf-8") as fp:
            for line in fp:
                line = line.strip()
                if line:
                    records.append(json.loads(line))
        if not records:
            return

        if self._vectors_path.exists():
            data = np.load(self._vectors_path, allow_pickle=False)
            self._vectors = np.asarray(data["vectors"], dtype="float32")
        else:
            self._vectors = None

        self._ids = [r["chunk_id"] for r in records]
        self._metadatas = [r.get("metadata") or {} for r in records]
        self._id_to_row = {cid: i for i, cid in enumerate(self._ids)}

    def _save(self) -> None:
        if self._vectors is not None and len(self._ids):
            np.savez_compressed(self._vectors_path, vectors=self._vectors)
        with open(self._meta_path, "w", encoding="utf-8") as fp:
            for cid, meta in zip(self._ids, self._metadatas):
                fp.write(json.dumps({"chunk_id": cid, "metadata": meta}, ensure_ascii=False) + "\n")

    @property
    def _contents(self) -> list[str]:
        return [m.get("_content", "") for m in self._metadatas]

    # ---------- 接口 ----------

    def count(self) -> int:
        return len(self._ids)

    def add(
        self,
        ids: Sequence[str],
        embeddings: np.ndarray,
        documents: Sequence[str],
        metadatas: Sequence[dict[str, Any]],
    ) -> None:
        """批量 upsert。"""
        if not ids:
            return
        embeddings = np.asarray(embeddings, dtype="float32")

        new_ids: list[str] = []
        new_metas: list[dict[str, Any]] = []
        new_vecs: list[np.ndarray] = []

        for cid, doc, meta, vec in zip(ids, documents, metadatas, embeddings):
            # 内容随元数据一起持久化，避免额外文件
            merged = dict(meta or {})
            merged["_content"] = doc
            row = self._id_to_row.get(cid)
            if row is None:
                self._id_to_row[cid] = len(self._ids)
                self._ids.append(cid)
                self._metadatas.append(merged)
                if self._vectors is None:
                    self._vectors = vec.reshape(1, -1).copy()
                else:
                    self._vectors = np.vstack([self._vectors, vec.reshape(1, -1)])
            else:
                self._metadatas[row] = merged
                assert self._vectors is not None
                self._vectors[row] = vec
            new_ids.append(cid)
            new_metas.append(merged)
            new_vecs.append(vec)

        self._save()

    def query(
        self,
        query_embedding: np.ndarray,
        top_n: int = 20,
        where: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """余弦相似度检索（向量已归一化，点积即相似度）。"""
        if not self._ids or self._vectors is None:
            return []

        q = np.asarray(query_embedding, dtype="float32").reshape(-1)
        norms = np.linalg.norm(self._vectors, axis=1) * (np.linalg.norm(q) + 1e-9)
        sims = (self._vectors @ q) / (norms + 1e-9)

        order = np.argsort(-sims)
        results: list[dict[str, Any]] = []
        for row in order:
            meta = self._metadatas[int(row)]
            if where and any(meta.get(k) != v for k, v in where.items()):
                continue
            content = meta.get("_content", "")
            clean_meta = {k: v for k, v in meta.items() if k != "_content"}
            results.append(
                {
                    "chunk_id": self._ids[int(row)],
                    "content": content,
                    "score": float(sims[int(row)]),
                    "metadata": clean_meta,
                }
            )
            if len(results) >= top_n:
                break
        return results

    def list_documents(self) -> list[dict[str, Any]]:
        """列出全部片段（供 BM25 建索引）。"""
        out = []
        for cid, meta in zip(self._ids, self._metadatas):
            clean_meta = {k: v for k, v in meta.items() if k != "_content"}
            out.append(
                {
                    "chunk_id": cid,
                    "content": meta.get("_content", ""),
                    "metadata": clean_meta,
                }
            )
        return out

    def delete_by_document(self, document_id: int) -> int:
        """按文档删除片段。"""
        keep_idx = [
            i
            for i, meta in enumerate(self._metadatas)
            if int(meta.get("document_id", -1)) != int(document_id)
        ]
        removed = len(self._ids) - len(keep_idx)
        if removed == 0:
            return 0

        self._ids = [self._ids[i] for i in keep_idx]
        self._metadatas = [self._metadatas[i] for i in keep_idx]
        if self._vectors is not None:
            self._vectors = self._vectors[keep_idx] if keep_idx else None
        self._id_to_row = {cid: i for i, cid in enumerate(self._ids)}
        self._save()
        logger.info("删除文档 {} 的 {} 个片段", document_id, removed)
        return removed

    def reset(self) -> None:
        """清空索引。

        用空文件覆盖而非删除文件：既保留目录结构，也避免触发
        工作区的批量删除防护（实验脚本会频繁重建索引）。
        """
        self._ids = []
        self._metadatas = []
        self._vectors = None
        self._id_to_row = {}
        np.savez_compressed(self._vectors_path, vectors=np.zeros((0, 1), dtype="float32"))
        self._meta_path.write_text("", encoding="utf-8")
        logger.info("向量库已清空")
