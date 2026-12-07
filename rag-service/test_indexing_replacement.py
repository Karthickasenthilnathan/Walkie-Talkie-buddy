
from uuid import UUID

from sqlalchemy import text

from app.core.worker_database import WorkerSessionLocal
from app.services.code_parser import parse_source
from app.services.code_chunker import chunk_source
from app.services.embedding_service import embed_code_batch
from app.services.indexing_persistence_updated import persist_indexed_file


TEST_JOB_ID = UUID("67f0f2f6-2bc1-50ae-a033-d50ef15992d6")


def index_content(db, job, path, content):
    parsed = parse_source(path, content)
    chunks = chunk_source(parsed)

    if not chunks:
        raise ValueError("No chunks generated.")

    embeddings = embed_code_batch(
        [chunk.content for chunk in chunks]
    )

    return persist_indexed_file(
        db,
        repository_id=job["repository_id"],
        overlay_owner_id=job["overlay_owner_id"],
        job_id=job["id"],
        path=path,
        content=content,
        chunks=chunks,
        embeddings=embeddings,
    )


def main():
    db = WorkerSessionLocal()
    transaction = db.begin()

    try:
        job = db.execute(
            text("""
                SELECT id, repository_id, overlay_owner_id,
                       source, status, payload
                FROM rag.indexing_jobs
                WHERE id = :job_id
            """),
            {"job_id": TEST_JOB_ID},
        ).mappings().one_or_none()

        if job is None:
            raise ValueError("Test job not found.")

        if job["status"] != "queued":
            raise ValueError(
                f"Expected queued job, got {job['status']}."
            )

        if job["source"] != "local_agent":
            raise ValueError("Unexpected job source.")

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

        event = job["payload"]["event"]
        path = event["path"]
        original_content = event["content"]

        # First indexing operation.
        print("\n1. Creating initial version...")

        first = index_content(
            db, job, path, original_content
        )

        first_version_id = first["file_version_id"]

        print("Initial version:", first_version_id)
        print("Initial chunks:", first["chunk_count"])

        # Change the content to simulate a file modification.
        modified_content = (
            original_content
            + "\n\n# Replacement test: modified content\n"
        )

        # Second indexing operation on the SAME logical file.
        print("\n2. Replacing the existing version...")

        second = index_content(
            db, job, path, modified_content
        )

        second_version_id = second["file_version_id"]

        print("Replacement version:", second_version_id)
        print("New chunks:", second["chunk_count"])
        print("Deleted versions:", second["deleted_version_count"])
        print("Deleted chunks:", second["deleted_chunk_count"])
        print("Deleted embeddings:", second["deleted_embedding_count"])

        # Verify database state.
        file_row = db.execute(
            text("""
                SELECT id, active_version_id
                FROM rag.files
                WHERE repository_id = :repo_id
                  AND overlay_owner_id = :owner_id
                  AND path = :path
            """),
            {
                "repo_id": job["repository_id"],
                "owner_id": job["overlay_owner_id"],
                "path": path.replace("\\", "/"),
            },
        ).mappings().one()

        version_count = db.execute(
            text("""
                SELECT COUNT(*)
                FROM rag.file_versions
                WHERE file_id = :file_id
            """),
            {"file_id": file_row["id"]},
        ).scalar_one()

        old_version_exists = db.execute(
            text("""
                SELECT EXISTS (
                    SELECT 1
                    FROM rag.file_versions
                    WHERE id = :version_id
                )
            """),
            {"version_id": first_version_id},
        ).scalar_one()

        new_version_exists = db.execute(
            text("""
                SELECT EXISTS (
                    SELECT 1
                    FROM rag.file_versions
                    WHERE id = :version_id
                )
            """),
            {"version_id": second_version_id},
        ).scalar_one()

        print("\nREPLACEMENT TEST RESULTS")
        print("------------------------")
        print("Versions remaining:", version_count)
        print("Old version exists:", old_version_exists)
        print("New version exists:", new_version_exists)
        print(
            "Active version is new:",
            file_row["active_version_id"] == second_version_id
        )

        assert version_count == 1
        assert old_version_exists is False
        assert new_version_exists is True
        assert file_row["active_version_id"] == second_version_id
        assert second["deleted_version_count"] == 1

        print("\nALL REPLACEMENT CHECKS PASSED!")

    finally:
        if transaction.is_active:
            transaction.rollback()

        db.close()

        print("\nTest transaction rolled back.")
        print("No test records were permanently saved.")


if __name__ == "__main__":
    main()
