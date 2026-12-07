from alembic import op

revision = "YOUR_GENERATED_REVISION"
down_revision = "3b4ac927617a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        GRANT INSERT ON rag.repository_members TO rag_api;
    """)

    op.execute("""
        CREATE POLICY api_insert ON rag.repository_members
        FOR INSERT TO rag_api
        WITH CHECK (
            user_id = rag.current_user_id()
            AND EXISTS (
                SELECT 1
                FROM rag.repositories r
                WHERE r.id = repository_id
                  AND r.owner_user_id = rag.current_user_id()
            )
        );
    """)


def downgrade() -> None:
    op.execute("""
        DROP POLICY IF EXISTS api_insert
        ON rag.repository_members;
    """)

    op.execute("""
        REVOKE INSERT ON rag.repository_members FROM rag_api;
    """)