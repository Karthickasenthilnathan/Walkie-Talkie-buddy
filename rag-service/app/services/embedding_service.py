
from __future__ import annotations

from functools import lru_cache

import numpy as np
from sentence_transformers import SentenceTransformer


MODEL_NAME = "nomic-ai/CodeRankEmbed"
EXPECTED_DIMENSION = 768

QUERY_PREFIX = (
    "Represent this query for searching relevant code: "
)
MODEL_REVISION = "3c4b60807d71f79b43f3c4363786d9493691f8b1"


@lru_cache(maxsize=1)
@lru_cache(maxsize=1)
def get_embedding_model() -> SentenceTransformer:
    """
    Load the exact registered CodeRankEmbed revision once per process.
    """

    model = SentenceTransformer(
        MODEL_NAME,
        revision=MODEL_REVISION,
        trust_remote_code=True,
        device="cpu",
    )

    actual_dimension = model.get_embedding_dimension()

    if actual_dimension != EXPECTED_DIMENSION:
        raise RuntimeError(
            f"Expected {EXPECTED_DIMENSION}-dimensional embeddings, "
            f"but model returned {actual_dimension}."
        )

    return model


def embed_code(code: str) -> list[float]:
    """
    Generate a normalized embedding for one code chunk.
    """

    if not code or not code.strip():
        raise ValueError("Cannot embed empty code.")

    model = get_embedding_model()

    embedding = model.encode(
        code,
        normalize_embeddings=True,
        convert_to_numpy=True,
        show_progress_bar=False,
    )

    return embedding.tolist()


def embed_code_batch(
    code_chunks: list[str],
    batch_size: int = 8,
) -> list[list[float]]:
    """
    Generate embeddings for multiple code chunks.
    """

    if not code_chunks:
        return []

    if any(not code or not code.strip() for code in code_chunks):
        raise ValueError("Code batch contains empty content.")

    model = get_embedding_model()

    embeddings = model.encode(
        code_chunks,
        batch_size=batch_size,
        normalize_embeddings=True,
        convert_to_numpy=True,
        show_progress_bar=False,
    )

    return embeddings.tolist()


def embed_query(query: str) -> list[float]:

    if not query or not query.strip():
        raise ValueError("Cannot embed an empty query.")

    model = get_embedding_model()

    prefixed_query = QUERY_PREFIX + query.strip()

    embedding = model.encode(
        prefixed_query,
        normalize_embeddings=True,
        convert_to_numpy=True,
        show_progress_bar=False,
    )

    return embedding.tolist()