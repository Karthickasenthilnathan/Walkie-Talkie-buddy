from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (Boolean, CheckConstraint, FetchedValue, ForeignKey, ForeignKeyConstraint, Index,
                        Integer, SmallInteger, String, Text, Uuid, text)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import TZ, Base, CreatedAt, UUIDPk, in_list

VERSION_STATUSES = ("pending", "indexing", "indexed", "failed", "excluded")
EXCLUSION_REASONS = ("sensitive_filename", "secret_detected", "binary", "unsupported_language", "rule_excluded", "too_large")


class File(Base):
    """A logical path in a scope. overlay_owner_id NULL = shared committed index; set = that developer's overlay."""

    __tablename__ = "files"
    __table_args__ = (
        CheckConstraint("NOT is_tombstone OR overlay_owner_id IS NOT NULL", name="tombstone_only_overlay"),
        Index("uq_files_shared", "repository_id", "path", unique=True, postgresql_where=text("overlay_owner_id IS NULL")), 
        Index("uq_files_overlay", "repository_id", "overlay_owner_id", "path", unique=True,
              postgresql_where=text("overlay_owner_id IS NOT NULL")),
        Index("ix_files_overlay_lookup", "overlay_owner_id", "repository_id", "path",
              postgresql_where=text("overlay_owner_id IS NOT NULL")),
        # circular FK (files <-> file_versions): created via ALTER, deferrable
        ForeignKeyConstraint(
            ["active_version_id"], ["rag.file_versions.id"],
            name="fk_files_active_version", ondelete="SET NULL",
            deferrable=True, initially="DEFERRED", use_alter=True,
        ),
    )

    id: Mapped[UUIDPk]
    repository_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rag.repositories.id", ondelete="CASCADE"), nullable=False)
    overlay_owner_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    path: Mapped[str] = mapped_column(String, nullable=False)
    language: Mapped[str | None] = mapped_column(String)
    is_tombstone: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false")) #local overlay hiding editions are tombstones
    active_version_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[datetime] = mapped_column(TZ, server_default=text("now()"), onupdate=text("now()"))

    versions: Mapped[list["FileVersion"]] = relationship(
        back_populates="file", foreign_keys="FileVersion.file_id",
        cascade="all, delete-orphan", passive_deletes=True,
    )
    active_version: Mapped["FileVersion | None"] = relationship(
        foreign_keys=[active_version_id], primaryjoin="File.active_version_id == FileVersion.id",
        post_update=True, viewonly=False,
    )


class FileVersion(Base):
    """One indexing attempt for specific content. files.active_version_id = version currently served."""

    __tablename__ = "file_versions"
    __table_args__ = (
        CheckConstraint(in_list("status", VERSION_STATUSES), name="status"),
        CheckConstraint(in_list("exclusion_reason", EXCLUSION_REASONS), name="exclusion_reason"),
        CheckConstraint("status <> 'excluded' OR exclusion_reason IS NOT NULL", name="excluded_has_reason"),
        Index("ix_file_versions_file", "file_id", text("created_at DESC")),
        Index("ix_file_versions_job", "job_id"),
        Index("ix_file_versions_failed", "repository_id", "status",
              postgresql_where=text("status IN ('failed','excluded')")),
    )

    id: Mapped[UUIDPk]
    file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rag.files.id", ondelete="CASCADE"), nullable=False)
    # Filled by DB trigger (rag.inherit_scope_from_file) -> ORM must not send them
    repository_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, server_default=FetchedValue())
    overlay_owner_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, server_default=FetchedValue())
    content_hash: Mapped[str] = mapped_column(String, nullable=False)  # sha256
    commit_sha: Mapped[str | None] = mapped_column(String)             # shared: indexed commit; overlay: base commit
    size_bytes: Mapped[int | None] = mapped_column(Integer)
    line_count: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String, nullable=False, server_default="pending")
    exclusion_reason: Mapped[str | None] = mapped_column(String)
    secret_finding_types: Mapped[list[str] | None] = mapped_column(ARRAY(String))  # types only, NEVER the secret
    error_message: Mapped[str | None] = mapped_column(Text)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("rag.indexing_jobs.id", ondelete="SET NULL"))
    embedding_model_id: Mapped[int | None] = mapped_column(SmallInteger, ForeignKey("rag.embedding_models.id"))
    parser_version: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[CreatedAt]
    indexed_at: Mapped[datetime | None] = mapped_column(TZ)

    file: Mapped[File] = relationship(back_populates="versions", foreign_keys=[file_id])
