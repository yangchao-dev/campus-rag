"""Pydantic 请求/响应模型。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


# ---------- 通用 ----------
class ApiResponse(BaseModel):
    """统一响应包装。"""

    code: int = 0
    message: str = "ok"
    data: Any = None


# ---------- 文档 ----------
class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    file_name: str
    file_type: str
    category: str | None = None
    status: str
    chunk_count: int
    created_at: datetime
    indexed_at: datetime | None = None


class IndexRequest(BaseModel):
    """手动触发索引。"""

    path: str = Field(description="文件或目录路径")
    strategy: str | None = Field(default=None, description="semantic / fixed")
    rebuild: bool = False


class IndexResponse(BaseModel):
    indexed: int
    reused: int
    total_chunks: int
    details: list[dict[str, Any]] = []
    elapsed_ms: int = 0


# ---------- 问答 ----------
class AskRequest(BaseModel):
    """提问。"""

    question: str = Field(min_length=1, max_length=500)
    conversation_id: int | None = None
    user_id: int | None = Field(default=None, description="提问用户（登录后由前端携带）")
    retrieve_mode: str | None = Field(
        default=None, description="vector_only / bm25_only / hybrid / hybrid_rerank"
    )
    top_k: int | None = Field(default=None, ge=1, le=10)


class SourceOut(BaseModel):
    index: int
    document_id: int
    document_title: str
    section_path: str
    content: str
    score: float
    rerank_score: float
    cited: bool


class AskResponse(BaseModel):
    answer: str
    refused: bool
    conversation_id: int
    message_id: int
    sources: list[SourceOut] = []
    latency_ms: int
    retrieve_mode: str


# ---------- 检索调试 ----------
class RetrieveRequest(BaseModel):
    """仅检索，不生成（实验调试用）。"""

    query: str = Field(min_length=1, max_length=500)
    mode: str = "hybrid_rerank"
    top_k: int = Field(default=3, ge=1, le=20)


class RetrieveHitOut(BaseModel):
    rank: int
    chunk_id: str
    document_id: int
    document_title: str
    section_path: str
    content: str
    score: float
    vec_score: float
    bm25_score: float
    rerank_score: float


class RetrieveResponse(BaseModel):
    query: str
    mode: str
    hits: list[RetrieveHitOut]


# ---------- 反馈 ----------
class FeedbackRequest(BaseModel):
    message_id: int
    rating: int = Field(description="1 有用 / -1 无用")
    comment: str | None = None
