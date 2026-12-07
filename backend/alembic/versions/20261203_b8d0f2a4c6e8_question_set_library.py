"""question sets become a shared server-side library (drafts, sent, duplicates); answer source

Revision ID: b8d0f2a4c6e8
Revises: a7c9e1f3b5d7
Create Date: 2026-12-03 18:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b8d0f2a4c6e8'
down_revision: Union[str, None] = 'a7c9e1f3b5d7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Every existing row was created by a broadcast, so it is "sent".
    op.add_column('question_sets', sa.Column('status', sa.String(16), nullable=False, server_default='sent'))
    op.create_index('ix_question_sets_status', 'question_sets', ['status'])
    op.add_column('question_sets', sa.Column('created_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('question_sets', sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('question_sets', sa.Column('copied_from', sa.String(64), nullable=True))
    op.execute("UPDATE question_sets SET created_at = sent_at, updated_at = sent_at")
    op.alter_column('question_sets', 'created_at', nullable=False)
    op.alter_column('question_sets', 'updated_at', nullable=False)
    op.alter_column('question_sets', 'sent_at', nullable=True)  # drafts have not been sent
    op.add_column('poll_answers', sa.Column('source', sa.String(16), nullable=False, server_default='whatsapp'))


def downgrade() -> None:
    op.drop_column('poll_answers', 'source')
    op.execute("DELETE FROM question_sets WHERE sent_at IS NULL")  # drafts can't exist in the old schema
    op.alter_column('question_sets', 'sent_at', nullable=False)
    op.drop_column('question_sets', 'copied_from')
    op.drop_column('question_sets', 'updated_at')
    op.drop_column('question_sets', 'created_at')
    op.drop_index('ix_question_sets_status', 'question_sets')
    op.drop_column('question_sets', 'status')
