"""add developer device delete access

Revision ID: 3b4ac927617a
Revises: ceac0afe8a88
Create Date: 2026-11-30 09:30:40.274898

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '3b4ac927617a'
down_revision: Union[str, Sequence[str], None] = 'ceac0afe8a88'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade():
    op.execute("""
        GRANT DELETE ON rag.developer_devices TO rag_api;
    """)

    op.execute("""
        CREATE POLICY developer_devices_delete_policy
        ON rag.developer_devices
        FOR DELETE
        TO rag_api
        USING (user_id = rag.current_user_id());
    """)


def downgrade():
    op.execute("""
        DROP POLICY IF EXISTS developer_devices_delete_policy
        ON rag.developer_devices;
    """)

    op.execute("""
        REVOKE DELETE ON rag.developer_devices FROM rag_api;
    """)