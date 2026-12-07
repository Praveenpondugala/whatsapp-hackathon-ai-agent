"""question delivery: messages.ref (which question / announcement a message was), poll_answers.sent_at

Revision ID: e3a5c7d9f1b2
Revises: d2f4b6c8e0a1
Create Date: 2026-12-05 12:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e3a5c7d9f1b2'
down_revision: Union[str, None] = 'd2f4b6c8e0a1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('messages', sa.Column('ref', sa.String(160), nullable=True))
    op.add_column('poll_answers', sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('poll_answers', 'sent_at')
    op.drop_column('messages', 'ref')
