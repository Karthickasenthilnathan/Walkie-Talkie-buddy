from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import ForeignKey, Index, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from .base import TZ, Base, CreatedAt, UUIDPk


class DeveloperDevice(Base):
    """A Watchdog agent / developer machine. Only the token HASH is stored."""

    __tablename__ = "developer_devices"
    __table_args__ = (Index("ix_developer_devices_user", "user_id"),)

    id: Mapped[UUIDPk]
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    name: Mapped[str] = mapped_column(String, nullable=False)
    token_hash: Mapped[str] = mapped_column(String, nullable=False, unique=True)  # sha256
    last_seen_at: Mapped[datetime | None] = mapped_column(TZ)
    revoked_at: Mapped[datetime | None] = mapped_column(TZ)
    created_at: Mapped[CreatedAt]


class DeviceRepository(Base):
    """Repos a device is authorised to report on."""

    __tablename__ = "device_repositories"

    device_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("rag.developer_devices.id", ondelete="CASCADE"), primary_key=True
    )
    repository_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("rag.repositories.id", ondelete="CASCADE"), primary_key=True
    )
