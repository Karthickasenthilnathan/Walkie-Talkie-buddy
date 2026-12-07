"""merge indexing job and repository membership migrations

Revision ID: 42a7d8c9db32
Revises: YOUR_GENERATED_REVISION, fc2c6339fc98
Create Date: 2026-12-01 16:02:42.235945

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '42a7d8c9db32'
down_revision: Union[str, Sequence[str], None] = ('YOUR_GENERATED_REVISION', 'fc2c6339fc98')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
