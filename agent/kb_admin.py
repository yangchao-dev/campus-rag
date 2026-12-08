"""知识库维护：列表 / 上传 / 删除 / 统计 / 重建索引。

不做第二套索引逻辑——直接调 CampusRAG 的 IndexingService。
本模块只负责三件事：
  1. 收文件（尺寸与类型白名单、文件名消毒、重名加时间戳）
  2. 调索引流水线（切分 → 向量化 → 入库）
  3. 索引变更后把内存里的检索器换掉，否则新文档要等重启才生效

第 3 点是最容易漏的：BM25 语料和向量库都是启动时读进内存的，
新增了文档如果不 `load_from_vector_store()` + 重置 hybrid 单例，
网页上照样答“资料不足”。
"""

from __future__ import annotations

import sys
import time
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent
RAG_ROOT = BASE.parent          # 仓库根即 RAG 引擎目录（agent/ 的上一级）
if str(RAG_ROOT) not in sys.path:
    sys.path.insert(0, str(RAG_ROOT))

from app.core.config import get_settings  # noqa: E402
from app.core.database import SessionLocal, init_db  # noqa: E402
from app.models.entities import Document  # noqa: E402
from app.rag.retrievers.bm25_retriever import get_bm25_retriever  # noqa: E402
from app.rag.retrievers.hybrid_retriever import (  # noqa: E402
    get_hybrid_retriever,
    reset_hybrid_retriever,
)
from app.rag.retrievers.vector_store import get_vector_store  # noqa: E402
from app.services.indexing_service import IndexingService  # noqa: E402
from app.utils.text import safe_filename  # noqa: E402

ALLOWED_EXT = {".pdf", ".docx", ".txt", ".md", ".markdown"}
MAX_MB = 20


class KbError(Exception):
    """可预期的知识库操作错误。"""


def _ensure() -> None:
    init_db()          # 幂等：建表 + 目录


def list_docs() -> list[dict]:
    _ensure()
    db = SessionLocal()
    try:
        rows = db.query(Document).order_by(Document.id.desc()).all()
        return [
            {
                "id": d.id,
                "title": d.title,
                "chunks": d.chunk_count,
                "file_type": d.file_type,
                "category": d.category,
                "indexed_at": d.indexed_at.strftime("%Y-%m-%d %H:%M") if d.indexed_at else "",
            }
            for d in rows
        ]
    finally:
        db.close()


def _bm25():
    """BM25 是懒加载的：没跑过检索时 size 是 0，这里补一次装载再报数。"""
    bm25 = get_bm25_retriever()
    if bm25.size == 0:
        bm25.load_from_vector_store()
    return bm25


def stats() -> dict:
    _ensure()
    db = SessionLocal()
    try:
        docs = db.query(Document).count()
    finally:
        db.close()
    return {
        "documents": docs,
        "vectors": get_vector_store().count(),
        "bm25": _bm25().size,
    }


def upload(filename: str, data: bytes, title: str | None = None) -> dict:
    """落盘 → 索引 → 热重载。耗时在向量化上，调用方请放线程里跑。"""
    _ensure()
    if not data:
        raise KbError("文件是空的")
    if len(data) > MAX_MB * 1024 * 1024:
        raise KbError(f"文件超过 {MAX_MB}MB 上限")

    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_EXT:
        raise KbError("只支持 PDF / Word(.docx) / TXT / Markdown")

    settings = get_settings()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_name = f"{stamp}_{safe_filename(Path(filename).stem)}{suffix}"
    dest = Path(settings.upload_abs_path) / safe_name
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)

    t0 = time.perf_counter()
    db = SessionLocal()
    try:
        svc = IndexingService(db)
        result = svc.index_file(dest, title=(title or Path(filename).stem))
    except Exception as exc:                       # noqa: BLE001
        raise KbError(f"索引失败：{type(exc).__name__}: {exc}") from exc
    finally:
        db.close()

    reloaded = reload_index()
    return {
        "document_id": result.document_id,
        "title": result.title,
        "chunks": result.chunk_count,
        "reused": result.reused,
        "elapsed_ms": int((time.perf_counter() - t0) * 1000),
        "reload_ms": reloaded,
    }


def delete(document_id: int) -> dict:
    _ensure()
    db = SessionLocal()
    try:
        doc = db.get(Document, document_id)
        if doc is None:
            raise KbError("文档不存在")
        title = doc.title
        IndexingService(db)._purge(document_id)     # noqa: SLF001 复用其级联清理
    finally:
        db.close()
    return {"document_id": document_id, "title": title, "reload_ms": reload_index()}


def reload_index() -> int:
    """重建 BM25 语料 + 丢掉 hybrid 单例，并做一次自检把新索引读进内存。

    返回自检耗时（毫秒）。自检不是可有可无的：不跑一次，第一个提问的用户
    就要替我们等 reranker 重新加载。
    """
    t0 = time.perf_counter()
    get_bm25_retriever().load_from_vector_store()
    reset_hybrid_retriever()
    try:
        get_hybrid_retriever().retrieve("索引重建自检", mode="hybrid", top_k=1)
    except Exception:                              # noqa: BLE001
        pass
    return int((time.perf_counter() - t0) * 1000)


if __name__ == "__main__":
    print("文档数：", len(list_docs()))
    print("统计：", stats())
