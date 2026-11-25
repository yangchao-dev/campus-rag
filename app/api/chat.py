"""问答相关路由。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.auth import get_optional_user
from app.core.database import get_db
from app.models.entities import Conversation, Feedback, Message, MessageSource, User
from app.schemas import AskRequest, AskResponse, FeedbackRequest, SourceOut
from app.services.qa_service import QaService
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter(prefix="/api/chat", tags=["问答"])


@router.post("/ask", response_model=AskResponse)
def ask(payload: AskRequest, db: Session = Depends(get_db)) -> AskResponse:
    """提问并获取带引用的回答。"""
    svc = QaService(db)
    try:
        res = svc.ask(
            question=payload.question,
            conversation_id=payload.conversation_id,
            retrieve_mode=payload.retrieve_mode,
            top_k=payload.top_k,
            user_id=payload.user_id or 1,
        )
    except RuntimeError as exc:
        # 未配置 API Key 等运行环境问题
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return AskResponse(
        answer=res.answer,
        refused=res.refused,
        conversation_id=res.conversation_id,
        message_id=res.message_id,
        sources=[SourceOut(**s) for s in res.sources],
        latency_ms=res.latency_ms,
        retrieve_mode=res.retrieve_mode,
    )


@router.get("/conversations")
def list_conversations(
    user: "User | None" = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    """列出会话；已登录则只看自己的，未登录返回全部。"""
    q = db.query(Conversation).order_by(Conversation.id.desc())
    if user is not None:
        q = q.filter(Conversation.user_id == user.id)
    rows = q.limit(50).all()
    return [
        {
            "id": c.id,
            "title": c.title,
            "message_count": c.message_count,
            "created_at": c.created_at.isoformat(),
        }
        for c in rows
    ]


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: int, db: Session = Depends(get_db)) -> dict:
    """获取会话全部消息及引用来源。"""
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="会话不存在")

    messages = (
        db.query(Message)
        .filter(Message.conversation_id == conversation_id)
        .order_by(Message.id)
        .all()
    )

    result: list[dict] = []
    for m in messages:
        item = {
            "id": m.id,
            "role": m.role,
            "content": m.content,
            "status": m.status,
            "latency_ms": m.latency_ms,
            "created_at": m.created_at.isoformat(),
        }
        if m.role == "assistant":
            sources = (
                db.query(MessageSource)
                .filter(MessageSource.message_id == m.id)
                .order_by(MessageSource.rank_no)
                .all()
            )
            item["sources"] = [
                {
                    "rank_no": s.rank_no,
                    "chunk_id": s.chunk_id,
                    "score": s.score,
                    "cited": bool(s.cited),
                }
                for s in sources
            ]
        result.append(item)

    return {"conversation_id": conv.id, "title": conv.title, "messages": result}


@router.post("/feedback")
def submit_feedback(payload: FeedbackRequest, db: Session = Depends(get_db)) -> dict:
    """提交回答反馈。"""
    msg = db.get(Message, payload.message_id)
    if msg is None:
        raise HTTPException(status_code=404, detail="消息不存在")

    existing = (
        db.query(Feedback)
        .filter(Feedback.message_id == payload.message_id, Feedback.user_id == 1)
        .first()
    )
    if existing:
        existing.rating = payload.rating
        existing.comment = payload.comment
    else:
        db.add(
            Feedback(
                message_id=payload.message_id,
                user_id=1,
                rating=payload.rating,
                comment=payload.comment,
            )
        )
    db.commit()
    return {"code": 0, "message": "感谢反馈"}
