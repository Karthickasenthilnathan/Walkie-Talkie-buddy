from __future__ import annotations

from sqlalchemy import Boolean, Index, Integer, SmallInteger, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, CreatedAt


class EmbeddingModel(Base):
    """Registry of embedding models. Vectors from different models/versions never mix."""

    __tablename__ = "embedding_models"
    __table_args__ = (
        UniqueConstraint("name", "revision", "embedding_version", name="uq_embedding_models_name_rev_ver"),
        # only one active model at a time
        Index("uq_embedding_models_one_active", "is_active", unique=True, postgresql_where=text("is_active")),
    )

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String, nullable=False)          # e.g. CodeRankEmbed
    revision: Mapped[str] = mapped_column(String, nullable=False)
    dimension: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("768"))
    embedding_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    preprocessing: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    created_at: Mapped[CreatedAt]
