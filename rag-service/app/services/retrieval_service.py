
import re
from uuid import UUID

import numpy as np
from sqlalchemy import func, literal, select
from sqlalchemy.orm import Session

from app.models.chunk import Chunk, ChunkEmbedding
from app.models.embedding import EmbeddingModel
from app.models.file import File, FileVersion


# ============================================================
# EMBEDDING MODEL CONFIGURATION
# ============================================================

EXPECTED_MODEL_NAME = "nomic-ai/CodeRankEmbed"
EXPECTED_MODEL_REVISION = "3c4b60807d71f79b43f3c4363786d9493691f8b1"
EXPECTED_MODEL_VERSION = 1
EXPECTED_DIMENSION = 768


# ============================================================
# KEYWORD RETRIEVAL CONFIGURATION
# ============================================================

KEYWORD_EXPANSIONS = {
    "authentication": ["auth", "jwt", "token", "session", "oauth"],
    "authenticate": ["auth", "jwt", "token", "session", "oauth"],
    "authorization": ["permission", "role", "access"],
    "repository": ["repo"],
}

KEYWORD_STOP_WORDS = {
    "where", "what", "when", "who", "why", "how",
    "is", "are", "was", "were", "the", "a", "an",
    "in", "on", "at", "of", "to", "for", "and",
    "does", "do", "did", "handled", "implemented",
    "located", "work", "works",
    "user",
}

PRIMARY_WEIGHT = 3.0
EXPANSION_WEIGHT = 0.5


# ============================================================
# KEYWORD QUERY PREPROCESSING
# ============================================================

def preprocess_keyword_query(
    query: str,
) -> tuple[list[str], list[str]]:
    """
    Extract meaningful primary terms and related expansion terms.

    Example:
        Input:
            Where is user authentication handled?

        Output:
            (
                ["authentication"],
                ["auth", "jwt", "token", "session", "oauth"]
            )
    """

    if not isinstance(query, str) or not query.strip():
        raise ValueError("query must be a non-empty string")

    tokens = re.findall(r"[a-zA-Z0-9_]+", query.lower())

    primary_terms = [
        token
        for token in tokens
        if token not in KEYWORD_STOP_WORDS
    ]

    expansion_terms = []

    for term in primary_terms:
        for expanded in KEYWORD_EXPANSIONS.get(term, []):
            if (
                expanded not in primary_terms
                and expanded not in expansion_terms
            ):
                expansion_terms.append(expanded)

    return primary_terms, expansion_terms


# ============================================================
# SHARED VECTOR RETRIEVAL
# ============================================================



def retrieve_shared_chunks(
    db: Session,
    repository_id: UUID,
    query_embedding: list[float],
    top_k: int = 20,
) -> list[dict]:
    """
    Retrieve relevant chunks from the shared committed-code index.
    """

    if (
        not isinstance(top_k, int)
        or isinstance(top_k, bool)
        or not 1 <= top_k <= 100
    ):
        raise ValueError("top_k must be an integer between 1 and 100")

    if len(query_embedding) != EXPECTED_DIMENSION:
        raise ValueError(
            f"Expected {EXPECTED_DIMENSION} dimensions, "
            f"received {len(query_embedding)}"
        )

    if not np.isfinite(query_embedding).all():
        raise ValueError("Query embedding contains non-finite values")

    model = db.scalar(
        select(EmbeddingModel).where(
            EmbeddingModel.is_active.is_(True)
        )
    )

    if model is None:
        raise RuntimeError("No active embedding model found")

    if (
        model.name != EXPECTED_MODEL_NAME
        or model.revision != EXPECTED_MODEL_REVISION
        or model.embedding_version != EXPECTED_MODEL_VERSION
        or model.dimension != EXPECTED_DIMENSION
    ):
        raise RuntimeError(
            "Active embedding model configuration mismatch"
        )

    distance = ChunkEmbedding.embedding.cosine_distance(
        query_embedding
    )

    statement = (
        select(
            Chunk.id.label("chunk_id"),
            FileVersion.id.label("file_version_id"),
            Chunk.content.label("content"),
            Chunk.name.label("name"),
            Chunk.qualified_name.label("qualified_name"),
            Chunk.chunk_type.label("chunk_type"),
            Chunk.language.label("language"),
            Chunk.start_line.label("start_line"),
            Chunk.end_line.label("end_line"),
            File.path.label("path"),
            FileVersion.commit_sha.label("commit_sha"),
            distance.label("distance"),
        )
        .join(
            Chunk,
            Chunk.id == ChunkEmbedding.chunk_id,
        )
        .join(
            FileVersion,
            FileVersion.id == Chunk.file_version_id,
        )
        .join(
            File,
            File.id == FileVersion.file_id,
        )
        .where(
            # Shared embedding isolation
            ChunkEmbedding.repository_id == repository_id,
            ChunkEmbedding.overlay_owner_id.is_(None),
            ChunkEmbedding.embedding_model_id == model.id,

            # Shared chunk isolation
            Chunk.repository_id == repository_id,
            Chunk.overlay_owner_id.is_(None),

            # Shared file version isolation
            FileVersion.repository_id == repository_id,
            FileVersion.overlay_owner_id.is_(None),
            FileVersion.status == "indexed",
            FileVersion.embedding_model_id == model.id,

            # Shared file isolation
            File.repository_id == repository_id,
            File.overlay_owner_id.is_(None),
            File.is_tombstone.is_(False),
            File.active_version_id == FileVersion.id,
        )
        .order_by(distance.asc())
        .limit(top_k)
    )

    rows = db.execute(statement).mappings().all()

    results = []

    for rank, row in enumerate(rows, start=1):
        results.append({
            "chunk_id": row["chunk_id"],
            "file_version_id": row["file_version_id"],
            "path": row["path"],
            "content": row["content"],
            "name": row["name"],
            "qualified_name": row["qualified_name"],
            "chunk_type": row["chunk_type"],
            "language": row["language"],
            "start_line": row["start_line"],
            "end_line": row["end_line"],
            "commit_sha": row["commit_sha"],
            "distance": float(row["distance"]),
            "vector_rank": rank,
            "scope": "shared",
        })

    return results


# ============================================================
# SHARED KEYWORD RETRIEVAL
# ============================================================

def retrieve_shared_keyword_chunks(
    db: Session,
    repository_id: UUID,
    query: str,
    top_k: int = 20,
) -> list[dict]:
    """
    Retrieve shared committed-code chunks using PostgreSQL
    full-text search with weighted primary and expansion terms.
    """

    if (
        not isinstance(top_k, int)
        or isinstance(top_k, bool)
        or not 1 <= top_k <= 100
    ):
        raise ValueError("top_k must be an integer between 1 and 100")

    if not isinstance(query, str) or not query.strip():
        raise ValueError("query must be a non-empty string")

    primary_terms, expansion_terms = preprocess_keyword_query(query)

    if not primary_terms:
        return []

    primary_query = func.plainto_tsquery(
        "simple",
        " ".join(primary_terms),
    )

    primary_score = func.ts_rank_cd(
        Chunk.tsv,
        primary_query,
    )

    if expansion_terms:
        expansion_query = func.to_tsquery(
            "simple",
            " | ".join(expansion_terms),
        )

        expansion_score = func.ts_rank_cd(
            Chunk.tsv,
            expansion_query,
        )

        match_condition = (
            Chunk.tsv.op("@@")(primary_query)
            | Chunk.tsv.op("@@")(expansion_query)
        )
    else:
        expansion_score = literal(0.0)
        match_condition = Chunk.tsv.op("@@")(primary_query)

    weighted_score = (
        PRIMARY_WEIGHT * primary_score
        + EXPANSION_WEIGHT * expansion_score
    )

    statement = (
        select(
            Chunk.id.label("chunk_id"),
            FileVersion.id.label("file_version_id"),
            File.path.label("path"),
            Chunk.content.label("content"),
            Chunk.name.label("name"),
            Chunk.qualified_name.label("qualified_name"),
            Chunk.chunk_type.label("chunk_type"),
            Chunk.language.label("language"),
            Chunk.start_line.label("start_line"),
            Chunk.end_line.label("end_line"),
            FileVersion.commit_sha.label("commit_sha"),
            primary_score.label("primary_score"),
            expansion_score.label("expansion_score"),
            weighted_score.label("keyword_score"),
        )
        .join(
            FileVersion,
            FileVersion.id == Chunk.file_version_id,
        )
        .join(
            File,
            File.id == FileVersion.file_id,
        )
        .where(
            Chunk.repository_id == repository_id,
            Chunk.overlay_owner_id.is_(None),

            FileVersion.repository_id == repository_id,
            FileVersion.overlay_owner_id.is_(None),
            FileVersion.status == "indexed",

            File.repository_id == repository_id,
            File.overlay_owner_id.is_(None),
            File.active_version_id == FileVersion.id,
            File.is_tombstone.is_(False),

            match_condition,
        )
        .order_by(
            weighted_score.desc(),
            Chunk.id.asc(),
        )
        .limit(top_k)
    )

    rows = db.execute(statement).mappings().all()

    results = []

    for rank, row in enumerate(rows, start=1):
        results.append({
            "chunk_id": row["chunk_id"],
            "file_version_id": row["file_version_id"],
            "path": row["path"],
            "content": row["content"],
            "name": row["name"],
            "qualified_name": row["qualified_name"],
            "chunk_type": row["chunk_type"],
            "language": row["language"],
            "start_line": row["start_line"],
            "end_line": row["end_line"],
            "commit_sha": row["commit_sha"],
            "primary_score": float(row["primary_score"]),
            "expansion_score": float(row["expansion_score"]),
            "keyword_score": float(row["keyword_score"]),
            "keyword_rank": rank,
            "scope": "shared",
        })

    return results

def retrieve_private_keyword_chunks(
    db: Session,
    repository_id: UUID,
    user_id: UUID,
    query: str,
    top_k: int = 20,
) -> list[dict]:
    """
    Retrieve relevant chunks from the authenticated user's private
    overlay using weighted PostgreSQL full-text search.

    Only retrieves:
    - The requested repository
    - The current user's private overlay
    - Active, successfully indexed file versions
    - Non-tombstoned files
    """

    # 1. Validate inputs
    if (
        not isinstance(top_k, int)
        or isinstance(top_k, bool)
        or not 1 <= top_k <= 100
    ):
        raise ValueError("top_k must be an integer between 1 and 100")

    if not isinstance(query, str) or not query.strip():
        raise ValueError("query must be a non-empty string")

    # 2. Preprocess query
    primary_terms, expansion_terms = preprocess_keyword_query(query)

    if not primary_terms:
        return []

    primary_query = func.plainto_tsquery(
        "simple",
        " ".join(primary_terms),
    )

    primary_score = func.ts_rank_cd(
        Chunk.tsv,
        primary_query,
    )

    # 3. Build weighted search query
    if expansion_terms:
        expansion_query = func.to_tsquery(
            "simple",
            " | ".join(expansion_terms),
        )

        expansion_score = func.ts_rank_cd(
            Chunk.tsv,
            expansion_query,
        )

        match_condition = (
            Chunk.tsv.op("@@")(primary_query)
            | Chunk.tsv.op("@@")(expansion_query)
        )
    else:
        expansion_score = literal(0.0)
        match_condition = Chunk.tsv.op("@@")(primary_query)

    weighted_score = (
        PRIMARY_WEIGHT * primary_score
        + EXPANSION_WEIGHT * expansion_score
    )

    # 4. Build private retrieval query
    statement = (
        select(
            Chunk.id.label("chunk_id"),
            FileVersion.id.label("file_version_id"),
            File.path.label("path"),
            Chunk.content.label("content"),
            Chunk.name.label("name"),
            Chunk.qualified_name.label("qualified_name"),
            Chunk.chunk_type.label("chunk_type"),
            Chunk.language.label("language"),
            Chunk.start_line.label("start_line"),
            Chunk.end_line.label("end_line"),
            FileVersion.commit_sha.label("commit_sha"),
            primary_score.label("primary_score"),
            expansion_score.label("expansion_score"),
            weighted_score.label("keyword_score"),
        )
        .join(
            FileVersion,
            FileVersion.id == Chunk.file_version_id,
        )
        .join(
            File,
            File.id == FileVersion.file_id,
        )
        .where(
            # Chunk isolation
            Chunk.repository_id == repository_id,
            Chunk.overlay_owner_id == user_id,

            # File version isolation
            FileVersion.repository_id == repository_id,
            FileVersion.overlay_owner_id == user_id,
            FileVersion.status == "indexed",

            # File isolation
            File.repository_id == repository_id,
            File.overlay_owner_id == user_id,
            File.is_tombstone.is_(False),
            File.active_version_id == FileVersion.id,

            # Full-text match
            match_condition,
        )
        .order_by(
            weighted_score.desc(),
            Chunk.id.asc(),
        )
        .limit(top_k)
    )

    # 5. Execute query
    rows = db.execute(statement).mappings().all()

    # 6. Format results
    results = []

    for rank, row in enumerate(rows, start=1):
        results.append({
            "chunk_id": row["chunk_id"],
            "file_version_id": row["file_version_id"],
            "path": row["path"],
            "content": row["content"],
            "name": row["name"],
            "qualified_name": row["qualified_name"],
            "chunk_type": row["chunk_type"],
            "language": row["language"],
            "start_line": row["start_line"],
            "end_line": row["end_line"],
            "commit_sha": row["commit_sha"],
            "primary_score": float(row["primary_score"]),
            "expansion_score": float(row["expansion_score"]),
            "keyword_score": float(row["keyword_score"]),
            "keyword_rank": rank,
            "scope": "overlay",
        })

    return results



# ============================================================
# PRIVATE VECTOR RETRIEVAL
# ============================================================

def retrieve_private_chunks(
    db: Session,
    repository_id: UUID,
    user_id: UUID,
    query_embedding: list[float],
    top_k: int = 20,
) -> list[dict]:
    """
    Retrieve relevant chunks from the current user's private overlay.
    """

    if (
        not isinstance(top_k, int)
        or isinstance(top_k, bool)
        or not 1 <= top_k <= 100
    ):
        raise ValueError("top_k must be an integer between 1 and 100")

    if len(query_embedding) != EXPECTED_DIMENSION:
        raise ValueError(
            f"Expected {EXPECTED_DIMENSION} dimensions, "
            f"received {len(query_embedding)}"
        )

    if not np.isfinite(query_embedding).all():
        raise ValueError("Query embedding contains non-finite values")

    model = db.scalar(
        select(EmbeddingModel).where(
            EmbeddingModel.is_active.is_(True)
        )
    )

    if model is None:
        raise RuntimeError("No active embedding model found")

    if (
        model.name != EXPECTED_MODEL_NAME
        or model.revision != EXPECTED_MODEL_REVISION
        or model.embedding_version != EXPECTED_MODEL_VERSION
        or model.dimension != EXPECTED_DIMENSION
    ):
        raise RuntimeError(
            "Active embedding model configuration mismatch"
        )

    distance = ChunkEmbedding.embedding.cosine_distance(
        query_embedding
    )

    statement = (
        select(
            Chunk.id.label("chunk_id"),
            FileVersion.id.label("file_version_id"),
            Chunk.content.label("content"),
            Chunk.name.label("name"),
            Chunk.qualified_name.label("qualified_name"),
            Chunk.chunk_type.label("chunk_type"),
            Chunk.language.label("language"),
            Chunk.start_line.label("start_line"),
            Chunk.end_line.label("end_line"),
            File.path.label("path"),
            FileVersion.commit_sha.label("commit_sha"),
            distance.label("distance"),
        )
        .join(
            Chunk,
            Chunk.id == ChunkEmbedding.chunk_id,
        )
        .join(
            FileVersion,
            FileVersion.id == Chunk.file_version_id,
        )
        .join(
            File,
            File.id == FileVersion.file_id,
        )
        .where(
            ChunkEmbedding.repository_id == repository_id,
            ChunkEmbedding.overlay_owner_id == user_id,
            ChunkEmbedding.embedding_model_id == model.id,

            Chunk.repository_id == repository_id,
            Chunk.overlay_owner_id == user_id,

            FileVersion.repository_id == repository_id,
            FileVersion.overlay_owner_id == user_id,
            FileVersion.status == "indexed",
            FileVersion.embedding_model_id == model.id,

            File.repository_id == repository_id,
            File.overlay_owner_id == user_id,
            File.is_tombstone.is_(False),
            File.active_version_id == FileVersion.id,
        )
        .order_by(distance.asc())
        .limit(top_k)
    )

    rows = db.execute(statement).mappings().all()

    results = []

    for rank, row in enumerate(rows, start=1):
        results.append({
            "chunk_id": row["chunk_id"],
            "file_version_id": row["file_version_id"],
            "path": row["path"],
            "content": row["content"],
            "name": row["name"],
            "qualified_name": row["qualified_name"],
            "chunk_type": row["chunk_type"],
            "language": row["language"],
            "start_line": row["start_line"],
            "end_line": row["end_line"],
            "commit_sha": row["commit_sha"],
            "distance": float(row["distance"]),
            "vector_rank": rank,
            "scope": "overlay",
        })

    return results


# ============================================================
# OVERLAY RESOLUTION
# ============================================================



def resolve_overlay_results(
    db: Session,
    repository_id: UUID,
    user_id: UUID,
    shared_results: list[dict],
    private_results: list[dict],
) -> list[dict]:
    """
    Resolve shared and private results for the current user.

    Remove shadowed shared paths, exclude tombstones, and
    recalculate ranks after combining the surviving results.
    """

    overlay_rows = db.execute(
        select(
            File.path,
            File.is_tombstone,
        ).where(
            File.repository_id == repository_id,
            File.overlay_owner_id == user_id,
        )
    ).all()

    overlay_paths = {row.path for row in overlay_rows}

    tombstone_paths = {
        row.path
        for row in overlay_rows
        if row.is_tombstone
    }

    resolved = [
        result
        for result in shared_results
        if result["path"] not in overlay_paths
    ]

    resolved.extend(
        result
        for result in private_results
        if (
            result["path"] in overlay_paths
            and result["path"] not in tombstone_paths
        )
    )

    if not resolved:
        return []

    # Vector results have distance; keyword results have keyword_score.
    if all("distance" in result for result in resolved):
        resolved.sort(
            key=lambda result: (
                result["distance"],
                str(result["chunk_id"]),
            )
        )
        rank_key = "vector_rank"

    elif all("keyword_score" in result for result in resolved):
        resolved.sort(
            key=lambda result: (
                -result["keyword_score"],
                str(result["chunk_id"]),
            )
        )
        rank_key = "keyword_rank"

    else:
        raise ValueError("Mixed or unknown retrieval result types")

    for rank, result in enumerate(resolved, start=1):
        result[rank_key] = rank

    return resolved



def rrf_fusion(
    vector_results: list[dict],
    keyword_results: list[dict],
    k: int = 60,
    top_k: int = 20,
) -> list[dict]:
    """
    Combine vector and keyword rankings using
    Reciprocal Rank Fusion (RRF).
    """

    if (
        not isinstance(k, int)
        or isinstance(k, bool)
        or k < 1
    ):
        raise ValueError("k must be a positive integer")

    if (
        not isinstance(top_k, int)
        or isinstance(top_k, bool)
        or not 1 <= top_k <= 100
    ):
        raise ValueError("top_k must be between 1 and 100")

    if not isinstance(vector_results, list):
        raise ValueError("vector_results must be a list")

    if not isinstance(keyword_results, list):
        raise ValueError("keyword_results must be a list")

    fused = {}

    def process_ranking(results, rank_key):
        seen_in_ranking = set()

        for result in results:
            chunk_id = result.get("chunk_id")

            if chunk_id is None:
                raise ValueError("Every result must have chunk_id")

            # A chunk should contribute only once
            # per ranking.
            if chunk_id in seen_in_ranking:
                continue

            seen_in_ranking.add(chunk_id)

            rank = result.get(rank_key)

            if (
                not isinstance(rank, int)
                or isinstance(rank, bool)
                or rank < 1
            ):
                raise ValueError(
                    f"Invalid {rank_key} for chunk {chunk_id}"
                )

            if chunk_id not in fused:
                fused[chunk_id] = {
                    **result,
                    "vector_rank": None,
                    "keyword_rank": None,
                    "rrf_score": 0.0,
                }

            fused[chunk_id][rank_key] = rank

            fused[chunk_id]["rrf_score"] += (
                1.0 / (k + rank)
            )

    process_ranking(vector_results, "vector_rank")
    process_ranking(keyword_results, "keyword_rank")

    ranked_results = sorted(
        fused.values(),
        key=lambda result: (
            -result["rrf_score"],
            str(result["chunk_id"]),
        ),
    )

    return ranked_results[:top_k]
