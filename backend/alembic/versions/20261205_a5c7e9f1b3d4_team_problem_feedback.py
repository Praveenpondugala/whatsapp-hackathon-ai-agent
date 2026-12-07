"""teams: problem statements, feedback and score

Revision ID: a5c7e9f1b3d4
Revises: f4b6d8e0a2c3
Create Date: 2026-12-05 18:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a5c7e9f1b3d4'
down_revision: Union[str, None] = 'f4b6d8e0a2c3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'problem_statements',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('title', sa.String(120), nullable=False),
        sa.Column('description', sa.Text(), nullable=False, server_default=''),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_problem_statements')),
        sa.UniqueConstraint('title', name=op.f('uq_problem_statements_title')),
    )
    with op.batch_alter_table('teams') as batch:
        batch.add_column(sa.Column('problem_statement_id', sa.Integer(), nullable=True))
        batch.add_column(sa.Column('feedback', sa.Text(), nullable=True))
        batch.add_column(sa.Column('score', sa.Integer(), nullable=True))
        batch.add_column(sa.Column('feedback_sent_at', sa.DateTime(timezone=True), nullable=True))
        batch.create_index(op.f('ix_teams_problem_statement_id'), ['problem_statement_id'])
        batch.create_foreign_key(
            op.f('fk_teams_problem_statement_id_problem_statements'), 'problem_statements',
            ['problem_statement_id'], ['id'], ondelete='SET NULL',
        )


def downgrade() -> None:
    with op.batch_alter_table('teams') as batch:
        batch.drop_constraint(op.f('fk_teams_problem_statement_id_problem_statements'), type_='foreignkey')
        batch.drop_index(op.f('ix_teams_problem_statement_id'))
        batch.drop_column('feedback_sent_at')
        batch.drop_column('score')
        batch.drop_column('feedback')
        batch.drop_column('problem_statement_id')
    op.drop_table('problem_statements')
