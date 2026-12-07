"""per-participant rate limits (LLM questions, wrong join codes)

Revision ID: d2f4b6c8e0a1
Revises: c9e1a3b5d7f9
Create Date: 2026-12-05 10:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd2f4b6c8e0a1'
down_revision: Union[str, None] = 'c9e1a3b5d7f9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'rate_events',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('key', sa.String(80), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_rate_events')),
    )
    op.create_index('ix_rate_events_key_created_at', 'rate_events', ['key', 'created_at'])


def downgrade() -> None:
    op.drop_index('ix_rate_events_key_created_at', table_name='rate_events')
    op.drop_table('rate_events')
