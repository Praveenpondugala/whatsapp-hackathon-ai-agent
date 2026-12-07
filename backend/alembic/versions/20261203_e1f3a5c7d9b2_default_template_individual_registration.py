"""default registration template: individual registration (teams are formed after going live)

Revision ID: e1f3a5c7d9b2
Revises: d6e8f0a2b4c6
Create Date: 2026-12-03 09:00:00

b2d4f6a8c0e2 inserted a default template whose team section asks the leader for every teammate. Teams are
now formed on WhatsApp after the admin goes live, so a template that is still exactly that original default
is switched to the individual-registration default. Templates an admin has edited are left alone.
"""
import json
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e1f3a5c7d9b2'
down_revision: Union[str, None] = 'd6e8f0a2b4c6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD_DEFAULT: dict = {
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

NEW_DEFAULT: dict = {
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
            "id": "email",
            "title": "Email",
            "label": "What's your email address?",
            "field": "email",
            "type": "email",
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
        "enabled": False,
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
        "confirmed": "🎉 Thanks for registering for {event}! We'll message you here when the hackathon goes live so you can create or join a team. Meanwhile, feel free to ask me anything about the event.",
        "cancelled": "Registration cancelled. Scan the QR code again to start over.",
        "confirm_button": "✅ Confirm",
        "edit_button": "✏️ Edit",
        "cancel_button": "❌ Cancel"
    }
}


def _swap(old: dict, new: dict) -> None:
    conn = op.get_bind()
    for tid, raw in conn.execute(sa.text("SELECT id, config_json FROM registration_templates")).all():
        if json.loads(raw) == old:
            conn.execute(sa.text("UPDATE registration_templates SET config_json = :c WHERE id = :i"),
                         {"c": json.dumps(new), "i": tid})


def upgrade() -> None:
    _swap(OLD_DEFAULT, NEW_DEFAULT)


def downgrade() -> None:
    _swap(NEW_DEFAULT, OLD_DEFAULT)
