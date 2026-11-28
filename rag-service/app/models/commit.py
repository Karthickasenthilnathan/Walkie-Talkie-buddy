from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import TZ, Base, CreatedAt, UUIDPk, in_list


class Commit(Base):
    __tablename__ = "commits"
    __table_args__ = (
        UniqueConstraint("repository_id", "sha", name="uq_commits_repository_id_sha"), #uq_commits_repository_id_sha is a unique composite key
        Index("ix_commits_repo_time", "repository_id", text("committed_at DESC")), #composite db index using repo id and commit time arranged in earlier to last by time thts why desc anoll
    )

    id: Mapped[UUIDPk]
    repository_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rag.repositories.id", ondelete="CASCADE"), nullable=False)
    sha: Mapped[str] = mapped_column(String, nullable=False)
    parent_shas: Mapped[list[str]] = mapped_column(ARRAY(String), nullable=False, server_default=text("'{}'"))  #used in answering queries related to file changes in prev commits
    branch: Mapped[str | None] = mapped_column(String)
    author_login: Mapped[str | None] = mapped_column(String)
    author_name: Mapped[str | None] = mapped_column(String)
    message: Mapped[str | None] = mapped_column(Text)
    committed_at: Mapped[datetime | None] = mapped_column(TZ)
    created_at: Mapped[CreatedAt]

    file_changes: Mapped[list["CommitFileChange"]] = relationship(
        back_populates="commit", cascade="all, delete-orphan", passive_deletes=True
    )


class CommitFileChange(Base):
    __tablename__ = "commit_file_changes"
    __table_args__ = (
        CheckConstraint(in_list("change_type", ("added", "modified", "removed", "renamed")), name="change_type"),
    )

    commit_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rag.commits.id", ondelete="CASCADE"), primary_key=True)
    path: Mapped[str] = mapped_column(String, primary_key=True)
    previous_path: Mapped[str | None] = mapped_column(String)
    change_type: Mapped[str] = mapped_column(String, nullable=False)
    additions: Mapped[int | None] = mapped_column(Integer)
    deletions: Mapped[int | None] = mapped_column(Integer)
    patch: Mapped[str | None] = mapped_column(Text)

    commit: Mapped[Commit] = relationship(back_populates="file_changes")
