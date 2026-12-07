
from uuid import UUID, uuid4

from app.core.database import SessionLocal, set_user_context
from app.services.retrieval_service import retrieve_private_keyword_chunks


USER_ID = UUID("b8080645-6442-4990-896f-ff901c31705e")

REPOSITORY_ID = UUID(
    "351e9692-2eb0-4690-8803-40813853e12a"
)

QUESTION = "repository"


def retrieve_as_user(repository_id, user_id, question):
    with SessionLocal() as db:
        with db.begin():
            set_user_context(db, user_id)

            return retrieve_private_keyword_chunks(
                db=db,
                repository_id=repository_id,
                user_id=user_id,
                query=question,
                top_k=100,
            )


def main():
    print("\n========== PRIVATE KEYWORD RETRIEVAL ==========")
    print("Question:", QUESTION)

    # Test 1: Retrieve own overlay
    results = retrieve_as_user(
        REPOSITORY_ID,
        USER_ID,
        QUESTION,
    )

    print("\nResults:", len(results))

    assert results, "No private keyword results returned!"

    print("PASS: Private keyword retrieval returned results.")

    # Test 2: Validate scope
    assert all(
        result["scope"] == "overlay"
        for result in results
    )

    print("PASS: All results belong to private overlay.")

    # Test 3: Validate tombstone exclusion
    returned_paths = {
        result["path"]
        for result in results
    }

    assert "walkie-test.py" not in returned_paths

    print("PASS: Tombstoned file excluded.")

    # Test 4: Repository isolation
    unrelated_repository_id = uuid4()

    unrelated_results = retrieve_as_user(
        unrelated_repository_id,
        USER_ID,
        QUESTION,
    )

    assert not unrelated_results

    print("PASS: Unrelated repository returned no results.")

    # Display sample results
    print("\n========== TOP RESULTS ==========")

    for result in results[:10]:
        print("\nFile:", result["path"])
        print("Lines:", result["start_line"], "-", result["end_line"])
        print("Score:", result["keyword_score"])
        print("Name:", result["name"])

    print("\nSUCCESS: All private keyword retrieval tests passed!")


if __name__ == "__main__":
    main()
