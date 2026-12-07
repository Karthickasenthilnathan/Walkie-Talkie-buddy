
import os
from uuid import UUID

from app.core.database import SessionLocal, set_user_context
from app.services.embedding_service import embed_query
from app.services.retrieval_service import retrieve_shared_chunks


USER_ID = UUID(os.environ["TEST_USER_ID"])
REPOSITORY_ID = UUID(os.environ["TEST_REPOSITORY_ID"])

QUESTION = "Where is user authentication handled?"


def test_shared_retrieval():
    # 1. Generate query embedding
    query_embedding = embed_query(QUESTION)

    # Convert NumPy array to a regular Python list

    db = SessionLocal()

    try:
        # 2. Establish RLS context and retrieve
        #    within the SAME transaction
        with db.begin():
            set_user_context(db, USER_ID)

            results = retrieve_shared_chunks(
                db=db,
                repository_id=REPOSITORY_ID,
                query_embedding=query_embedding,
                top_k=20,
            )

            # 3. Validate results
            print("\n========== SHARED RETRIEVAL TEST ==========")
            print(f"Question: {QUESTION}")
            print(f"Results found: {len(results)}")

            for result in results:
                print("\n--------------------------------")
                print(f"Path: {result['path']}")
                print(f"Lines: {result['start_line']}-{result['end_line']}")
                print(f"Name: {result['qualified_name']}")
                print(f"Distance: {result['distance']}")
                print(f"Scope: {result['scope']}")
                print(f"Content:\n{result['content'][:500]}")

            assert all(
                result["scope"] == "shared"
                for result in results
            )

            assert all(
                result["path"]
                and result["start_line"] is not None
                and result["end_line"] is not None
                for result in results
            )

            assert all(
                result["distance"] >= 0
                for result in results
            )

            print("\nSUCCESS: Shared retrieval test passed!")

    finally:
        db.close()


if __name__ == "__main__":
    test_shared_retrieval()
