"""teams, team members, registration templates, extra candidate fields

Revision ID: b2d4f6a8c0e2
Revises: a1c3e5f7b9d1
Create Date: 2026-12-02 14:00:00

"""
import json
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# Snapshot of the default registration template when this migration was written. Migrations must not
# import app code: later changes to the app would silently change what this migration inserts.
DEFAULT_CONFIG: dict = {
    "questions": [
        {
            "id": "name",
            "title": "Name",
            "label": "What's your full name?",
            "field": "name",
            "type": "text",
            "required": True
        },
        {
            "id": "student_id",
            "title": "Student ID",
            "label": "What's your student ID?",
            "field": "student_id",
            "type": "text",
            "required": True
        },
        {
            "id": "email",
            "title": "Email",
            "label": "What's your email address?",
            "field": "email",
            "type": "email",
            "required": True
        },
        {
            "id": "phone",
            "title": "Phone",
            "label": "What's your phone number?",
            "field": "phone",
            "type": "phone",
            "required": True,
            "autofill": True
        }
    ],
    "team": {
        "enabled": True,
        "name_question": "What's your team name?",
        "count_question": "How many teammates do you have (not counting you)?",
        "min_members": 2,
        "max_members": 3,
        "member_questions": [
            {
                "id": "name",
                "title": "Name",
                "label": "Teammate {n}: what's their full name?",
                "field": "name",
                "type": "text",
                "required": True
            },
            {
                "id": "email",
                "title": "Email",
                "label": "Teammate {n}: what's their email?",
                "field": "email",
                "type": "email",
                "required": True
            },
            {
                "id": "student_id",
                "title": "Student ID",
                "label": "Teammate {n}: what's their student ID?",
                "field": "student_id",
                "type": "text",
                "required": True
            }
        ]
    },
    "allow_edit": True,
    "messages": {
        "welcome": "Hi! 👋 Welcome to the {event} registration. I'll ask you a few quick questions.",
        "already_registered": "You're already registered as *{name}*{team}. No need to register again. ✅",
        "closed": "Registration isn't open right now. Please check back later. 🙏",
        "summary_intro": "Please check your details:",
        "summary_question": "Is everything correct?",
        "confirmed": "🎉 You're registered for {event}! See you there.",
        "cancelled": "Registration cancelled. Scan the QR code again to start over.",
        "confirm_button": "✅ Confirm",
        "edit_button": "✏️ Edit",
        "cancel_button": "❌ Cancel"
    }
}


revision: str = "b2d4f6a8c0e2"
down_revision: Union[str, None] = "a1c3e5f7b9d1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # A database that ran the RAG branch's earlier a3f9c1d27e64 already has a teams table and some of the
    # user columns below; skip those (d6e8f0a2b4c6 brings both shapes to the same final schema).
    insp = sa.inspect(op.get_bind())
    has_teams = insp.has_table("teams")
    user_cols = {c["name"] for c in insp.get_columns("users")}
    if not has_teams:
        op.create_table(
            "teams",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(length=120), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id", name=op.f("pk_teams")),
            sa.UniqueConstraint("name", name=op.f("uq_teams_name")),
        )
    op.create_table(
        "team_members",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("team_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=True),
        sa.Column("student_id", sa.String(length=64), nullable=True),
        sa.Column("phone", sa.String(length=32), nullable=True),
        sa.Column("extra_json", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["team_id"], ["teams.id"], name=op.f("fk_team_members_team_id_teams"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_team_members")),
        sa.UniqueConstraint("email", name=op.f("uq_team_members_email")),
        sa.UniqueConstraint("student_id", name=op.f("uq_team_members_student_id")),
    )
    op.create_index(op.f("ix_team_members_team_id"), "team_members", ["team_id"], unique=False)
    templates = op.create_table(
        "registration_templates",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("config_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_registration_templates")),
    )
    with op.batch_alter_table("users") as batch:
        if "student_id" not in user_cols:
            batch.add_column(sa.Column("student_id", sa.String(length=64), nullable=True))
            batch.create_unique_constraint(op.f("uq_users_student_id"), ["student_id"])
        if "team_id" not in user_cols:
            batch.add_column(sa.Column("team_id", sa.Integer(), nullable=True))
            batch.create_foreign_key(op.f("fk_users_team_id_teams"), "teams", ["team_id"], ["id"], ondelete="SET NULL")
            batch.create_index(op.f("ix_users_team_id"), ["team_id"], unique=False)
        batch.add_column(sa.Column("is_leader", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch.add_column(sa.Column("extra_json", sa.Text(), nullable=True))
        batch.add_column(sa.Column("reg_state_json", sa.Text(), nullable=True))

    # Start with one active template so registration keeps working right after upgrading.
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    op.bulk_insert(
        templates,
        [{"name": "Hackathon registration", "is_active": True, "config_json": json.dumps(DEFAULT_CONFIG), "created_at": now, "updated_at": now}],
    )


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_index(op.f("ix_users_team_id"))
        batch.drop_constraint(op.f("fk_users_team_id_teams"), type_="foreignkey")
        batch.drop_constraint(op.f("uq_users_student_id"), type_="unique")
        batch.drop_column("reg_state_json")
        batch.drop_column("extra_json")
        batch.drop_column("is_leader")
        batch.drop_column("team_id")
        batch.drop_column("student_id")
    op.drop_table("registration_templates")
    op.drop_index(op.f("ix_team_members_team_id"), table_name="team_members")
    op.drop_table("team_members")
    op.drop_table("teams")
