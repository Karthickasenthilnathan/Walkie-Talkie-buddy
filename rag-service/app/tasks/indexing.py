from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.celery_app import celery_app
from app.core.worker_database import WorkerSessionLocal
import hashlib
import re
from pathlib import PurePosixPath
import math

from app.services.indexing_persistence_updated import (
    persist_indexed_file,
    delete_overlay_file,
)

from app.services.code_parser import (
    parse_source,
    collect_parse_issues,
)
from app.services.code_chunker import chunk_source
from app.services.embedding_service import embed_code_batch

def _extract_local_event(payload: dict) -> dict:
    """
    Validate and normalize a local filesystem event
    received through an indexing job.
    """

    if not isinstance(payload, dict):
        raise ValueError("Job payload must be an object.")

    event = payload.get("event")

    if not isinstance(event, dict):
        raise ValueError("Missing or invalid event object.")

    action = event.get("action")
    outer_action = payload.get("action")

    if action not in {"add", "change", "delete"}:
        raise ValueError(f"Unsupported event action: {action}")

    if outer_action and outer_action != action:
        raise ValueError("Outer action does not match event action.")

    # Validate and normalize the file path.
    path = event.get("path")
    outer_path = payload.get("path")

    if not isinstance(path, str) or not path.strip():
        raise ValueError("Invalid file path.")

    path = path.replace("\\", "/")
    parsed_path = PurePosixPath(path)

    if (
        parsed_path.is_absolute()
        or ".." in parsed_path.parts
        or re.match(r"^[a-zA-Z]:", path)
        or "\x00" in path
    ):
        raise ValueError("Invalid or unsafe repository path.")

    path = parsed_path.as_posix()

    if outer_path:
        normalized_outer = str(outer_path).replace("\\", "/")

        if PurePosixPath(normalized_outer).as_posix() != path:
            raise ValueError("Outer path does not match event path.")

    result = {
        "action": action,
        "path": path,
        "content": None,
        "content_hash": None,
        "sync_id": event.get("syncId"),
    }

    # ADD / CHANGE must contain source code.
    if action in {"add", "change"}:
        content = event.get("content")
        expected_hash = event.get("hash")

        if not isinstance(content, str) or not content:
            raise ValueError("Missing or empty file content.")

        if not isinstance(expected_hash, str):
            raise ValueError("Missing content hash.")

        actual_hash = hashlib.sha256(
            content.encode("utf-8")
        ).hexdigest()

        if actual_hash != expected_hash:
            raise ValueError("Content hash verification failed.")

        result["content"] = content
        result["content_hash"] = actual_hash

    return result
def _prepare_file_index(event: dict) -> dict:
    """
    Parse, chunk and embed a validated local file event.

    Does not access or modify the database.
    """

    if event["action"] not in {"add", "change"}:
        raise ValueError("Only add/change events can be indexed.")

    path = event["path"]
    content = event["content"]

    # 1. Parse source code.
    parsed = parse_source(path, content)

    # Collect syntax issues without automatically rejecting
    # incomplete source files.
    parse_issues = collect_parse_issues(parsed)

    # 2. Generate code-aware chunks.
    chunks = chunk_source(
        parsed,
        max_chunk_tokens=1200,
    )

    if not chunks:
        raise ValueError("No chunks were generated.")

    # 3. Generate embeddings in batches.
    chunk_contents = [
        chunk.content
        for chunk in chunks
    ]

    embeddings = embed_code_batch(
        chunk_contents,
        batch_size=8,
    )

    # 4. Validate embedding output.
    if len(embeddings) != len(chunks):
        raise ValueError(
            "Embedding count does not match chunk count."
        )

    for index, vector in enumerate(embeddings):
        if len(vector) != 768:
            raise ValueError(
                f"Embedding {index} has an invalid dimension."
            )

        if not all(math.isfinite(value) for value in vector):
            raise ValueError(
                f"Embedding {index} contains invalid values."
            )

    return {
        "path": path,
        "language": parsed.language,
        "content": content,
        "content_hash": event["content_hash"],
        "chunks": chunks,
        "embeddings": embeddings,
        "parse_issues": [
            {
                "node_type": issue.node_type,
                "start_line": issue.start_line,
                "end_line": issue.end_line,
                "message": issue.message,
            }
            for issue in parse_issues
        ],
    }

def _persist_prepared_file(
    db: Session,
    *,
    claimed_job: dict,
    prepared: dict,
) -> dict:
    """
    Persist a prepared file into the developer's private overlay.

    The caller must own an active database transaction.
    """

    result = persist_indexed_file(
        db,
        repository_id=UUID(claimed_job["repository_id"]),
        overlay_owner_id=UUID(claimed_job["overlay_owner_id"]),
        job_id=UUID(claimed_job["job_id"]),
        path=prepared["path"],
        content=prepared["content"],
        chunks=prepared["chunks"],
        embeddings=prepared["embeddings"],
    )

    return result
@celery_app.task(name="rag.test_task")
def test_task():
    return "Walkie Talkie Celery is working!"
@celery_app.task(name="rag.check_worker_db")
def check_worker_db():
    db = WorkerSessionLocal()

    try:
        current_user = db.execute(
            text("SELECT current_user")
        ).scalar()

        job_count = db.execute(
            text("SELECT COUNT(*) FROM rag.indexing_jobs")
        ).scalar()

        return {
            "database_user": current_user,
            "indexing_jobs_count": job_count,
            "status": "connected"
        }

    finally:
        db.close()


def _claim_local_indexing_job(
    db: Session,
    job_id: str,
    celery_task_id: str | None,
) -> dict:
    """
    Atomically claim a local indexing job after validating
    its developer device and repository authorization.

    Returns the job payload for the processing worker.
    """

    try:
        job_uuid = UUID(job_id)
    except (ValueError, TypeError):
        return {
            "status": "invalid",
            "reason": "Invalid job UUID",
        }

    with db.begin():

        # 1. Lock and retrieve the job.
        job = db.execute(
            text("""
                SELECT
                    id,
                    repository_id,
                    overlay_owner_id,
                    device_id,
                    source,
                    status,
                    payload
                FROM rag.indexing_jobs
                WHERE id = :job_id
                FOR UPDATE
            """),
            {"job_id": job_uuid},
        ).mappings().first()

        if not job:
            return {
                "status": "not_found",
                "job_id": job_id,
            }

        # 2. Validate job fields.
        if job["source"] != "local_agent":
            return {
                "status": "rejected",
                "reason": "Not a local agent job",
            }

        if not job["overlay_owner_id"] or not job["device_id"]:
            return {
                "status": "rejected",
                "reason": "Missing overlay owner or device",
            }

        if job["status"] != "queued":
            return {
                "status": "not_claimed",
                "reason": f"Job is already {job['status']}",
            }

        # 3. Establish developer RLS context.
        db.execute(
            text("""
                SELECT set_config(
                    'app.current_user_id',
                    :user_id,
                    true
                )
            """),
            {"user_id": str(job["overlay_owner_id"])},
        )

        # 4. Validate device authorization.
        device = db.execute(
            text("""
                SELECT
                    d.user_id,
                    d.revoked_at
                FROM rag.developer_devices d
                JOIN rag.device_repositories dr
                    ON dr.device_id = d.id
                WHERE
                    d.id = :device_id
                    AND dr.repository_id = :repository_id
                
            """),
            {
                "device_id": job["device_id"],
                "repository_id": job["repository_id"],
            },
        ).mappings().first()

        if not device:
            return {
                "status": "rejected",
                "reason": "Device is not authorized for repository",
            }

        if device["revoked_at"] is not None:
            return {
                "status": "rejected",
                "reason": "Device has been revoked",
            }

        if device["user_id"] != job["overlay_owner_id"]:
            return {
                "status": "rejected",
                "reason": "Device owner does not match overlay owner",
            }

        # 5. Atomically claim the job.
        claimed_job = db.execute(
            text("""
                UPDATE rag.indexing_jobs
                SET
                    status = 'running',
                    started_at = NOW(),
                    celery_task_id = :task_id
                WHERE
                    id = :job_id
                    AND status = 'queued'
                RETURNING id, status, started_at
            """),
            {
                "job_id": job_uuid,
                "task_id": celery_task_id,
            },
        ).mappings().first()

        if not claimed_job:
            return {
                "status": "not_claimed",
                "reason": "Job was claimed by another worker",
            }

        return {
            "status": "claimed",
            "job_id": str(claimed_job["id"]),
            "repository_id": str(job["repository_id"]),
            "overlay_owner_id": str(job["overlay_owner_id"]),
            "device_id": str(job["device_id"]),
            "payload": job["payload"],
            "celery_task_id": celery_task_id,
            "started_at": claimed_job["started_at"].isoformat(),
        }


@celery_app.task(
    bind=True,
    name="rag.claim_local_indexing_job",
)
def claim_local_indexing_job(self, job_id: str):
    db = WorkerSessionLocal()

    try:
        return _claim_local_indexing_job(
            db=db,
            job_id=job_id,
            celery_task_id=self.request.id,
        )

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()

@celery_app.task(bind=True, name="rag.process_local_indexing_job")
def process_local_indexing_job(self, job_id: str):
    db = WorkerSessionLocal()
    claimed_job = None

    try:
        # 1. Claim and authorize the job
        claimed_job = _claim_local_indexing_job(
            db,
            job_id,
            self.request.id,
        )

        if claimed_job.get("status") != "claimed":
            return claimed_job

        # 2. Extract and validate the event
        event = _extract_local_event(claimed_job["payload"])

        action = event["action"]

        # 3. Prepare the file outside the DB transaction
        prepared = None

        if action in ("add", "change"):
            prepared = _prepare_file_index(event)

        # 4. Persist the result in a new transaction
        with db.begin():

            db.execute(
                text("""
                    SELECT set_config(
                        'app.current_user_id',
                        :user_id,
                        true
                    )
                """),
                {
                    "user_id": claimed_job["overlay_owner_id"]
                },
            )

            if action in ("add", "change"):
                persistence_result = _persist_prepared_file(
                    db,
                    claimed_job=claimed_job,
                    prepared=prepared,
                )

                files_indexed = 1

            elif action == "delete":
                persistence_result = delete_overlay_file(
                    db,
                    repository_id=UUID(
                        claimed_job["repository_id"]
                    ),
                    overlay_owner_id=UUID(
                        claimed_job["overlay_owner_id"]
                    ),
                    path=event["path"],
                )

                files_indexed = 0

            else:
                raise ValueError(
                    f"Unsupported indexing action: {action}"
                )

            # 5. Mark the job as succeeded
            result = db.execute(
                text("""
                    UPDATE rag.indexing_jobs
                    SET
                        status = 'succeeded',
                        files_indexed = :files_indexed,
                        finished_at = NOW(),
                        error_message = NULL
                    WHERE
                        id = :job_id
                        AND status = 'running'
                        AND celery_task_id = :task_id
                    RETURNING id
                """),
                {
                    "job_id": UUID(claimed_job["job_id"]),
                    "task_id": self.request.id,
                    "files_indexed": files_indexed,
                },
            )

            if result.scalar_one_or_none() is None:
                raise RuntimeError(
                    "Could not mark indexing job as succeeded"
                )

        return {
            "status": "succeeded",
            "job_id": claimed_job["job_id"],
            "action": action,
            "path": event["path"],
            "persistence_result": persistence_result,
        }

    except Exception as exc:

        db.rollback()

        # 6. Mark the job as failed in a separate transaction
        if claimed_job and claimed_job.get("status") == "claimed":

            try:
                with db.begin():

                    db.execute(
                        text("""
                            SELECT set_config(
                                'app.current_user_id',
                                :user_id,
                                true
                            )
                        """),
                        {
                            "user_id": claimed_job["overlay_owner_id"]
                        },
                    )

                    db.execute(
                        text("""
                            UPDATE rag.indexing_jobs
                            SET
                                status = 'failed',
                                files_failed = 1,
                                error_message = :error_message,
                                finished_at = NOW()
                            WHERE
                                id = :job_id
                                AND status = 'running'
                                AND celery_task_id = :task_id
                        """),
                        {
                            "job_id": UUID(claimed_job["job_id"]),
                            "task_id": self.request.id,
                            "error_message": str(exc)[:2000],
                        },
                    )

            except Exception:
                db.rollback()
                raise

        raise

    finally:
        db.close()
from app.services.shared_indexing import index_shared_repository