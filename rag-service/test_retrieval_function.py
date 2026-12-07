
from uuid import UUID

from app.core.database import SessionLocal, set_user_context
from app.services.embedding_service import embed_query
from app.services.retrieval_service import (
    retrieve_shared_chunks,
    retrieve_private_chunks,
    retrieve_shared_keyword_chunks,
    retrieve_private_keyword_chunks,
    resolve_overlay_results,
    rrf_fusion,
)


USER_ID = UUID("b8080645-6442-4990-896f-ff901c31705e")

REPOSITORY_ID = UUID(
    "351e9692-2eb0-4690-8803-40813853e12a"
)

QUESTION = "repository"

CANDIDATE_LIMIT = 50
FINAL_TOP_K = 20


def run_pipeline():

    query_embedding = embed_query(QUESTION)

    with SessionLocal() as db:
        with db.begin():

            # Establish RLS context for every query below.
            set_user_context(db, USER_ID)

            # 1. Shared vector retrieval
            shared_vector = retrieve_shared_chunks(
                db=db,
                repository_id=REPOSITORY_ID,
                query_embedding=query_embedding,
                top_k=CANDIDATE_LIMIT,
            )

            # 2. Private vector retrieval
            private_vector = retrieve_private_chunks(
                db=db,
                repository_id=REPOSITORY_ID,
                user_id=USER_ID,
                query_embedding=query_embedding,
                top_k=CANDIDATE_LIMIT,
            )

            # 3. Shared keyword retrieval
            shared_keyword = retrieve_shared_keyword_chunks(
                db=db,
                repository_id=REPOSITORY_ID,
                query=QUESTION,
                top_k=CANDIDATE_LIMIT,
            )

            # 4. Private keyword retrieval
            private_keyword = retrieve_private_keyword_chunks(
                db=db,
                repository_id=REPOSITORY_ID,
                user_id=USER_ID,
                query=QUESTION,
                top_k=CANDIDATE_LIMIT,
            )

            # 5. Resolve overlays independently
            resolved_vector = resolve_overlay_results(
                db=db,
                repository_id=REPOSITORY_ID,
                user_id=USER_ID,
                shared_results=shared_vector,
                private_results=private_vector,
            )

            resolved_keyword = resolve_overlay_results(
                db=db,
                repository_id=REPOSITORY_ID,
                user_id=USER_ID,
                shared_results=shared_keyword,
                private_results=private_keyword,
            )

            # 6. Fuse resolved rankings
            final_results = rrf_fusion(
                vector_results=resolved_vector,
                keyword_results=resolved_keyword,
                k=60,
                top_k=FINAL_TOP_K,
            )

            # Copy summary data before transaction closes.
            return {
                "shared_vector": shared_vector,
                "private_vector": private_vector,
                "shared_keyword": shared_keyword,
                "private_keyword": private_keyword,
                "resolved_vector": resolved_vector,
                "resolved_keyword": resolved_keyword,
                "final_results": final_results,
            }
        print("\n========== RRF RESULT STRUCTURE ==========")

        if final_results:
            print("Fields:", list(final_results[0].keys()))

        for key, value in final_results[0].items():
            if key in ("content", "search_text"):
                print(f"{key}: {str(value)[:200]}...")
            else:
                print(f"{key}: {value}")
        else:
            print("No results")


def main():

    print("\n========== FULL RETRIEVAL PIPELINE ==========")
    print("Question:", QUESTION)

    data = run_pipeline()

    # 1. Verify all four retrieval methods ran.
    print("\n========== CANDIDATE COUNTS ==========")

    for key in (
        "shared_vector",
        "private_vector",
        "shared_keyword",
        "private_keyword",
    ):
        print(f"{key}: {len(data[key])}")

    assert data["shared_vector"]
    assert data["private_vector"]
    assert data["shared_keyword"]
    assert data["private_keyword"]

    print("PASS: All four retrieval methods returned results.")

    # 2. Verify overlay resolution.
    for key in ("resolved_vector", "resolved_keyword"):
        results = data[key]

        assert all(
            result["scope"] in ("shared", "overlay")
            for result in results
        )

        print(
            f"PASS: {key} contains valid resolved scopes."
        )

    # 3. Verify tombstones and shadowing.
    tombstone_path = "walkie-test.py"

    for key in ("resolved_vector", "resolved_keyword"):
        assert all(
            result["path"] != tombstone_path
            for result in data[key]
        )

    print("PASS: Tombstoned file excluded.")

    # For any overlay path returned, shared results for
    # that same path must not appear.
    for key in ("resolved_vector", "resolved_keyword"):
        results = data[key]

        overlay_paths = {
            result["path"]
            for result in results
            if result["scope"] == "overlay"
        }

        assert not any(
            result["scope"] == "shared"
            and result["path"] in overlay_paths
            for result in results
        )

    print("PASS: Returned overlay paths do not have shared duplicates.")

    # 4. Verify RRF output.
    final_results = data["final_results"]

    assert final_results
    assert len(final_results) <= FINAL_TOP_K

    chunk_ids = [
        result["chunk_id"]
        for result in final_results
    ]

    assert len(chunk_ids) == len(set(chunk_ids))

    assert all(
        "rrf_score" in result
        for result in final_results
    )

    print("PASS: RRF returned unique, scored results.")

    # 5. Print final ranking.
    print("\n========== FINAL RANKING ==========")

    for rank, result in enumerate(final_results, start=1):
        print(f"\nRank: {rank}")
        print("File:", result["path"])
        print("Lines:", result["start_line"], "-", result["end_line"])
        print("Scope:", result["scope"])
        print("RRF score:", round(result["rrf_score"], 6))
        print("Vector rank:", result.get("vector_rank"))
        print("Keyword rank:", result.get("keyword_rank"))
        print("Name:", result["name"])

    print("\nSUCCESS: Full retrieval pipeline passed!")


if __name__ == "__main__":
    main()
