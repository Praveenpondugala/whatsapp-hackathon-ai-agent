"""add team name and member student ids to users

Revision ID: 7c41d2e9a8b3
Revises: 38959b301333
Create Date: 2026-12-02 12:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '7c41d2e9a8b3'
down_revision: Union[str, None] = '38959b301333'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('users', sa.Column('team_name', sa.String(length=80), nullable=True))
    op.add_column('users', sa.Column('member_ids', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('users', 'member_ids')
    op.drop_column('users', 'team_name')
