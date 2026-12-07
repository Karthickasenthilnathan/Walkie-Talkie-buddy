from __future__ import annotations

import asyncio
import hashlib
import json
import math
from uuid import UUID, uuid4

from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from app.core.celery_app import celery_app
from app.core.worker_database import WorkerSessionLocal
from app.models import Chunk, ChunkEmbedding, File, FileVersion
from app.services.code_chunker import chunk_source
from app.services.code_parser import (
    collect_parse_issues,
    detect_language,
    parse_source,
    UnsupportedLanguageError,
)
from app.services.embedding_service import embed_code_batch
from app.services.indexing_persistence_updated import persist_indexed_file
from app.services.repository_ingestion import RepositoryIngestionService


def _prepare_shared_file(file_data: dict) -> dict:
    """Parse, chunk and embed one validated GitHub source file."""
    path = file_data["path"]
    content = file_data["text"]

    parsed = parse_source(path, content)
    parse_issues = collect_parse_issues(parsed)

    # Keep this aligned with the tested, tokenizer-aware chunker.
    chunks = chunk_source(parsed, max_chunk_tokens=512)
    if not chunks:
        raise ValueError(f"No code chunks generated for {path}")

    raw_embeddings = embed_code_batch(
        [chunk.content for chunk in chunks],
        batch_size=2,
    )

    if len(raw_embeddings) != len(chunks):
        raise ValueError(
            f"Embedding count mismatch for {path}: "
            f"{len(raw_embeddings)} vectors for {len(chunks)} chunks"
        )

    embeddings: list[list[float]] = []
    for index, vector in enumerate(raw_embeddings):
        normalized_vector = [float(value) for value in vector]

        if len(normalized_vector) != 768:
            raise ValueError(
                f"Embedding {index} for {path} has "
                f"{len(normalized_vector)} dimensions; expected 768"
            )

        if not all(math.isfinite(value) for value in normalized_vector):
            raise ValueError(
                f"Embedding {index} for {path} contains a non-finite value"
            )

        embeddings.append(normalized_vector)

    content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()

    return {
        "path": path,
        "content": content,
        "content_hash": content_hash,
        "chunks": chunks,
        "embeddings": embeddings,
        "parse_issue_count": len(parse_issues),
    }


def _delete_stale_shared_files(
    db: Session,
    *,
    repository_id: UUID,
    keep_paths: set[str],
) -> dict:
    """
    Remove shared files absent from the successfully downloaded snapshot.

    This deliberately never touches private overlay rows or tombstones.
    The caller must own the transaction.
    """
    records = db.execute(
        select(File)
        .where(
            File.repository_id == repository_id,
            File.overlay_owner_id.is_(None),
        )
        .with_for_update()
    ).scalars().all()

    deleted_files = 0
    deleted_versions = 0
    deleted_chunks = 0
    deleted_embeddings = 0

    for file_record in records:
        if file_record.path in keep_paths:
            continue

        # Clear the active-version pointer before deleting versions.
        file_record.active_version_id = None
        db.flush()

        version_ids = select(FileVersion.id).where(
            FileVersion.file_id == file_record.id
        )
        chunk_ids = select(Chunk.id).where(
            Chunk.file_version_id.in_(version_ids)
        )

        embedding_result = db.execute(
            delete(ChunkEmbedding)
            .where(ChunkEmbedding.chunk_id.in_(chunk_ids))
            .execution_options(synchronize_session=False)
        )
        deleted_embeddings += embedding_result.rowcount or 0

        chunk_result = db.execute(
            delete(Chunk)
            .where(Chunk.file_version_id.in_(version_ids))
            .execution_options(synchronize_session=False)
        )
        deleted_chunks += chunk_result.rowcount or 0

        version_result = db.execute(
            delete(FileVersion)
            .where(FileVersion.file_id == file_record.id)
            .execution_options(synchronize_session=False)
        )
        deleted_versions += version_result.rowcount or 0

        db.flush()
        db.delete(file_record)
        deleted_files += 1

    db.flush()

    return {
        "deleted_files": deleted_files,
        "deleted_versions": deleted_versions,
        "deleted_chunks": deleted_chunks,
        "deleted_embeddings": deleted_embeddings,
    }


@celery_app.task(
    bind=True,
    name="rag.index_shared_repository",
)
def index_shared_repository(self, repository_id: str) -> dict:
    """
    Index the current default-branch GitHub snapshot into the shared index.

    Shared rows always use overlay_owner_id=None. This task does not use
    developer-device authorization and never writes private overlay rows.
    """
    try:
        repo_uuid = UUID(repository_id)
    except (ValueError, TypeError) as exc:
        raise ValueError("Invalid repository UUID") from exc

    db = WorkerSessionLocal()
    job_id = uuid4()
    task_id = str(self.request.id or uuid4())
    job_created = False

    try:
        # Create the job and mark the repository as indexing.
        with db.begin():
            repository = db.execute(
                text("""
                    SELECT
                        id,
                        full_name,
                        default_branch,
                        github_installation_id,
                        last_indexed_commit_sha,
                        status
                    FROM rag.repositories
                    WHERE id = :repository_id
                    FOR UPDATE
                """),
                {"repository_id": repo_uuid},
            ).mappings().first()

            if repository is None:
                raise ValueError(f"Repository not found: {repo_uuid}")

            if repository["status"] == "indexing":
                raise RuntimeError(
                    "Repository already has an indexing operation in progress."
                )

            installation_id = repository["github_installation_id"]
            if installation_id is None:
                raise ValueError(
                    "Repository has no GitHub App installation ID."
                )

            previous_commit_sha = repository["last_indexed_commit_sha"]

            db.execute(
                text("""
                    INSERT INTO rag.indexing_jobs (
                        id,
                        repository_id,
                        overlay_owner_id,
                        device_id,
                        source,
                        from_sha,
                        status,
                        celery_task_id,
                        payload,
                        idempotency_key,
                        started_at
                    )
                    VALUES (
                        :id,
                        :repository_id,
                        NULL,
                        NULL,
                        'github_manual',
                        :from_sha,
                        'running',
                        :celery_task_id,
                        CAST(:payload AS jsonb),
                        :idempotency_key,
                        NOW()
                    )
                """),
                {
                    "id": job_id,
                    "repository_id": repo_uuid,
                    "from_sha": previous_commit_sha,
                    "celery_task_id": task_id,
                    "payload": json.dumps({
                        "branch": repository["default_branch"],
                        "trigger": "manual_shared_snapshot",
                    }),
                    "idempotency_key": f"github_manual:{repo_uuid}:{task_id}",
                },
            )

            db.execute(
                text("""
                    UPDATE rag.repositories
                    SET status = 'indexing',
                        status_reason = NULL
                    WHERE id = :repository_id
                """),
                {"repository_id": repo_uuid},
            )

        job_created = True

        # Inspect and download the exact immutable GitHub commit.
        ingestion = RepositoryIngestionService()

        async def fetch_snapshot():
            inspection = await ingestion.inspect_repository(
                int(installation_id),
                repository["full_name"],
            )
            download = await ingestion.download_and_validate(
                int(installation_id),
                inspection,
                max_concurrency=5,
            )
            return inspection, download

        inspection_report, download_report = asyncio.run(fetch_snapshot())

        # A snapshot with missing eligible files is not complete.
        if (
            download_report["download_failed"]
            or download_report["processing_failed"]
        ):
            raise RuntimeError(
                "GitHub snapshot download/validation was incomplete: "
                f"{download_report['download_failed']} download failures, "
                f"{download_report['processing_failed']} processing failures."
            )

        valid_files = download_report["valid_files"]
        if not valid_files:
            raise RuntimeError(
                "No valid files were available to index; refusing to "
                "mark an empty snapshot as successful."
            )

        # Only send languages supported by the current Tree-sitter parser
        # into parsing/chunking/embedding. Other repository files are counted
        # as excluded rather than failing the entire snapshot.
        prepared_files = []
        unsupported_files = []

        for file_data in valid_files:
            path = file_data["path"]

            try:
                detect_language(path)
            except UnsupportedLanguageError:
                unsupported_files.append(path)
                continue

            prepared_files.append(_prepare_shared_file(file_data))

        if not prepared_files:
            raise RuntimeError(
                "No supported source files were available for indexing."
            )

        print(f"Supported files: {len(prepared_files)}")
        print(f"Unsupported files skipped: {len(unsupported_files)}")

        commit_sha = inspection_report["commit_sha"]
        branch = inspection_report["branch"]
        keep_paths = {item["path"] for item in prepared_files}

        total_chunks = sum(len(item["chunks"]) for item in prepared_files)
        total_embeddings = sum(
            len(item["embeddings"]) for item in prepared_files
        )
        total_parse_issues = sum(
            item["parse_issue_count"] for item in prepared_files
        )

        excluded_count = (
            inspection_report["excluded_files_count"]
            + download_report["validation_rejected"]
            + len(unsupported_files)
        )

        # Persist all shared files, remove stale shared paths, and advance
        # the commit checkpoint atomically.
        with db.begin():
            for prepared in prepared_files:
                persist_indexed_file(
                    db,
                    repository_id=repo_uuid,
                    overlay_owner_id=None,
                    job_id=job_id,
                    path=prepared["path"],
                    content=prepared["content"],
                    chunks=prepared["chunks"],
                    embeddings=prepared["embeddings"],
                    commit_sha=commit_sha,
                )

            stale_cleanup = _delete_stale_shared_files(
                db,
                repository_id=repo_uuid,
                keep_paths=keep_paths,
            )

            db.execute(
                text("""
                    UPDATE rag.repositories
                    SET
                        status = 'active',
                        status_reason = NULL,
                        indexed_branch = :branch,
                        last_indexed_commit_sha = :commit_sha,
                        last_indexed_at = NOW()
                    WHERE id = :repository_id
                """),
                {
                    "repository_id": repo_uuid,
                    "branch": branch,
                    "commit_sha": commit_sha,
                },
            )

            db.execute(
                text("""
                    UPDATE rag.indexing_jobs
                    SET
                        status = 'succeeded',
                        to_sha = :commit_sha,
                        files_total = :files_total,
                        files_indexed = :files_indexed,
                        files_failed = 0,
                        files_excluded = :files_excluded,
                        payload = CAST(:payload AS jsonb),
                        finished_at = NOW(),
                        error_message = NULL
                    WHERE id = :job_id
                      AND status = 'running'
                      AND celery_task_id = :task_id
                """),
                {
                    "job_id": job_id,
                    "task_id": task_id,
                    "commit_sha": commit_sha,
                    "files_total": inspection_report["total_blob_entries"],
                    "files_indexed": len(prepared_files),
                    "files_excluded": excluded_count,
                    "payload": json.dumps({
                        "branch": branch,
                        "commit_sha": commit_sha,
                        "tree_sha": inspection_report["tree_sha"],
                        "eligible_files": inspection_report["eligible_files_count"],
                        "valid_files": len(valid_files),
                        "rejected_files": download_report["validation_rejected"],
                        "unsupported_files": len(unsupported_files),
                        "unsupported_file_paths": unsupported_files,
                        "excluded_files": excluded_count,
                        "chunks": total_chunks,
                        "embeddings": total_embeddings,
                        "parse_issues": total_parse_issues,
                        "stale_cleanup": stale_cleanup,
                    }),
                },
            )

        return {
            "status": "succeeded",
            "job_id": str(job_id),
            "repository_id": str(repo_uuid),
            "repository": repository["full_name"],
            "branch": branch,
            "commit_sha": commit_sha,
            "files_indexed": len(prepared_files),
            "files_excluded": excluded_count,
            "unsupported_files": len(unsupported_files),
            "chunks": total_chunks,
            "embeddings": total_embeddings,
            "parse_issues": total_parse_issues,
            "stale_cleanup": stale_cleanup,
        }

    except Exception as exc:
        db.rollback()

        if job_created:
            try:
                with db.begin():
                    db.execute(
                        text("""
                            UPDATE rag.indexing_jobs
                            SET
                                status = 'failed',
                                files_failed = GREATEST(files_failed, 1),
                                error_message = :error_message,
                                finished_at = NOW()
                            WHERE id = :job_id
                              AND status = 'running'
                        """),
                        {
                            "job_id": job_id,
                            "error_message": str(exc)[:2000],
                        },
                    )

                    db.execute(
                        text("""
                            UPDATE rag.repositories
                            SET
                                status = CASE
                                    WHEN last_indexed_commit_sha IS NULL
                                        THEN 'failed'
                                    ELSE 'active'
                                END,
                                status_reason = :reason
                            WHERE id = :repository_id
                        """),
                        {
                            "repository_id": repo_uuid,
                            "reason": str(exc)[:2000],
                        },
                    )
            except Exception:
                db.rollback()
                raise

        raise

    finally:
        db.close()
