from __future__ import annotations

import uuid
from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (Boolean, CheckConstraint, Computed, FetchedValue, ForeignKey, Index, Integer,
                        SmallInteger, String, Text, Uuid, text)
from sqlalchemy.dialects.postgresql import ARRAY, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, CreatedAt, UUIDPk, in_list

CHUNK_TYPES = ("module", "class", "function", "method", "subchunk")
EMBEDDING_DIM = 768


class Chunk(Base):
    """Hierarchical chunk (module/class -> function/method -> subchunk)."""

    __tablename__ = "chunks"
    __table_args__ = (
        CheckConstraint(in_list("chunk_type", CHUNK_TYPES), name="chunk_type"),
        CheckConstraint("end_line >= start_line", name="chunk_lines"),
        Index("ix_chunks_version", "file_version_id"),
        Index("ix_chunks_parent", "parent_chunk_id"),
        Index("ix_chunks_scope", "repository_id", "overlay_owner_id"),
        Index("ix_chunks_tsv", "tsv", postgresql_using="gin"),
        Index("ix_chunks_name_trgm", "name", postgresql_using="gin", postgresql_ops={"name": "gin_trgm_ops"}),
        Index("ix_chunks_qname_trgm", "qualified_name", postgresql_using="gin",
              postgresql_ops={"qualified_name": "gin_trgm_ops"}),
    )

    id: Mapped[UUIDPk]
    file_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rag.file_versions.id", ondelete="CASCADE"), nullable=False)
    # Trigger-filled (rag.inherit_scope_from_version)
    repository_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, server_default=FetchedValue())
    overlay_owner_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, server_default=FetchedValue())
    parent_chunk_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("rag.chunks.id", ondelete="CASCADE"))
    chunk_type: Mapped[str] = mapped_column(String, nullable=False)
    name: Mapped[str | None] = mapped_column(String)
    qualified_name: Mapped[str | None] = mapped_column(String)
    signature: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(String)
    start_line: Mapped[int] = mapped_column(Integer, nullable=False)
    end_line: Mapped[int] = mapped_column(Integer, nullable=False)
    subchunk_index: Mapped[int | None] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text, nullable=False)          # exact source (cited / sent to LLM)
    content_hash: Mapped[str] = mapped_column(String, nullable=False)
    token_count: Mapped[int] = mapped_column(Integer, nullable=False)
    search_text: Mapped[str] = mapped_column(Text, nullable=False)      # content + split identifiers
    tsv: Mapped[str] = mapped_column(
        TSVECTOR, Computed("to_tsvector('simple', search_text)", persisted=True), nullable=False
    )   #text search vector column
    created_at: Mapped[CreatedAt]

    parent: Mapped["Chunk | None"] = relationship(remote_side="Chunk.id", back_populates="children")
    children: Mapped[list["Chunk"]] = relationship(back_populates="parent", passive_deletes=True)
    embeddings: Mapped[list["ChunkEmbedding"]] = relationship(cascade="all, delete-orphan", passive_deletes=True)


class ChunkEmbedding(Base):
    __tablename__ = "chunk_embeddings"
    __table_args__ = (
        Index("ix_chunk_embeddings_scope", "repository_id", "overlay_owner_id"),
        # Partial HNSW index PER model goes in the migration that registers the model, e.g.:
        #   Index("hnsw_chunk_emb_m1", "embedding", postgresql_using="hnsw",
        #         postgresql_with={"m": 16, "ef_construction": 64},
        #         postgresql_ops={"embedding": "vector_cosine_ops"},
        #         postgresql_where=text("embedding_model_id = 1"))
    )

    chunk_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rag.chunks.id", ondelete="CASCADE"), primary_key=True)
    embedding_model_id: Mapped[int] = mapped_column(
        SmallInteger, ForeignKey("rag.embedding_models.id"), primary_key=True
    )
    repository_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, server_default=FetchedValue())
    overlay_owner_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, server_default=FetchedValue())
    embedding = mapped_column(Vector(EMBEDDING_DIM), nullable=False)    # L2-normalised, cosine distance
    created_at: Mapped[CreatedAt]


class FileImport(Base):
    __tablename__ = "file_imports"
    __table_args__ = (
        Index("ix_file_imports_version", "file_version_id"),
        Index("ix_file_imports_module", "repository_id", "module_path"),
    )

    id: Mapped[UUIDPk]
    file_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rag.file_versions.id", ondelete="CASCADE"), nullable=False)
    repository_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, server_default=FetchedValue())
    overlay_owner_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, server_default=FetchedValue())
    module_path: Mapped[str] = mapped_column(String, nullable=False)
    imported_names: Mapped[list[str]] = mapped_column(ARRAY(String), nullable=False, server_default=text("'{}'"))
    alias: Mapped[str | None] = mapped_column(String)
    is_relative: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    resolved_file_path: Mapped[str | None] = mapped_column(String)
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)  #line numbers in code chunks for the purpose of citations
 