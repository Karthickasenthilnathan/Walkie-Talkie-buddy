from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (BigInteger, CheckConstraint, ForeignKey, Index, String, Text, UniqueConstraint,
                        Uuid, text)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import TZ, Base, CreatedAt, UUIDPk, in_list

REPO_STATUSES = ("registered", "indexing", "active", "failed", "archived", "deletion_pending")


class Repository(Base):
    __tablename__ = "repositories"
    __table_args__ = (
        UniqueConstraint("provider", "full_name", name="uq_repositories_provider_full_name"),
        CheckConstraint(in_list("provider", ("github",)), name="provider"),
        CheckConstraint(in_list("status", REPO_STATUSES), name="status"),
        Index("ix_repositories_owner", "owner_user_id"),
        Index("ix_repositories_status", "status"),
    )

    id: Mapped[UUIDPk]
    owner_user_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)  # Node.js user id (no FK)
    provider: Mapped[str] = mapped_column(String, nullable=False, server_default="github")
    external_id: Mapped[int | None] = mapped_column(BigInteger)
    full_name: Mapped[str] = mapped_column(String, nullable=False)
    default_branch: Mapped[str] = mapped_column(String, nullable=False, server_default="main")
    indexed_branch: Mapped[str] = mapped_column(String, nullable=False, server_default="main")
    status: Mapped[str] = mapped_column(String, nullable=False, server_default="registered")
    status_reason: Mapped[str | None] = mapped_column(Text)
    last_indexed_commit_sha: Mapped[str | None] = mapped_column(String)  # checkpoint
    last_indexed_at: Mapped[datetime | None] = mapped_column(TZ)
    github_installation_id: Mapped[int | None] = mapped_column(BigInteger)
    webhook_secret_ref: Mapped[str | None] = mapped_column(String)
    file_rules: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    deletion_requested_at: Mapped[datetime | None] = mapped_column(TZ)
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[datetime] = mapped_column(TZ, server_default=text("now()"), onupdate=text("now()"))

    members: Mapped[list["RepositoryMember"]] = relationship(
        back_populates="repository", cascade="all, delete-orphan", passive_deletes=True
    )


class RepositoryMember(Base):
    """Who may query a repository."""

    __tablename__ = "repository_members"
    __table_args__ = (
        CheckConstraint(in_list("role", ("owner", "maintainer", "member")), name="role"),  #check constraints anotated form is in_list
        CheckConstraint(in_list("source", ("manual", "github_sync")), name="source"),
        Index("ix_repository_members_user", "user_id"),
    )

    repository_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("rag.repositories.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    role: Mapped[str] = mapped_column(String, nullable=False, server_default="member")
    source: Mapped[str] = mapped_column(String, nullable=False, server_default="manual")
    granted_at: Mapped[CreatedAt]

    repository: Mapped[Repository] = relationship(back_populates="members")
