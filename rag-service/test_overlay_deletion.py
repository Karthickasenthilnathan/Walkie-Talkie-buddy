
from uuid import UUID, uuid4

from sqlalchemy import text, select

from app.core.worker_database import WorkerSessionLocal
from app.models import File
from app.services.code_parser import parse_source
from app.services.code_chunker import chunk_source
from app.services.embedding_service import embed_code_batch
from app.services.indexing_persistence_updated import (
    persist_indexed_file,
    delete_overlay_file,
)


TEST_JOB_ID = UUID("67f0f2f6-2bc1-50ae-a033-d50ef15992d6")


def main():
    db = WorkerSessionLocal()
    transaction = db.begin()

    try:
        # 1. Load the existing test job.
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

        repository_id = job["repository_id"]
        owner_id = job["overlay_owner_id"]

        # -------------------------------------------------
        # SCENARIO A: Delete an existing private overlay.
        # -------------------------------------------------

        print("\n1. Testing deletion of existing overlay...")

        event = job["payload"]["event"]
        path_a = event["path"]
        content = event["content"]

        parsed = parse_source(path_a, content)
        chunks = chunk_source(parsed)
        embeddings = embed_code_batch(
            [chunk.content for chunk in chunks]
        )

        indexed = persist_indexed_file(
            db,
            repository_id=repository_id,
            overlay_owner_id=owner_id,
            job_id=job["id"],
            path=path_a,
            content=content,
            chunks=chunks,
            embeddings=embeddings,
        )

        print("Overlay created:", indexed["file_id"])

        deleted_a = delete_overlay_file(
            db,
            repository_id=repository_id,
            overlay_owner_id=owner_id,
            path=path_a,
        )

        print("Deletion result:", deleted_a)

        overlay_a = db.execute(
            select(File).where(
                File.id == indexed["file_id"]
            )
        ).scalar_one()

        remaining_versions = db.execute(
            text("""
                SELECT COUNT(*)
                FROM rag.file_versions
                WHERE file_id = :file_id
            """),
            {"file_id": indexed["file_id"]},
        ).scalar_one()

        assert overlay_a.is_tombstone is True
        assert overlay_a.active_version_id is None
        assert remaining_versions == 0
        assert deleted_a["deleted_version_count"] == 1

        print("Existing overlay deletion: PASSED")

        # -------------------------------------------------
        # SCENARIO B: Delete a shared-only file locally.
        # -------------------------------------------------

        print("\n2. Testing shared-only file tombstone...")

        path_b = f"__tombstone_test__/{uuid4().hex}.py"

        # Simulate a file that exists in the shared index.
        shared_file = File(
            repository_id=repository_id,
            overlay_owner_id=None,
            path=path_b,
            language="python",
            is_tombstone=False,
        )

        db.add(shared_file)
        db.flush()

        shared_file_id = shared_file.id

        deleted_b = delete_overlay_file(
            db,
            repository_id=repository_id,
            overlay_owner_id=owner_id,
            path=path_b,
        )

        print("Tombstone result:", deleted_b)

        # Shared record must remain untouched.
        shared_still_exists = db.execute(
            select(File).where(
                File.id == shared_file_id
            )
        ).scalar_one_or_none()

        # Developer's overlay tombstone must exist.
        overlay_b = db.execute(
            select(File).where(
                File.repository_id == repository_id,
                File.overlay_owner_id == owner_id,
                File.path == path_b,
            )
        ).scalar_one_or_none()

        assert shared_still_exists is not None
        assert shared_still_exists.is_tombstone is False

        assert overlay_b is not None
        assert overlay_b.is_tombstone is True
        assert overlay_b.active_version_id is None

        assert deleted_b["tombstone_created"] is True

        print("Shared-only tombstone: PASSED")

        print("\nALL DELETION TESTS PASSED!")

    finally:
        if transaction.is_active:
            transaction.rollback()

        db.close()

        print("\nTest transaction rolled back.")
        print("No test records were permanently saved.")


if __name__ == "__main__":
    main()
