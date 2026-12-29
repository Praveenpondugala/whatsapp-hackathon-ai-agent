"""save broadcast recipients so a send resumes after a restart

Revision ID: f1b3d5e7a9c2
Revises: e9a1b3c5d7f9
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f1b3d5e7a9c2"
down_revision: Union[str, None] = "e9a1b3c5d7f9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("broadcast_jobs", sa.Column("spec_json", sa.Text(), nullable=True))
    op.create_table(
        "broadcast_recipients",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("job_id", sa.String(32), sa.ForeignKey("broadcast_jobs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("outcome", sa.String(16), nullable=True),
        sa.UniqueConstraint("job_id", "user_id"),
    )


def downgrade() -> None:
    op.drop_table("broadcast_recipients")
    op.drop_column("broadcast_jobs", "spec_json")
