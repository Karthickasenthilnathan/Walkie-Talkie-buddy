
from uuid import UUID, uuid4

from app.core.database import SessionLocal, set_user_context
from app.services.embedding_service import embed_query
from app.services.retrieval_service import retrieve_private_chunks


USER_ID = UUID("b8080645-6442-4990-896f-ff901c31705e")
REPOSITORY_ID = UUID("351e9692-2eb0-4690-8803-40813853e12a")

QUESTION = "How does repository ingestion download and process GitHub files?"


def retrieve_as_user(repository_id, user_id, query_embedding):
    """
    Run retrieval with the authenticated user's RLS context.
    The context and retrieval must share the same transaction.
    """
    with SessionLocal() as db:
        with db.begin():
            set_user_context(db, user_id)

            return retrieve_private_chunks(
                db=db,
                repository_id=repository_id,
                user_id=user_id,
                query_embedding=query_embedding,
                top_k=100,
            )


def main():
    print("Generating query embedding...")
    query_embedding = embed_query(QUESTION)

    # TEST 1: Own private overlay retrieval
    print("\nTEST 1: Own overlay retrieval")

    results = retrieve_as_user(
        REPOSITORY_ID,
        USER_ID,
        query_embedding,
    )

    assert results, "FAIL: No private overlay chunks were retrieved."

    print(f"Retrieved {len(results)} private chunks.")

    # TEST 2: Every result must be private overlay data
    print("\nTEST 2: Scope validation")

    assert all(
        result["scope"] == "overlay"
        for result in results
    ), "FAIL: A non-overlay result was returned."

    print("PASS: All results have scope='overlay'.")

    # TEST 3: Tombstoned file must never appear
    print("\nTEST 3: Tombstone exclusion")

    returned_paths = {
        result["path"]
        for result in results
    }

    assert "walkie-test.py" not in returned_paths, (
        "FAIL: Tombstoned file appeared in retrieval."
    )

    print("PASS: walkie-test.py was excluded.")

    # TEST 4: Different repository must return no results
    print("\nTEST 4: Repository isolation")

    unrelated_repository_id = uuid4()

    unrelated_results = retrieve_as_user(
        unrelated_repository_id,
        USER_ID,
        query_embedding,
    )

    assert not unrelated_results, (
        "FAIL: Results were returned for an unrelated repository."
    )

    print("PASS: No results from an unrelated repository.")

    print("\n========== PRIVATE RETRIEVAL REPORT ==========")

    print(f"Repository: {REPOSITORY_ID}")
    print(f"User: {USER_ID}")
    print(f"Retrieved chunks: {len(results)}")
    print(f"Retrieved files: {len(returned_paths)}")

    for path in sorted(returned_paths):
        print(f"- {path}")

    print("\nSUCCESS: All M7.4 tests passed!")


if __name__ == "__main__":
    main()
