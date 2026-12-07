
import json
from pathlib import PurePosixPath
from uuid import UUID, NAMESPACE_URL, uuid5

from sqlalchemy import text
from sqlalchemy.orm import Session


def create_local_indexing_job(
    db: Session,
    *,
    user_id: UUID,
    device_id: UUID,
    repository_id: UUID,
    event: dict,
) -> UUID:
    """
    Persist one authenticated local filesystem event.

    The caller must:
    1. Set the user's RLS context.
    2. Authenticate the device.
    3. Call this function inside the same transaction.

    This function does not commit the transaction.
    """

    sync_id = event.get("syncId")
    action = event.get("action")
    file_path = event.get("path")

    if not sync_id or not isinstance(sync_id, str):
        raise ValueError("A valid syncId is required.")

    if action not in {"add", "change", "delete"}:
        raise ValueError("Unsupported filesystem action.")

    if not isinstance(file_path, str) or not file_path:
        raise ValueError("A valid file path is required.")

    if len(file_path) > 1024 or "\\" in file_path:
        raise ValueError("Invalid repository-relative path.")

    parsed_path = PurePosixPath(file_path)

    if parsed_path.is_absolute() or ".." in parsed_path.parts:
        raise ValueError("Path must remain inside the repository.")

    if action != "delete":
        content = event.get("content")
        content_hash = event.get("hash")

        if not isinstance(content, str) or not isinstance(content_hash, str):
            raise ValueError("File content and hash are required.")

    # Stable IDs make retries idempotent for the same device event.
    job_id = uuid5(
        NAMESPACE_URL,
        f"walkie-local-sync:{device_id}:{sync_id}",
    )

    idempotency_key = f"local:{device_id}:{sync_id}"

    payload = {
        "event": event,
        "action": action,
        "path": file_path,
    }

    db.execute(
        text("""
            INSERT INTO rag.indexing_jobs (
                id,
                repository_id,
                overlay_owner_id,
                device_id,
                source,
                payload,
                files_total,
                idempotency_key
            )
            VALUES (
                :id,
                :repository_id,
                :overlay_owner_id,
                :device_id,
                'local_agent',
                CAST(:payload AS jsonb),
                1,
                :idempotency_key
            )
            ON CONFLICT (idempotency_key) DO NOTHING
        """),
        {
            "id": job_id,
            "repository_id": repository_id,
            "overlay_owner_id": user_id,
            "device_id": device_id,
            "payload": json.dumps(payload),
            "idempotency_key": idempotency_key,
        },
    )

    return job_id
