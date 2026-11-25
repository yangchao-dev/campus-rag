"""知识库索引服务：加载 → 切分 → 向量化 → 入库。

M2 最小闭环的核心编排逻辑，同时是后续对比实验（切分策略 × 检索模式）
的统一入口——通过参数覆盖切分策略与检索参数。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.entities import Chunk, Document, MessageSource
from app.rag.loaders.document_loader import load_document
from app.rag.retrievers.embedding_service import get_embedding_service
from app.rag.retrievers.vector_store import get_vector_store
from app.rag.splitters.text_splitter import create_splitter
from app.utils.logger import get_logger
from app.utils.text import file_sha256

logger = get_logger(__name__)


@dataclass
class IndexResult:
    """索引结果统计。"""

    document_id: int
    title: str
    chunk_count: int
    strategy: str
    reused: bool = False


class IndexingService:
    """文档索引流水线。"""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.emb = get_embedding_service()
        self.store = get_vector_store()

    def index_file(
        self,
        file_path: str | Path,
        title: str | None = None,
        category: str = "general",
        strategy: str | None = None,
        rebuild: bool = False,
        uploader_id: int = 1,
    ) -> IndexResult:
        """索引单个文件。同哈希文件默认复用已有索引。"""
        settings = get_settings()
        file_path = Path(file_path)
        strategy = strategy or settings.chunk_strategy

        sha = file_sha256(file_path)
        title = title or file_path.stem

        existing = (
            self.db.query(Document)
            .filter(Document.content_hash == sha)
            .filter(Document.status == "indexed")
            .first()
        )
        if existing and not rebuild:
            cnt = self.db.query(Chunk).filter(Chunk.document_id == existing.id).count()
            logger.info("文件已存在，复用索引：{} ({} 片段)", title, cnt)
            return IndexResult(existing.id, title, cnt, strategy, reused=True)

        if existing and rebuild:
            self._purge(existing.id)

        parsed = load_document(file_path, title=title)
        logger.info("解析完成：{}，段落 {} 个", title, len(parsed.paragraphs))

        embedding_fn = None
        if strategy == "semantic" and settings.chunk_enable_semantic_fallback:
            # 语义兜底需要向量支持，此处复用嵌入服务（懒加载，仅在遇到超长无结构段落时调用）
            embedding_fn = lambda texts: self.emb.encode(texts)  # noqa: E731

        splitter = create_splitter(
            strategy=strategy,
            max_size=settings.chunk_max_size,
            min_size=settings.chunk_min_size,
            overlap=settings.chunk_overlap,
            sim_threshold=settings.chunk_sim_threshold,
            embedding_fn=embedding_fn,
        )
        chunks = splitter.split(parsed)
        if not chunks:
            raise ValueError(f"文档切分结果为空：{file_path}")

        doc = Document(
            title=title,
            category=category,
            file_name=file_path.name,
            file_path=str(file_path.resolve()),
            content_hash=sha,
            file_type=file_path.suffix.lstrip(".").lower(),
            chunk_count=len(chunks),
            status="indexed",
            uploader_id=uploader_id,
            indexed_at=datetime.now(),
        )
        self.db.add(doc)
        self.db.flush()  # 拿到 doc.id

        contents = [c.content for c in chunks]
        vectors = self.emb.encode(contents)

        orm_chunks: list[Chunk] = []
        for c in chunks:
            orm_chunks.append(
                Chunk(
                    document_id=doc.id,
                    seq_no=c.seq_no,
                    content=c.content,
                    char_count=c.char_count,
                    section_path=c.section_path,
                    vector_id=f"tmp_doc{doc.id}_seq{c.seq_no}",
                )
            )
        self.db.add_all(orm_chunks)
        self.db.flush()

        ids: list[str] = []
        metadatas: list[dict[str, Any]] = []
        for orm_c, c, vec in zip(orm_chunks, chunks, vectors):
            cid = f"doc{doc.id}_chunk{orm_c.id}"
            orm_c.vector_id = cid
            ids.append(cid)
            metadatas.append(
                {
                    "document_id": int(doc.id),
                    "chunk_id": int(orm_c.id),
                    "seq_no": int(c.seq_no),
                    "section_path": c.section_path,
                    "document_title": title,
                    "category": category,
                }
            )

        self.store.add(ids=ids, embeddings=vectors, documents=contents, metadatas=metadatas)
        self.db.commit()

        logger.info(
            "索引完成：{} → {} 片段（策略 {}，向量维度 {}）",
            title, len(chunks), strategy, vectors.shape[1],
        )
        return IndexResult(doc.id, title, len(chunks), strategy, reused=False)

    def index_directory(
        self,
        directory: str | Path,
        strategy: str | None = None,
        rebuild: bool = False,
        uploader_id: int = 1,
    ) -> list[IndexResult]:
        """批量索引目录下的 pdf/docx/txt/md。"""
        directory = Path(directory)
        exts = {".pdf", ".docx", ".txt", ".md"}
        files = sorted(p for p in directory.rglob("*") if p.suffix.lower() in exts)
        results: list[IndexResult] = []
        for fp in files:
            try:
                results.append(
                    self.index_file(
                        fp, strategy=strategy, rebuild=rebuild, uploader_id=uploader_id
                    )
                )
            except Exception as exc:  # noqa: BLE001
                logger.error("索引失败 {}：{}", fp.name, exc)
        return results

    def _purge(self, document_id: int) -> None:
        """删除文档及其片段、向量与关联的引用溯源记录。"""
        self.store.delete_by_document(document_id)
        # 先删除引用溯源（chat_message_source.chunk_id 外键指向 kb_chunk）
        chunk_ids = self.db.query(Chunk.id).filter(Chunk.document_id == document_id)
        self.db.query(MessageSource).filter(
            MessageSource.chunk_id.in_(chunk_ids)
        ).delete(synchronize_session=False)
        self.db.query(Chunk).filter(Chunk.document_id == document_id).delete()
        self.db.query(Document).filter(Document.id == document_id).delete()
        self.db.commit()
        logger.info("已清除文档 {} 的旧索引", document_id)
