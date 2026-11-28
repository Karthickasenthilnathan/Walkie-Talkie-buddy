from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (Boolean, CheckConstraint, Float, ForeignKey, Index, Integer, SmallInteger, String,
                        Text, UniqueConstraint, Uuid, text)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import TZ, Base, UUIDPk, in_list

QUERY_STATUSES = ("streaming", "completed", "insufficient_context", "failed")


class RagQuery(Base):
    """One question/answer. No FK to repositories on purpose: history survives repo deletion."""

    __tablename__ = "rag_queries"
    __table_args__ = (
        CheckConstraint(in_list("status", QUERY_STATUSES), name="status"),
        Index("ix_rag_queries_user", "user_id", text("created_at DESC")),
        Index("ix_rag_queries_repo", "repository_id", text("created_at DESC")),
        Index("ix_rag_queries_msg", "message_id"),
    )

    id: Mapped[UUIDPk]
    request_id: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    repository_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    chat_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)      # existing chat/session (assumed uuid)
    message_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)   # existing chat message with the answer
    question: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False, server_default="streaming")
    error_code: Mapped[str | None] = mapped_column(String)
    embedding_model_id: Mapped[int | None] = mapped_column(SmallInteger, ForeignKey("rag.embedding_models.id"))
    llm_model: Mapped[str | None] = mapped_column(String)
    retrieval_params: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    vector_hits: Mapped[int | None] = mapped_column(Integer)
    keyword_hits: Mapped[int | None] = mapped_column(Integer)
    context_chunk_count: Mapped[int | None] = mapped_column(Integer)
    context_tokens: Mapped[int | None] = mapped_column(Integer)
    prompt_tokens: Mapped[int | None] = mapped_column(Integer)
    completion_tokens: Mapped[int | None] = mapped_column(Integer)
    retrieval_ms: Mapped[int | None] = mapped_column(Integer) #latency timings in ms
    first_token_ms: Mapped[int | None] = mapped_column(Integer)
    total_ms: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(TZ, server_default=text("now()"))
    completed_at: Mapped[datetime | None] = mapped_column(TZ)

    citations: Mapped[list["RagQueryCitation"]] = relationship(
        back_populates="query", cascade="all, delete-orphan", passive_deletes=True,
        order_by="RagQueryCitation.rank",
    )


class RagQueryCitation(Base):
    """Snapshot of what was cited (chunks are replaced on re-index, so path/lines are copied)."""

    __tablename__ = "rag_query_citations"
    __table_args__ = (
        UniqueConstraint("query_id", "rank", name="uq_rag_query_citations_query_id_rank"),
        CheckConstraint(in_list("scope", ("shared", "overlay")), name="scope"),
        Index("ix_citations_chunk", "chunk_id"),
    )

    id: Mapped[UUIDPk]
    query_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rag.rag_queries.id", ondelete="CASCADE"), nullable=False)
    rank: Mapped[int] = mapped_column(Integer, nullable=False)
    chunk_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("rag.chunks.id", ondelete="SET NULL"))
    file_version_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("rag.file_versions.id", ondelete="SET NULL"))
    repository_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    scope: Mapped[str] = mapped_column(String, nullable=False)
    branch: Mapped[str | None] = mapped_column(String)
    commit_sha: Mapped[str | None] = mapped_column(String)
    file_path: Mapped[str] = mapped_column(String, nullable=False)
    start_line: Mapped[int] = mapped_column(Integer, nullable=False)
    end_line: Mapped[int] = mapped_column(Integer, nullable=False)
    content_hash: Mapped[str | None] = mapped_column(String)
    vector_rank: Mapped[int | None] = mapped_column(Integer)
    keyword_rank: Mapped[int | None] = mapped_column(Integer)
    rrf_score: Mapped[float | None] = mapped_column(Float)       # ranking score, NOT a confidence
    in_context: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    cited_in_answer: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))

    query: Mapped[RagQuery] = relationship(back_populates="citations")
