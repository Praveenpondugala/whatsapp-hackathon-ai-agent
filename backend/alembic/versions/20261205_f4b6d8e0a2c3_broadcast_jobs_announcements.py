"""background broadcast jobs with progress, and announcements

Revision ID: f4b6d8e0a2c3
Revises: e3a5c7d9f1b2
Create Date: 2026-12-05 14:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'f4b6d8e0a2c3'
down_revision: Union[str, None] = 'e3a5c7d9f1b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'broadcast_jobs',
        sa.Column('id', sa.String(32), nullable=False),
        sa.Column('kind', sa.String(32), nullable=False),
        sa.Column('label', sa.String(200), nullable=False, server_default=''),
        sa.Column('status', sa.String(16), nullable=False, server_default='running'),
        sa.Column('total', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('done', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('result_json', sa.Text(), nullable=False, server_default='{}'),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_broadcast_jobs')),
    )
    op.create_index(op.f('ix_broadcast_jobs_status'), 'broadcast_jobs', ['status'])
    op.create_table(
        'announcements',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('text', sa.Text(), nullable=False),
        sa.Column('audience_json', sa.Text(), nullable=False),
        sa.Column('job_id', sa.String(32), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_announcements')),
    )


def downgrade() -> None:
    op.drop_table('announcements')
    op.drop_index(op.f('ix_broadcast_jobs_status'), table_name='broadcast_jobs')
    op.drop_table('broadcast_jobs')
