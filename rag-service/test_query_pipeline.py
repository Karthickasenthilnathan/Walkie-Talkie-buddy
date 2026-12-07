
from unittest.mock import patch
from uuid import UUID

from app.core.database import SessionLocal, set_user_context
from app.services.query_service import prepare_repository_query


USER_ID = UUID("b8080645-6442-4990-896f-ff901c31705e")

REPOSITORY_ID = UUID(
    "351e9692-2eb0-4690-8803-40813853e12a"
)

QUESTION = "repository"

CANDIDATE_K = 50
FINAL_TOP_K = 20


def main():
    print("\n========== QUERY PIPELINE INTEGRATION TEST ==========")

    # A deterministic, normalized 768-dimensional test embedding.
    # This avoids loading CodeRankEmbed during this test.
    mock_embedding = [1.0] + [0.0] * 767

    with patch(
        "app.services.query_service.embed_query",
        return_value=mock_embedding,
    ) as mocked_embed:

        with SessionLocal() as db:
            with db.begin():

                # Establish RLS context in this transaction.
                set_user_context(db, USER_ID)

                result = prepare_repository_query(
                    db=db,
                    repository_id=REPOSITORY_ID,
                    user_id=USER_ID,
                    question=QUESTION,
                    candidate_k=CANDIDATE_K,
                    top_k=FINAL_TOP_K,
                    max_context_tokens=10_000,
                )

        mocked_embed.assert_called_once_with(QUESTION)

    # 1. Verify retrieval counts.
    print("\n========== RETRIEVAL COUNTS ==========")

    counts = result["retrieval_counts"]

    for name, count in counts.items():
        print(f"{name}: {count}")

    for name in (
        "shared_vector",
        "private_vector",
        "shared_keyword",
        "private_keyword",
    ):
        assert counts[name] > 0, f"{name} returned no results"

    print("PASS: All four retrieval methods returned results.")

    # 2. Verify overlay resolution.
    assert counts["resolved_vector"] > 0
    assert counts["resolved_keyword"] > 0

    print("PASS: Vector and keyword overlay resolution completed.")

    # 3. Verify RRF produced results.
    assert counts["fused"] > 0
    assert counts["fused"] <= FINAL_TOP_K

    print("PASS: RRF fusion completed.")

    # 4. Verify context construction.
    assert result["context"].strip()
    assert result["included_chunks"] > 0
    assert result["estimated_tokens"] <= 10_000

    print("PASS: Context builder produced bounded context.")

    # 5. Verify source metadata.
    assert result["sources"]

    for source in result["sources"]:
        assert source["source_id"]
        assert source["path"]
        assert source["start_line"] is not None
        assert source["end_line"] is not None
        assert source["scope"] in ("shared", "overlay")

    print("PASS: Source metadata is valid.")

    # 6. Verify prompt construction.
    assert QUESTION in result["prompt"]
    assert result["context"] in result["prompt"]

    print("PASS: Repository-aware prompt constructed.")

    print("\n========== FINAL SUMMARY ==========")
    print("Included chunks:", result["included_chunks"])
    print("Estimated context tokens:", result["estimated_tokens"])
    print("Sources:", len(result["sources"]))

    print("\nSUCCESS: Full query pipeline integration passed!")


if __name__ == "__main__":
    main()
