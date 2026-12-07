"""merge the RAG branch with the templates/teams branch; add team join codes

Revision ID: d6e8f0a2b4c6
Revises: a3f9c1d27e64, b2d4f6a8c0e2
Create Date: 2026-12-02 18:00:00

Two branches grew from the initial schema:
  * RAG knowledge base + team work (26fa2c1a45a2 -> 38959b301333 -> 7c41d2e9a8b3 -> a3f9c1d27e64)
  * question sets, teams and registration templates (a1c3e5f7b9d1 -> b2d4f6a8c0e2)
This revision joins them and brings the teams schema to its final shape whichever branch created it:
  teams(name unique, join_code unique) and users(student_id, team_id, is_leader, extra_json, reg_state_json).
Participants use the join code on WhatsApp to join a team.
"""
import random
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd6e8f0a2b4c6'
down_revision: Union[str, Sequence[str], None] = ('a3f9c1d27e64', 'b2d4f6a8c0e2')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _code(name: str, used: set[str]) -> str:
    words = "".join(c if c.isalpha() else " " for c in name).split()
    prefix = "".join(w[0] for w in words[:2]).upper() or "T"
    while True:
        code = f"{prefix}-{random.randint(1000, 9999)}"
        if code not in used:
            used.add(code)
            return code


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    team_cols = {c["name"] for c in insp.get_columns("teams")}
    team_uniques = {u["name"] for u in insp.get_unique_constraints("teams")}
    user_cols = {c["name"] for c in insp.get_columns("users")}

    with op.batch_alter_table("teams") as batch:
        if "name_key" in team_cols:  # created by the earlier version of a3f9c1d27e64
            if "uq_teams_name_key" in team_uniques:
                batch.drop_constraint("uq_teams_name_key", type_="unique")
            batch.drop_column("name_key")
        batch.alter_column("name", type_=sa.String(length=120), existing_nullable=False)
        if "uq_teams_name" not in team_uniques:
            batch.create_unique_constraint(op.f("uq_teams_name"), ["name"])
        if "join_code" not in team_cols:
            batch.add_column(sa.Column("join_code", sa.String(length=16), nullable=True))
            batch.create_unique_constraint(op.f("uq_teams_join_code"), ["join_code"])
        else:
            batch.alter_column("join_code", existing_type=sa.String(length=16), nullable=True)

    with op.batch_alter_table("users") as batch:
        for col in ("team_name", "member_ids"):
            if col in user_cols:
                batch.drop_column(col)
        batch.alter_column("student_id", type_=sa.String(length=64), existing_nullable=True)
        if "is_team_lead" in user_cols:
            op.execute("UPDATE users SET is_leader = is_team_lead")
            batch.drop_column("is_team_lead")

    conn = op.get_bind()
    used = {c for (c,) in conn.execute(sa.text("SELECT join_code FROM teams WHERE join_code IS NOT NULL")).all()}
    for team_id, name in conn.execute(sa.text("SELECT id, name FROM teams WHERE join_code IS NULL")).all():
        conn.execute(sa.text("UPDATE teams SET join_code = :c WHERE id = :i"), {"c": _code(name, used), "i": team_id})


def downgrade() -> None:
    with op.batch_alter_table("teams") as batch:
        batch.drop_constraint(op.f("uq_teams_join_code"), type_="unique")
        batch.drop_column("join_code")
