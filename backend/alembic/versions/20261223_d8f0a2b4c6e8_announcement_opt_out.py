"""announcement opt-out

Revision ID: d8f0a2b4c6e8
Revises: c7e9a1b3d5f7
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d8f0a2b4c6e8"
down_revision: Union[str, None] = "c7e9a1b3d5f7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("opted_out_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "opted_out_at")
