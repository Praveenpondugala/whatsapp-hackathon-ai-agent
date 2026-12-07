"""drop the interim users.team_name / users.member_ids columns

Revision ID: a3f9c1d27e64
Revises: 7c41d2e9a8b3
Create Date: 2026-12-02 14:00:00

An earlier version of this revision also created a teams table and users.student_id / team_id /
is_team_lead. Databases that ran that version are reconciled with the templates/teams branch in
d6e8f0a2b4c6; new databases get the teams schema from b2d4f6a8c0e2 instead.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a3f9c1d27e64'
down_revision: Union[str, None] = '7c41d2e9a8b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_column("member_ids")
        batch.drop_column("team_name")


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("team_name", sa.String(length=80), nullable=True))
        batch.add_column(sa.Column("member_ids", sa.Text(), nullable=True))
