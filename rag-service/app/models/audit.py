from __future__ import annotations
import uuid
from datetime import datetime
from sqlalchemy import BigInteger, CheckConstraint, Identity, Index, String, Uuid, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from .base import TZ, Base, in_list


class AuditLog(Base):
    """Append-only (UPDATE/DELETE revoked in the migration). No FKs, so it survives repo deletion."""

    __tablename__ = "audit_log"
    __table_args__ = (
        CheckConstraint(in_list("actor_type", ("user", "device", "webhook", "system")), name="actor_type"),
        Index("ix_audit_repo", "repository_id", text("occurred_at DESC")),
        Index("ix_audit_actor", "actor_user_id", text("occurred_at DESC")),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    occurred_at: Mapped[datetime] = mapped_column(TZ, server_default=text("now()"))
    actor_type: Mapped[str] = mapped_column(String, nullable=False)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    device_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    action: Mapped[str] = mapped_column(String, nullable=False)  # repo.registered, job.manual_retry, ...
    entity_type: Mapped[str | None] = mapped_column(String)
    entity_id: Mapped[str | None] = mapped_column(String)
    repository_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    request_id: Mapped[str | None] = mapped_column(String)
    meta: Mapped[dict] = mapped_column("metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb"))
