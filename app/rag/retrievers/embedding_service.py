"""嵌入服务：本地 CPU 加载 BGE-M3，提供批量编码。

设计要点：
- 模型惰性加载，避免导入即占用内存；
- 单例复用，进程内只加载一次；
- 归一化输出，余弦相似度可直接用点积计算；
- 批量编码分批进行，防止长文档一次性 OOM。
"""

from __future__ import annotations

import threading
from typing import Sequence

import numpy as np

from app.core.config import get_settings
from app.utils.logger import get_logger

logger = get_logger(__name__)

_model = None
_lock = threading.Lock()


class EmbeddingService:
    """BGE-M3 本地嵌入封装。"""

    def __init__(self, model_name: str, device: str = "cpu", batch_size: int = 16) -> None:
        self.model_name = model_name
        self.device = device
        self.batch_size = batch_size
        self._dim: int | None = None

    @property
    def model(self):
        """惰性加载模型（进程内单例，加锁保证线程安全）。"""
        global _model
        if _model is None:
            with _lock:
                if _model is None:
                    from sentence_transformers import SentenceTransformer

                    logger.info("加载嵌入模型 {} (device={})", self.model_name, self.device)
                    _model = SentenceTransformer(self.model_name, device=self.device)
                    logger.info("嵌入模型加载完成")
        return _model

    @property
    def dim(self) -> int:
        if self._dim is None:
            self._dim = int(self.model.get_sentence_embedding_dimension())
        return self._dim

    def encode(self, texts: Sequence[str], normalize: bool = True) -> np.ndarray:
        """批量编码为 (n, dim) 的 float32 矩阵。"""
        if not texts:
            return np.zeros((0, self.dim), dtype="float32")

        vectors = self.model.encode(
            list(texts),
            batch_size=self.batch_size,
            normalize_embeddings=normalize,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        return np.asarray(vectors, dtype="float32")

    def encode_query(self, query: str) -> np.ndarray:
        """单条查询编码，返回 (dim,) 向量。"""
        return self.encode([query])[0]


_embedding_service: EmbeddingService | None = None


def get_embedding_service() -> EmbeddingService:
    """获取全局嵌入服务单例。"""
    global _embedding_service
    if _embedding_service is None:
        settings = get_settings()
        _embedding_service = EmbeddingService(
            model_name=settings.embedding_model,
            device=settings.embedding_device,
            batch_size=settings.embedding_batch_size,
        )
    return _embedding_service
