import numpy as np

from app.services.embedding_service import (
    embed_query,
    EXPECTED_DIMENSION,
)


def test_query_embedding():

    query = "Where is user authentication handled?"

    embedding = embed_query(query)

    vector = np.array(embedding)

    print("\n========== QUERY EMBEDDING TEST ==========")

    print("Query:", query)
    print("Vector dimensions:", len(embedding))
    print("Vector norm:", np.linalg.norm(vector))
    print("First 5 values:", embedding[:5])

    assert len(embedding) == EXPECTED_DIMENSION

    assert np.isclose(
        np.linalg.norm(vector),
        1.0,
        atol=1e-5
    )

    assert np.all(np.isfinite(vector))

    print("\nSUCCESS: Query embedding generated correctly!")


if __name__ == "__main__":
    test_query_embedding()