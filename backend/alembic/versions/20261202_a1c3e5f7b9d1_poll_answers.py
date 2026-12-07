"""question sets and poll answers

Revision ID: a1c3e5f7b9d1
Revises: f9edf7168a2a
Create Date: 2026-12-02 12:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a1c3e5f7b9d1"
down_revision: Union[str, None] = "f9edf7168a2a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "question_sets",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("questions_json", sa.Text(), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_question_sets")),
    )
    op.create_table(
        "poll_answers",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("set_id", sa.String(length=64), nullable=False),
        sa.Column("question_id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["set_id"], ["question_sets.id"], name=op.f("fk_poll_answers_set_id_question_sets"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_poll_answers_user_id_users"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_poll_answers")),
        sa.UniqueConstraint("set_id", "question_id", "user_id", name="uq_poll_answers_one_per_user"),
    )
    op.create_index(op.f("ix_poll_answers_set_id"), "poll_answers", ["set_id"], unique=False)
    op.create_index(op.f("ix_poll_answers_user_id"), "poll_answers", ["user_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_poll_answers_user_id"), table_name="poll_answers")
    op.drop_index(op.f("ix_poll_answers_set_id"), table_name="poll_answers")
    op.drop_table("poll_answers")
    op.drop_table("question_sets")
