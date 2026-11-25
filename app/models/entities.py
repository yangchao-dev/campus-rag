"""数据库模型定义。

从设计文档的 MySQL DDL 迁移到 SQLite（SQLAlchemy ORM 表达）。
迁移要点：
  1. 去掉 ENGINE=InnoDB / COMMENT 等 MySQL 专有语法
  2. 主键类型改用 BigIntPK —— SQLite 只把 INTEGER PRIMARY KEY 视作 rowid
     自增列，BIGINT 主键不会自增，故用 with_variant 在 SQLite 下降级为
     INTEGER，同时保留其他数据库（MySQL 等）的 BIGINT 语义
  3. ON UPDATE CURRENT_TIMESTAMP -> 由 ORM 的 onupdate 处理
  4. 保留字段语义与索引不变，便于后期切换回 MySQL
"""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# SQLite 兼容的自增主键 / 外键类型
BigIntPK = BigInteger().with_variant(Integer, "sqlite")
BigIntFK = BigInteger().with_variant(Integer, "sqlite")


class Base(DeclarativeBase):
    """ORM 基类。"""


class User(Base):
    """用户表。"""

    __tablename__ = "sys_user"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(50), nullable=False, unique=True, comment="登录名")
    password_hash: Mapped[str] = mapped_column(String(100), nullable=False, comment="密码哈希")
    real_name: Mapped[str | None] = mapped_column(String(50), nullable=True, comment="真实姓名")
    role: Mapped[str] = mapped_column(String(20), nullable=False, default="student", comment="角色")
    status: Mapped[int] = mapped_column(Integer, nullable=False, default=1, comment="1正常 0禁用")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    documents: Mapped[list["Document"]] = relationship(back_populates="uploader")
    conversations: Mapped[list["Conversation"]] = relationship(back_populates="user")


class Document(Base):
    """知识库文档表。"""

    __tablename__ = "kb_document"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False, comment="文档标题")
    file_name: Mapped[str] = mapped_column(String(255), nullable=False, comment="原始文件名")
    file_path: Mapped[str] = mapped_column(String(500), nullable=False, comment="存储路径")
    file_type: Mapped[str] = mapped_column(String(20), nullable=False, comment="pdf/docx/md/txt")
    category: Mapped[str | None] = mapped_column(String(50), nullable=True, comment="分类")
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, comment="SHA-256")
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending", comment="pending/parsing/indexed/failed"
    )
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="片段数")
    error_msg: Mapped[str | None] = mapped_column(String(500), nullable=True, comment="失败原因")
    uploader_id: Mapped[int] = mapped_column(BigIntFK, ForeignKey("sys_user.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="索引完成时间")

    uploader: Mapped["User"] = relationship(back_populates="documents")
    chunks: Mapped[list["Chunk"]] = relationship(
        back_populates="document", cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index("idx_doc_category", "category"),
        Index("idx_doc_status", "status"),
    )


class Chunk(Base):
    """文本片段表（检索链路枢纽）。"""

    __tablename__ = "kb_chunk"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    document_id: Mapped[int] = mapped_column(
        BigIntFK, ForeignKey("kb_document.id", ondelete="CASCADE"), nullable=False
    )
    seq_no: Mapped[int] = mapped_column(Integer, nullable=False, comment="文档内顺序号")
    content: Mapped[str] = mapped_column(Text, nullable=False, comment="片段原文")
    char_count: Mapped[int] = mapped_column(Integer, nullable=False, comment="字符数")
    section_path: Mapped[str | None] = mapped_column(String(300), nullable=True, comment="章节路径")
    vector_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, comment="向量库记录ID")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())

    document: Mapped["Document"] = relationship(back_populates="chunks")

    __table_args__ = (Index("idx_chunk_doc", "document_id", "seq_no"),)


class Conversation(Base):
    """会话表。"""

    __tablename__ = "chat_conversation"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    title: Mapped[str | None] = mapped_column(String(100), nullable=True, comment="会话标题")
    user_id: Mapped[int] = mapped_column(BigIntFK, ForeignKey("sys_user.id"), nullable=False)
    message_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="消息条数")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    user: Mapped["User"] = relationship(back_populates="conversations")
    messages: Mapped[list["Message"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan"
    )


class Message(Base):
    """消息表。"""

    __tablename__ = "chat_message"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    conversation_id: Mapped[int] = mapped_column(
        BigIntFK, ForeignKey("chat_conversation.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False, comment="user/assistant")
    content: Mapped[str] = mapped_column(Text, nullable=False, comment="消息正文")
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="success", comment="success/refused/failed"
    )
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True, comment="生成耗时ms")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())

    conversation: Mapped["Conversation"] = relationship(back_populates="messages")
    sources: Mapped[list["MessageSource"]] = relationship(
        back_populates="message", cascade="all, delete-orphan"
    )

    __table_args__ = (Index("idx_msg_conv", "conversation_id", "id"),)


class MessageSource(Base):
    """引用溯源表。"""

    __tablename__ = "chat_message_source"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    message_id: Mapped[int] = mapped_column(
        BigIntFK, ForeignKey("chat_message.id", ondelete="CASCADE"), nullable=False
    )
    chunk_id: Mapped[int] = mapped_column(BigIntFK, ForeignKey("kb_chunk.id"), nullable=False)
    score: Mapped[float] = mapped_column(Float, nullable=False, comment="重排得分")
    rank_no: Mapped[int] = mapped_column(Integer, nullable=False, comment="上下文序号，从1开始")
    cited: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="是否被显式引用")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())

    message: Mapped["Message"] = relationship(back_populates="sources")
    chunk: Mapped["Chunk"] = relationship()

    __table_args__ = (Index("idx_src_msg", "message_id", "rank_no"),)


class Feedback(Base):
    """回答反馈表。"""

    __tablename__ = "chat_feedback"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    message_id: Mapped[int] = mapped_column(
        BigIntFK, ForeignKey("chat_message.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[int] = mapped_column(BigIntFK, ForeignKey("sys_user.id"), nullable=False)
    rating: Mapped[int] = mapped_column(Integer, nullable=False, comment="1有用 -1无用")
    comment: Mapped[str | None] = mapped_column(String(500), nullable=True, comment="文字反馈")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())

    __table_args__ = (UniqueConstraint("message_id", "user_id", name="uk_feedback_msg_user"),)
