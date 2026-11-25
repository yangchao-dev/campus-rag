"""问答服务：检索 → 生成 → 落库（含引用溯源记录）。

完整回答一次提问并持久化会话、消息与引用来源，
chat_message_source.cited 精确区分"召回了但没用"与"真正引用"。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.entities import (
    Conversation,
    Message,
    MessageSource,
)
from app.rag.generators.answer_generator import get_answer_generator
from app.rag.retrievers.hybrid_retriever import get_hybrid_retriever
from app.utils.logger import get_logger

logger = get_logger(__name__)


@dataclass
class QaResult:
    """问答接口返回结构。"""

    answer: str
    refused: bool
    conversation_id: int
    message_id: int
    sources: list[dict] = field(default_factory=list)
    latency_ms: int = 0
    retrieve_mode: str = ""


class QaService:
    """端到端问答编排。"""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.retriever = get_hybrid_retriever()
        self.generator = get_answer_generator()

    def ask(
        self,
        question: str,
        user_id: int = 1,
        conversation_id: int | None = None,
        retrieve_mode: str | None = None,
        top_k: int | None = None,
    ) -> QaResult:
        settings = get_settings()
        retrieve_mode = retrieve_mode or settings.retrieve_mode
        started = time.perf_counter()

        # 1) 会话准备
        conv = self._get_or_create_conversation(conversation_id, user_id, question)

        # 2) 检索
        chunks = self.retriever.retrieve(question, mode=retrieve_mode, top_k=top_k)
        logger.info("检索完成：mode={} 命中 {} 条", retrieve_mode, len(chunks))

        # 3) 生成
        gen = self.generator.generate(question, chunks)

        # 4) 用户消息落库
        user_msg = Message(
            conversation_id=conv.id,
            role="user",
            content=question,
        )
        self.db.add(user_msg)
        self.db.flush()

        # 5) 助手消息 + 引用来源落库
        assistant_msg = Message(
            conversation_id=conv.id,
            role="assistant",
            content=gen.answer,
            status="refused" if gen.refused else "success",
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
        self.db.add(assistant_msg)
        self.db.flush()

        cited_set = set(gen.cited_indices)
        sources: list[dict] = []
        for i, c in enumerate(chunks, start=1):
            cited = i in cited_set
            chunk_pk = int(c.metadata.get("chunk_id", 0))
            if chunk_pk:
                self.db.add(
                    MessageSource(
                        message_id=assistant_msg.id,
                        chunk_id=chunk_pk,
                        score=float(c.rerank_score or c.score),
                        rank_no=i,
                        cited=1 if cited else 0,
                    )
                )
            sources.append(
                {
                    "index": i,
                    "document_id": c.document_id,
                    "document_title": c.metadata.get("document_title", ""),
                    "section_path": c.section_path,
                    "content": c.content,
                    "score": round(c.score, 4),
                    "rerank_score": round(c.rerank_score, 4),
                    "cited": cited,
                }
            )

        self.db.commit()

        return QaResult(
            answer=gen.answer,
            refused=gen.refused,
            conversation_id=conv.id,
            message_id=assistant_msg.id,
            sources=sources,
            latency_ms=assistant_msg.latency_ms,
            retrieve_mode=retrieve_mode,
        )

    def _get_or_create_conversation(
        self,
        conversation_id: int | None,
        user_id: int,
        question: str,
    ) -> Conversation:
        if conversation_id:
            conv = self.db.get(Conversation, conversation_id)
            if conv is not None:
                conv.message_count = (conv.message_count or 0) + 2
                return conv

        title = question[:30] + ("..." if len(question) > 30 else "")
        conv = Conversation(
            user_id=user_id,
            title=title,
            message_count=2,
        )
        self.db.add(conv)
        self.db.flush()
        return conv
