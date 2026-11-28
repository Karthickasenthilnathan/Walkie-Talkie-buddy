from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Integer, String, Text, Uuid, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .base import TZ, Base, UUIDPk, in_list

JOB_SOURCES = ("github_push", "github_manual", "full_reindex", "local_agent", "cleanup")
JOB_STATUSES = ("queued", "running", "succeeded", "partially_failed", "failed", "cancelled")


class IndexingJob(Base):
    __tablename__ = "indexing_jobs"
    __table_args__ = (
        CheckConstraint(in_list("source", JOB_SOURCES), name="source"),
        CheckConstraint(in_list("status", JOB_STATUSES), name="status"),
        Index("ix_jobs_repo_status", "repository_id", "status", text("queued_at DESC")),
        Index("ix_jobs_active", "status", postgresql_where=text("status IN ('queued','running')")),
    )

    id: Mapped[UUIDPk]
    repository_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rag.repositories.id", ondelete="CASCADE"), nullable=False)
    overlay_owner_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)  # NULL = shared index job
    device_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("rag.developer_devices.id", ondelete="SET NULL"))
    source: Mapped[str] = mapped_column(String, nullable=False)
    from_sha: Mapped[str | None] = mapped_column(String) #github prev commit sha 
    to_sha: Mapped[str | None] = mapped_column(String) #latest githuv commit sha
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    status: Mapped[str] = mapped_column(String, nullable=False, server_default="queued")
    celery_task_id: Mapped[str | None] = mapped_column(String)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    max_retries: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("3"))
    next_retry_at: Mapped[datetime | None] = mapped_column(TZ)
    files_total: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    files_indexed: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    files_failed: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    files_excluded: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    error_message: Mapped[str | None] = mapped_column(Text)
    request_id: Mapped[str | None] = mapped_column(String)
    idempotency_key: Mapped[str | None] = mapped_column(String, unique=True)  # e.g. X-GitHub-Delivery
    queued_at: Mapped[datetime] = mapped_column(TZ, server_default=text("now()"))
    started_at: Mapped[datetime | None] = mapped_column(TZ)
    finished_at: Mapped[datetime | None] = mapped_column(TZ)


class WebhookDelivery(Base):
    __tablename__ = "webhook_deliveries"

    delivery_id: Mapped[str] = mapped_column(String, primary_key=True)
    repository_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("rag.repositories.id", ondelete="CASCADE"))
    event: Mapped[str] = mapped_column(String, nullable=False)
    signature_ok: Mapped[bool] = mapped_column(Boolean, nullable=False)
    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("rag.indexing_jobs.id", ondelete="SET NULL"))
    received_at: Mapped[datetime] = mapped_column(TZ, server_default=text("now()"))
