from __future__ import annotations

import hashlib
from pathlib import PurePosixPath
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session
from sqlalchemy import delete, func, select, text

from app.models import (
    Chunk,
    ChunkEmbedding,
    EmbeddingModel,
    File,
    FileVersion,
)
from app.services.code_chunker import ChunkDraft


EXPECTED_MODEL_NAME = "nomic-ai/CodeRankEmbed"
EXPECTED_DIMENSION = 768


def _validate_path(path: str) -> str:
    normalized = path.replace("\\", "/")
    parsed = PurePosixPath(normalized)

    if not normalized.strip() or parsed.is_absolute():
        raise ValueError("File path must be a non-empty relative path.")

    if ".." in parsed.parts:
        raise ValueError("File path cannot escape the repository.")

    return parsed.as_posix()


def _get_embedding_model(db: Session) -> EmbeddingModel:
    model = db.execute(
        select(EmbeddingModel).where(
            EmbeddingModel.is_active.is_(True)
        )
    ).scalar_one_or_none()

    if model is None:
        raise ValueError("No active embedding model is registered.")

    if model.name != EXPECTED_MODEL_NAME:
        raise ValueError(f"Unexpected embedding model: {model.name}")

    if model.dimension != EXPECTED_DIMENSION:
        raise ValueError(
            f"Expected {EXPECTED_DIMENSION} dimensions, "
            f"got {model.dimension}."
        )

    return model


def persist_indexed_file(
    db: Session,
    *,
    repository_id: UUID,
    overlay_owner_id: UUID | None,
    job_id: UUID,
    path: str,
    content: str,
    chunks: list[ChunkDraft],
    embeddings: list[list[float]],
    commit_sha: str | None = None,
) -> dict:
    """
    Persist one indexed file.

    If the logical file already exists, its previous versions, chunks,
    and embeddings are permanently deleted after the new version has
    been fully inserted and activated.

    Does not commit or roll back. The caller owns the transaction.
    """

    if not content:
        raise ValueError("File content cannot be empty.")

    if not chunks:
        raise ValueError("At least one chunk is required.")

    if len(chunks) != len(embeddings):
        raise ValueError("Number of chunks and embeddings must match.")

    normalized_path = _validate_path(path)
    model = _get_embedding_model(db)

    # Validate every vector before writing anything.
    for index, vector in enumerate(embeddings):
        if len(vector) != model.dimension:
            raise ValueError(
                f"Embedding {index} has {len(vector)} dimensions; "
                f"expected {model.dimension}."
            )

    content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()

    # 1. Find or create the logical file record.
    file_record = db.execute(
        select(File)
        .where(
            File.repository_id == repository_id,
            File.overlay_owner_id == overlay_owner_id,
            File.path == normalized_path,
        )
        .with_for_update()
    ).scalar_one_or_none()

    language = chunks[0].language

    if file_record is None:
        file_record = File(
            repository_id=repository_id,
            overlay_owner_id=overlay_owner_id,
            path=normalized_path,
            language=language,
            is_tombstone=False,
        )
        db.add(file_record)
        db.flush()
    else:
        file_record.language = language
        file_record.is_tombstone = False

    # 2. Remember previous versions. Delete them only after the
    # replacement has been persisted and activated.
    old_version_ids = list(
        db.execute(
            select(FileVersion.id).where(
                FileVersion.file_id == file_record.id
            )
        ).scalars()
    )

    # 3. Create the replacement version.
    version = FileVersion(
        file_id=file_record.id,
        content_hash=content_hash,
        commit_sha=commit_sha,
        size_bytes=len(content.encode("utf-8")),
        line_count=len(content.splitlines()),
        status="indexing",
        job_id=job_id,
        embedding_model_id=model.id,
    )
    db.add(version)
    db.flush()

    # 4. Insert chunks in parent-first order.
    chunk_ids: dict[int, UUID] = {}

    for index, draft in enumerate(chunks):
        parent_id = None

        if draft.parent_index is not None:
            if draft.parent_index not in chunk_ids:
                raise ValueError(
                    f"Parent chunk {draft.parent_index} "
                    "has not been persisted."
                )
            parent_id = chunk_ids[draft.parent_index]

        chunk = Chunk(
            file_version_id=version.id,
            parent_chunk_id=parent_id,
            chunk_type=draft.chunk_type,
            name=draft.name,
            qualified_name=draft.qualified_name,
            signature=draft.signature,
            language=draft.language,
            start_line=draft.start_line,
            end_line=draft.end_line,
            subchunk_index=draft.subchunk_index,
            content=draft.content,
            content_hash=draft.content_hash,
            token_count=draft.token_count,
            search_text=draft.search_text,
        )
        db.add(chunk)
        db.flush()
        chunk_ids[index] = chunk.id

    # 5. Insert embeddings.
    for index, vector in enumerate(embeddings):
        db.add(
            ChunkEmbedding(
                chunk_id=chunk_ids[index],
                embedding_model_id=model.id,
                embedding=vector,
            )
        )

    db.flush()

    # 6. Activate the replacement version.
    version.status = "indexed"
    version.indexed_at = func.now()
    file_record.active_version_id = version.id
    db.flush()

    # 7. Permanently delete old data in FK-safe order.
    deleted_embedding_count = 0
    deleted_chunk_count = 0
    deleted_version_count = 0

    if old_version_ids:
        old_chunk_ids = select(Chunk.id).where(
            Chunk.file_version_id.in_(old_version_ids)
        )

        embedding_result = db.execute(
            delete(ChunkEmbedding)
            .where(ChunkEmbedding.chunk_id.in_(old_chunk_ids))
            .execution_options(synchronize_session=False)
        )
        deleted_embedding_count = embedding_result.rowcount or 0

        chunk_result = db.execute(
            delete(Chunk)
            .where(Chunk.file_version_id.in_(old_version_ids))
            .execution_options(synchronize_session=False)
        )
        deleted_chunk_count = chunk_result.rowcount or 0

        version_result = db.execute(
            delete(FileVersion)
            .where(FileVersion.id.in_(old_version_ids))
            .execution_options(synchronize_session=False)
        )
        deleted_version_count = version_result.rowcount or 0

    db.flush()

    return {
        "file_id": file_record.id,
        "file_version_id": version.id,
        "chunk_count": len(chunks),
        "embedding_count": len(embeddings),
        "embedding_model_id": model.id,
        "deleted_version_count": deleted_version_count,
        "deleted_chunk_count": deleted_chunk_count,
        "deleted_embedding_count": deleted_embedding_count,
    }

def delete_overlay_file(
    db: Session,
    *,
    repository_id: UUID,
    overlay_owner_id: UUID,
    path: str,
) -> dict:
    """
    Permanently remove a developer's indexed overlay data
    and leave a tombstone to hide the shared version.

    Does not commit or roll back.
    The caller owns the transaction.
    """

    if not overlay_owner_id:
        raise ValueError("Overlay owner ID is required.")

    normalized_path = _validate_path(path)

    # 1. Find the developer's overlay record.
    file_record = db.execute(
        select(File)
        .where(
            File.repository_id == repository_id,
            File.overlay_owner_id == overlay_owner_id,
            File.path == normalized_path,
        )
        .with_for_update()
    ).scalar_one_or_none()

    # 2. If no overlay exists, create a tombstone.
    # This is necessary when the file exists only in the shared index.
    if file_record is None:
        file_record = File(
            repository_id=repository_id,
            overlay_owner_id=overlay_owner_id,
            path=normalized_path,
            is_tombstone=True,
            active_version_id=None,
        )
        db.add(file_record)
        db.flush()

        return {
            "file_id": file_record.id,
            "tombstone_created": True,
            "deleted_version_count": 0,
            "deleted_chunk_count": 0,
            "deleted_embedding_count": 0,
            "deleted_import_count": 0,
        }

    # 3. Count dependent records before deletion.
    version_count = db.execute(
        select(func.count())
        .select_from(FileVersion)
        .where(FileVersion.file_id == file_record.id)
    ).scalar_one()

    chunk_count = db.execute(
        select(func.count())
        .select_from(Chunk)
        .join(
            FileVersion,
            Chunk.file_version_id == FileVersion.id,
        )
        .where(FileVersion.file_id == file_record.id)
    ).scalar_one()

    embedding_count = db.execute(
        select(func.count())
        .select_from(ChunkEmbedding)
        .join(
            Chunk,
            ChunkEmbedding.chunk_id == Chunk.id,
        )
        .join(
            FileVersion,
            Chunk.file_version_id == FileVersion.id,
        )
        .where(FileVersion.file_id == file_record.id)
    ).scalar_one()

    import_count = db.execute(
        text("""
            SELECT COUNT(*)
            FROM rag.file_imports
            WHERE file_version_id IN (
                SELECT id
                FROM rag.file_versions
                WHERE file_id = :file_id
            )
        """),
        {"file_id": file_record.id},
    ).scalar_one()

    # 4. Clear the active version pointer and mark tombstone.
    file_record.active_version_id = None
    file_record.is_tombstone = True

    db.flush()

    # 5. Delete all versions.
    # Database FK cascades delete chunks, embeddings,
    # child chunks and file_imports.
    deleted = db.execute(
        delete(FileVersion)
        .where(FileVersion.file_id == file_record.id)
        .execution_options(synchronize_session=False)
    )

    db.flush()

    return {
        "file_id": file_record.id,
        "tombstone_created": False,
        "deleted_version_count": deleted.rowcount or 0,
        "deleted_chunk_count": chunk_count,
        "deleted_embedding_count": embedding_count,
        "deleted_import_count": import_count,
    }
