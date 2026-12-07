
"""Secure developer device access.

Revision ID: ceac0afe8a88
Revises: c3e8f0a15d42
"""

from typing import Sequence, Union

from alembic import op

revision: str = "ceac0afe8a88"
down_revision: Union[str, Sequence[str], None] = "c3e8f0a15d42"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Enable Row-Level Security.
    op.execute("""
        ALTER TABLE rag.developer_devices
        ENABLE ROW LEVEL SECURITY;
    """)

    op.execute("""
        ALTER TABLE rag.device_repositories
        ENABLE ROW LEVEL SECURITY;
    """)

    # 2. Developer device policies.

    op.execute("""
        CREATE POLICY developer_devices_select_policy
        ON rag.developer_devices
        FOR SELECT TO rag_api
        USING (
            user_id = rag.current_user_id()
        );
    """)

    op.execute("""
        CREATE POLICY developer_devices_insert_policy
        ON rag.developer_devices
        FOR INSERT TO rag_api
        WITH CHECK (
            user_id = rag.current_user_id()
        );
    """)

    op.execute("""
        CREATE POLICY developer_devices_update_policy
        ON rag.developer_devices
        FOR UPDATE TO rag_api
        USING (
            user_id = rag.current_user_id()
        )
        WITH CHECK (
            user_id = rag.current_user_id()
        );
    """)

    # 3. Device-repository association policies.

    op.execute("""
        CREATE POLICY device_repositories_select_policy
        ON rag.device_repositories
        FOR SELECT TO rag_api
        USING (
            EXISTS (
                SELECT 1
                FROM rag.developer_devices d
                WHERE d.id = device_repositories.device_id
                  AND d.user_id = rag.current_user_id()
            )
        );
    """)
    

    op.execute("""
        CREATE POLICY device_repositories_insert_policy
        ON rag.device_repositories
        FOR INSERT TO rag_api
        WITH CHECK (
            EXISTS (
                SELECT 1
                FROM rag.developer_devices d
                WHERE d.id = device_repositories.device_id
                  AND d.user_id = rag.current_user_id()
            )
            AND EXISTS (
                SELECT 1
                FROM rag.repositories r
                WHERE r.id = device_repositories.repository_id
                  AND (
                      r.owner_user_id = rag.current_user_id()
                      OR r.id IN (
                          SELECT rag.accessible_repo_ids()
                      )
                  )
                  AND r.status <> 'deletion_pending'
            )
        );
    """)

    op.execute("""
        CREATE POLICY device_repositories_delete_policy
        ON rag.device_repositories
        FOR DELETE TO rag_api
        USING (
            EXISTS (
                SELECT 1
                FROM rag.developer_devices d
                WHERE d.id = device_repositories.device_id
                  AND d.user_id = rag.current_user_id()
            )
        );
    """)

    # 4. Grant the required permissions.

    op.execute("""
        GRANT SELECT, INSERT, UPDATE
        ON rag.developer_devices TO rag_api;
    """)

    op.execute("""
        GRANT SELECT, INSERT, DELETE
        ON rag.device_repositories TO rag_api;
    """)
    


def downgrade() -> None:
    # Remove grants.
    op.execute("""
        REVOKE SELECT, INSERT, UPDATE
        ON rag.developer_devices FROM rag_api;
    """)

    op.execute("""
        REVOKE SELECT, INSERT, DELETE
        ON rag.device_repositories FROM rag_api;
    """)

    # Remove policies.
    op.execute("""
        DROP POLICY IF EXISTS developer_devices_select_policy
        ON rag.developer_devices;
    """)

    op.execute("""
        DROP POLICY IF EXISTS developer_devices_insert_policy
        ON rag.developer_devices;
    """)

    op.execute("""
        DROP POLICY IF EXISTS developer_devices_update_policy
        ON rag.developer_devices;
    """)
    

    op.execute("""
        DROP POLICY IF EXISTS device_repositories_select_policy
        ON rag.device_repositories;
    """)

    op.execute("""
        DROP POLICY IF EXISTS device_repositories_insert_policy
        ON rag.device_repositories;
    """)

    op.execute("""
        DROP POLICY IF EXISTS device_repositories_delete_policy
        ON rag.device_repositories;
    """)

    # Disable RLS.
    op.execute("""
        ALTER TABLE rag.developer_devices
        DISABLE ROW LEVEL SECURITY;
    """)

    op.execute("""
        ALTER TABLE rag.device_repositories
        DISABLE ROW LEVEL SECURITY;
    """)
   

