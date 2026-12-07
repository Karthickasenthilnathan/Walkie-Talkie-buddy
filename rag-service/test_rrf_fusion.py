
from app.services.retrieval_service import rrf_fusion


def main():
    vector_results = [
        {
            "chunk_id": "chunk_A",
            "path": "auth.py",
            "vector_rank": 1,
            "scope": "shared",
        },
        {
            "chunk_id": "chunk_B",
            "path": "security.py",
            "vector_rank": 2,
            "scope": "overlay",
        },
        {
            "chunk_id": "chunk_C",
            "path": "login.py",
            "vector_rank": 3,
            "scope": "shared",
        },
    ]

    keyword_results = [
        {
            "chunk_id": "chunk_B",
            "path": "security.py",
            "keyword_rank": 1,
            "scope": "overlay",
        },
        {
            "chunk_id": "chunk_D",
            "path": "token.py",
            "keyword_rank": 2,
            "scope": "shared",
        },
        {
            "chunk_id": "chunk_A",
            "path": "auth.py",
            "keyword_rank": 3,
            "scope": "shared",
        },
    ]

    print("\n========== RRF FUSION TEST ==========")

    results = rrf_fusion(
        vector_results=vector_results,
        keyword_results=keyword_results,
        k=60,
        top_k=20,
    )

    assert len(results) == 4

    # B appears near the top in both rankings.
    assert results[0]["chunk_id"] == "chunk_B"

    # A also appears in both rankings.
    assert results[1]["chunk_id"] == "chunk_A"

    # Ensure each chunk appears only once.
    chunk_ids = [result["chunk_id"] for result in results]
    assert len(chunk_ids) == len(set(chunk_ids))

    # Ensure ranking metadata is retained.
    chunk_b = next(
        result for result in results
        if result["chunk_id"] == "chunk_B"
    )

    assert chunk_b["vector_rank"] == 2
    assert chunk_b["keyword_rank"] == 1

    expected_score = (1 / 62) + (1 / 61)

    assert abs(
        chunk_b["rrf_score"] - expected_score
    ) < 1e-10

    print("PASS: Results from both rankings were combined.")
    print("PASS: Duplicate chunks were merged.")
    print("PASS: Combined ranks were retained.")
    print("PASS: RRF scores were calculated correctly.")
    print("PASS: Results are sorted by RRF score.")

    print("\n========== FINAL RANKING ==========")

    for rank, result in enumerate(results, start=1):
        print(
            f"Rank {rank}: {result['chunk_id']} | "
            f"Score: {result['rrf_score']:.6f} | "
            f"Vector: {result['vector_rank']} | "
            f"Keyword: {result['keyword_rank']}"
        )

    print("\nSUCCESS: All RRF tests passed!")


if __name__ == "__main__":
    main()
