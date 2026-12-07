"""allow worker to read owned device authorization

Revision ID: 2abd5627dfbd
Revises: 42a7d8c9db32
Create Date: 2026-12-02 14:55:59.811562

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '2abd5627dfbd'
down_revision: Union[str, Sequence[str], None] = '42a7d8c9db32'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade():
    op.execute("""
        CREATE POLICY developer_devices_worker_select_policy
        ON rag.developer_devices
        FOR SELECT
        TO rag_worker
        USING (
            user_id = rag.current_user_id()
        );
    """)

    op.execute("""
        CREATE POLICY device_repositories_worker_select_policy
        ON rag.device_repositories
        FOR SELECT
        TO rag_worker
        USING (
            EXISTS (
                SELECT 1
                FROM rag.developer_devices d
                WHERE d.id = device_repositories.device_id
                  AND d.user_id = rag.current_user_id()
            )
        );
    """)


def downgrade():
    op.execute("""
        DROP POLICY IF EXISTS
        device_repositories_worker_select_policy
        ON rag.device_repositories;
    """)

    op.execute("""
        DROP POLICY IF EXISTS
        developer_devices_worker_select_policy
        ON rag.developer_devices;
    """)
