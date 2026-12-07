"""problem statements: team proposals, team limits, who set a team's problem

Revision ID: c7e9a1b3d5f7
Revises: b6d8f0a2c4e6
Create Date: 2026-12-06 12:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c7e9a1b3d5f7'
down_revision: Union[str, None] = 'b6d8f0a2c4e6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('problem_statements') as batch:
        batch.add_column(sa.Column('status', sa.String(16), nullable=False, server_default='open'))
        batch.add_column(sa.Column('proposed_by_team_id', sa.Integer(), nullable=True))
        batch.add_column(sa.Column('max_teams', sa.Integer(), nullable=True))
        batch.create_index(batch.f('ix_problem_statements_status'), ['status'])
        batch.create_foreign_key(batch.f('fk_problem_statements_proposed_by_team_id_teams'), 'teams',
                                 ['proposed_by_team_id'], ['id'], ondelete='CASCADE')
    with op.batch_alter_table('teams') as batch:
        batch.add_column(sa.Column('problem_source', sa.String(16), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('teams') as batch:
        batch.drop_column('problem_source')
    with op.batch_alter_table('problem_statements') as batch:
        batch.drop_constraint(batch.f('fk_problem_statements_proposed_by_team_id_teams'), type_='foreignkey')
        batch.drop_index(batch.f('ix_problem_statements_status'))
        batch.drop_column('max_teams')
        batch.drop_column('proposed_by_team_id')
        batch.drop_column('status')
