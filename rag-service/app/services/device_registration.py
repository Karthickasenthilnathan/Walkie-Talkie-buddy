
import hashlib
import secrets
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.developer import DeveloperDevice, DeviceRepository
from app.models.repository import Repository, RepositoryMember


def register_device(
    db: Session,
    user_id: UUID,
    full_name: str,
    device_name: str,
):
    # 1. Find the repository, or create it for this user.
    repository = db.execute(
        select(Repository).where(
            Repository.provider == "github",
            Repository.full_name == full_name,
        )
    ).scalar_one_or_none()

    if repository is None:
        repository = Repository(
            owner_user_id=user_id,
            provider="github",
            full_name=full_name,
        )
        db.add(repository)
        db.flush()

    # 2. Ensure the authenticated user has repository membership.
    membership = db.execute(
        select(RepositoryMember).where(
            RepositoryMember.repository_id == repository.id,
            RepositoryMember.user_id == user_id,
        )
    ).scalar_one_or_none()

    if membership is None:
        if repository.owner_user_id != user_id:
            raise PermissionError(
                "You do not have permission to register this repository."
            )

        membership = RepositoryMember(
            repository_id=repository.id,
            user_id=user_id,
            role="owner",
            source="manual",
        )
        db.add(membership)

    # 3. Generate a one-time device token.
    raw_token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_token.encode()).hexdigest()

    # 4. Create the device.
    device = DeveloperDevice(
        user_id=user_id,
        name=device_name,
        token_hash=token_hash,
    )
    db.add(device)
    db.flush()

    # 5. Associate the device with the repository.
    association = DeviceRepository(
        device_id=device.id,
        repository_id=repository.id,
    )
    db.add(association)
    db.flush()

    # Return the raw token only to the caller.
    return {
        "device_id": str(device.id),
        "device_token": raw_token,
        "repository_id": str(repository.id),
        "repository": repository.full_name,
    }
