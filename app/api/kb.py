"""知识库与检索相关路由。"""

from __future__ import annotations

import time
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.models.entities import Document, User
from app.rag.retrievers.bm25_retriever import get_bm25_retriever
from app.rag.retrievers.hybrid_retriever import get_hybrid_retriever
from app.rag.retrievers.vector_store import get_vector_store
from app.schemas import (
    DocumentOut,
    IndexRequest,
    IndexResponse,
    RetrieveHitOut,
    RetrieveRequest,
    RetrieveResponse,
)
from app.services.indexing_service import IndexingService
from app.utils.logger import get_logger
from app.utils.text import safe_filename

logger = get_logger(__name__)
router = APIRouter(prefix="/api/kb", tags=["知识库"])


@router.get("/documents", response_model=list[DocumentOut])
def list_documents(db: Session = Depends(get_db)) -> list[Document]:
    """列出全部已索引文档。"""
    return db.query(Document).order_by(Document.id.desc()).all()


@router.post("/index", response_model=IndexResponse)
def index_path(payload: IndexRequest, db: Session = Depends(get_db)) -> IndexResponse:
    """索引本地文件或目录。"""
    started = time.perf_counter()
    target = Path(payload.path)
    if not target.exists():
        raise HTTPException(status_code=404, detail=f"路径不存在：{payload.path}")

    svc = IndexingService(db)
    if target.is_dir():
        results = svc.index_directory(target, strategy=payload.strategy, rebuild=payload.rebuild)
    else:
        results = [svc.index_file(target, strategy=payload.strategy, rebuild=payload.rebuild)]

    get_bm25_retriever().load_from_vector_store()

    return IndexResponse(
        indexed=sum(1 for r in results if not r.reused),
        reused=sum(1 for r in results if r.reused),
        total_chunks=sum(r.chunk_count for r in results),
        details=[
            {"document_id": r.document_id, "title": r.title, "chunks": r.chunk_count, "reused": r.reused}
            for r in results
        ],
        elapsed_ms=int((time.perf_counter() - started) * 1000),
    )


@router.post("/upload", response_model=IndexResponse)
async def upload_and_index(
    file: UploadFile = File(...),
    strategy: str | None = None,
    db: Session = Depends(get_db),
) -> IndexResponse:
    """上传文件并索引。"""
    settings = get_settings()
    started = time.perf_counter()

    dest = settings.upload_abs_path / safe_filename(file.filename or "upload")
    dest.write_bytes(await file.read())

    svc = IndexingService(db)
    result = svc.index_file(dest, title=Path(dest).stem, strategy=strategy)
    get_bm25_retriever().load_from_vector_store()

    return IndexResponse(
        indexed=0 if result.reused else 1,
        reused=1 if result.reused else 0,
        total_chunks=result.chunk_count,
        details=[{"document_id": result.document_id, "title": result.title, "chunks": result.chunk_count}],
        elapsed_ms=int((time.perf_counter() - started) * 1000),
    )


@router.delete("/documents/{document_id}")
def delete_document(document_id: int, db: Session = Depends(get_db)) -> dict:
    """删除文档及其全部片段。"""
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="文档不存在")
    svc = IndexingService(db)
    svc._purge(document_id)  # noqa: SLF001
    get_bm25_retriever().load_from_vector_store()
    return {"code": 0, "message": "已删除", "document_id": document_id}


@router.post("/retrieve", response_model=RetrieveResponse)
def retrieve_only(payload: RetrieveRequest) -> RetrieveResponse:
    """仅执行检索（不调用 LLM），用于实验调试。"""
    retriever = get_hybrid_retriever()
    hits = retriever.retrieve(payload.query, mode=payload.mode, top_k=payload.top_k)
    return RetrieveResponse(
        query=payload.query,
        mode=payload.mode,
        hits=[
            RetrieveHitOut(
                rank=i,
                chunk_id=h.chunk_id,
                document_id=h.document_id,
                document_title=h.metadata.get("document_title", ""),
                section_path=h.section_path,
                content=h.content,
                score=round(h.score, 4),
                vec_score=round(h.vec_score, 4),
                bm25_score=round(h.bm25_score, 4),
                rerank_score=round(h.rerank_score, 4),
            )
            for i, h in enumerate(hits, start=1)
        ],
    )


@router.get("/stats")
def kb_stats(db: Session = Depends(get_db)) -> dict:
    """知识库统计。"""
    store = get_vector_store()
    bm25 = get_bm25_retriever()
    return {
        "documents": db.query(Document).count(),
        "vector_count": store.count(),
        "bm25_count": bm25.size,
    }
