"""question sets can be released one question at a time by the admin (pacing, release times)

Revision ID: c9e1a3b5d7f9
Revises: b8d0f2a4c6e8
Create Date: 2026-12-03 20:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c9e1a3b5d7f9'
down_revision: Union[str, None] = 'b8d0f2a4c6e8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Existing sets are "auto": all their questions count as released when the set was sent.
    op.add_column('question_sets', sa.Column('pacing', sa.String(16), nullable=False, server_default='auto'))
    # Only used by "manual" sets: when the admin released each question.
    op.add_column('question_sets', sa.Column('releases_json', sa.Text(), nullable=False, server_default='[]'))


def downgrade() -> None:
    op.drop_column('question_sets', 'releases_json')
    op.drop_column('question_sets', 'pacing')
