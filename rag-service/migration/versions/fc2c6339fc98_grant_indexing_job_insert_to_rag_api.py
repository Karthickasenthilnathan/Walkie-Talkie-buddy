"""Grant indexing job insert to rag_api."""

from alembic import op

revision = "fc2c6339fc98"
down_revision = "3b4ac927617a"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        GRANT INSERT ON rag.indexing_jobs TO rag_api;
    """)


def downgrade():
    op.execute("""
        REVOKE INSERT ON rag.indexing_jobs FROM rag_api;
    """)