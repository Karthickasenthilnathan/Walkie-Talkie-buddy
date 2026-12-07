
import hashlib
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models.developer import DeveloperDevice, DeviceRepository


def authenticate_device(
    db: Session,
    user_id: UUID,
    device_token: str,
    repository_id: UUID,
) -> UUID:
    """
    Authenticate a device using its raw token.

    The caller must set the authenticated user's RLS context
    before calling this function, inside the same transaction.
    """

    if not device_token or not device_token.strip():
        raise PermissionError("Invalid device credentials.")

    # Hash the supplied raw token. Only the hash is stored in PostgreSQL.
    token_hash = hashlib.sha256(
        device_token.encode("utf-8")
    ).hexdigest()

    # Verify:
    # 1. Token hash matches.
    # 2. Device belongs to the authenticated user.
    # 3. Device has not been revoked.
    # 4. Device is associated with the requested repository.
    statement = (
        select(DeveloperDevice.id)
        .join(
            DeviceRepository,
            DeviceRepository.device_id == DeveloperDevice.id,
        )
        .where(
            DeveloperDevice.token_hash == token_hash,
            DeveloperDevice.user_id == user_id,
            DeveloperDevice.revoked_at.is_(None),
            DeviceRepository.repository_id == repository_id,
        )
    )

    device_id = db.execute(statement).scalar_one_or_none()

    if device_id is None:
        raise PermissionError("Invalid device credentials.")

    # Update device activity timestamp.
    db.execute(
        update(DeveloperDevice)
        .where(DeveloperDevice.id == device_id)
        .values(last_seen_at=func.now())
    )

    return device_id
