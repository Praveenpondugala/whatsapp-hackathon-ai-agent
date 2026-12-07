"""teams can be locked by an admin (no joining / leaving on WhatsApp)

Revision ID: f4a6c8e0b2d4
Revises: e1f3a5c7d9b2
Create Date: 2026-12-03 12:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'f4a6c8e0b2d4'
down_revision: Union[str, None] = 'e1f3a5c7d9b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('teams', sa.Column('locked', sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column('teams', 'locked')
