
from uuid import UUID

from app.core.database import SessionLocal
from app.services.retrieval_service import (
    retrieve_shared_keyword_chunks,
)

REPOSITORY_ID = UUID(
    "351e9692-2eb0-4690-8803-40813853e12a"
)

QUESTION = "Where is user authentication handled?"


def main():
    with SessionLocal() as db:
        with db.begin():
            results = retrieve_shared_keyword_chunks(
                db=db,
                repository_id=REPOSITORY_ID,
                query=QUESTION,
                top_k=20,
            )

    print("\n========== SHARED KEYWORD RETRIEVAL ==========")
    print(f"Question: {QUESTION}")
    print(f"Results: {len(results)}")

    for result in results[:10]:
        print(
            f"\nRank: {result['keyword_rank']}"
            f"\nFile: {result['path']}"
            f"\nLines: {result['start_line']}-{result['end_line']}"
            f"\nScore: {result['keyword_score']}"
            f"\nName: {result['qualified_name']}"
        )

    assert all(r["scope"] == "shared" for r in results)
    assert all("keyword_rank" in r for r in results)
    assert all(r["keyword_score"] >= 0 for r in results)

    print("\nSUCCESS: Shared keyword retrieval passed!")


if __name__ == "__main__":
    main()
