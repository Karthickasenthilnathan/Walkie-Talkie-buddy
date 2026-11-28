"""register the embedding model and create its HNSW index

Run this AFTER the embedding model is confirmed (doc: "exact model ID/revision to confirm").
The HNSW index is a PARTIAL index per model (WHERE embedding_model_id = <id>), so vectors from
different models/versions never share an index. The id comes from the identity column, so it is
read back after the INSERT instead of being hard-coded.

Revision ID: c3e8f0a15d42
Revises: a1c4d7e92b10
Create Date: 2026-11-25 17:30:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c3e8f0a15d42"
down_revision: Union[str, Sequence[str], None] = "a1c4d7e92b10"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# ---- TODO: confirm before running --------------------------------------------------------------
MODEL_NAME = "nomic-ai/CodeRankEmbed"                # confirmed from the test script
MODEL_REVISION = "3c4b60807d71f79b43f3c4363786d9493691f8b1"  # HF snapshot hash from the local cache of the tested model
EMBEDDING_VERSION = 1                                # bump when preprocessing changes
# Confirmed from the test script. TODO: add "max_seq_length" once you print model.max_seq_length.
PREPROCESSING = (
    '{"query_prefix": "Represent this query for searching relevant code: ",'
    ' "document_prefix": "",'
    ' "normalize_embeddings": true,'
    ' "trust_remote_code": true}'
)
DIMENSION = 768                                      # confirmed by the test (len(code_embeddings[0]) == 768)

# HNSW parameters (tune with real data; higher = better recall, slower build, more memory)
HNSW_M = 16
HNSW_EF_CONSTRUCTION = 64
# -----------------------------------------------------------------------------------------------


def upgrade() -> None:
    if MODEL_REVISION.startswith("TODO"):
        raise RuntimeError("Set MODEL_REVISION (and confirm the other constants) in this migration first.")

    bind = op.get_bind()
    model_id = bind.execute(
        sa.text(
            "INSERT INTO rag.embedding_models "
            "(name, revision, dimension, embedding_version, preprocessing, is_active) "
            "VALUES (:name, :rev, :dim, :ver, CAST(:pre AS jsonb), true) RETURNING id"
        ),
        {"name": MODEL_NAME, "rev": MODEL_REVISION, "dim": DIMENSION, "ver": EMBEDDING_VERSION, "pre": PREPROCESSING},
    ).scalar_one()

    # model_id is an int read back from the database, so formatting it into DDL is safe.
    op.execute(
        f"CREATE INDEX hnsw_chunk_emb_m{int(model_id)} ON rag.chunk_embeddings "
        f"USING hnsw (embedding vector_cosine_ops) "
        f"WITH (m = {int(HNSW_M)}, ef_construction = {int(HNSW_EF_CONSTRUCTION)}) "
        f"WHERE embedding_model_id = {int(model_id)}"
    )


def downgrade() -> None:
    bind = op.get_bind()
    model_id = bind.execute(
        sa.text("SELECT id FROM rag.embedding_models WHERE name = :n AND revision = :r AND embedding_version = :v"),
        {"n": MODEL_NAME, "r": MODEL_REVISION, "v": EMBEDDING_VERSION},
    ).scalar_one_or_none()
    if model_id is None:
        return
    op.execute(f"DROP INDEX IF EXISTS rag.hnsw_chunk_emb_m{int(model_id)}")
    # Fails (on purpose) if vectors for this model still exist: delete them first if you really mean it.
    op.execute(sa.text("DELETE FROM rag.embedding_models WHERE id = :id").bindparams(id=model_id))
