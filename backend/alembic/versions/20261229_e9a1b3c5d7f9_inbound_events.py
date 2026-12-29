"""saved queue of incoming messages

Revision ID: e9a1b3c5d7f9
Revises: d8f0a2b4c6e8
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e9a1b3c5d7f9"
down_revision: Union[str, None] = "d8f0a2b4c6e8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "inbound_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("payload", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("inbound_events")
