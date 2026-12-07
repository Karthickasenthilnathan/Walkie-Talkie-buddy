
from uuid import UUID

from app.core.database import SessionLocal, set_user_context
from app.services.retrieval_service import resolve_overlay_results


USER_ID = UUID("b8080645-6442-4990-896f-ff901c31705e")
REPOSITORY_ID = UUID("351e9692-2eb0-4690-8803-40813853e12a")


def main():
    # Synthetic retrieval results make the test deterministic.
    shared_results = [
        {
            "path": "rag-service/app/core/config.py",
            "scope": "shared",
            "vector_rank": 1,
        },
        {
            "path": "rag-service/app/core/database.py",
            "scope": "shared",
            "vector_rank": 2,
        },
        {
            "path": "walkie-test.py",
            "scope": "shared",
            "vector_rank": 3,
        },
    ]

    private_results = [
        {
            "path": "rag-service/app/core/config.py",
            "scope": "overlay",
            "vector_rank": 1,
        },
        {
            "path": "rag-service/app/services/file_filter.py",
            "scope": "overlay",
            "vector_rank": 2,
        },
    ]

    with SessionLocal() as db:
        with db.begin():
            set_user_context(db, USER_ID)

            results = resolve_overlay_results(
                db=db,
                repository_id=REPOSITORY_ID,
                user_id=USER_ID,
                shared_results=shared_results,
                private_results=private_results,
            )

    # TEST 1: The overlay config.py must shadow shared config.py.
    config_results = [
        r for r in results
        if r["path"] == "rag-service/app/core/config.py"
    ]

    assert len(config_results) == 1
    assert config_results[0]["scope"] == "overlay"
    print("PASS: Overlay shadows shared version.")

    # TEST 2: Shared-only files must remain.
    assert any(
        r["path"] == "rag-service/app/core/database.py"
        and r["scope"] == "shared"
        for r in results
    )
    print("PASS: Shared-only files remain.")

    # TEST 3: Tombstones must hide shared files.
    assert not any(
        r["path"] == "walkie-test.py"
        for r in results
    )
    print("PASS: Tombstoned paths are excluded.")

    # TEST 4: Private-only files must remain.
    assert any(
        r["path"] == "rag-service/app/services/file_filter.py"
        and r["scope"] == "overlay"
        for r in results
    )
    print("PASS: Private-only files remain.")

    print("\nSUCCESS: All M7.5 resolution tests passed!")


if __name__ == "__main__":
    main()
