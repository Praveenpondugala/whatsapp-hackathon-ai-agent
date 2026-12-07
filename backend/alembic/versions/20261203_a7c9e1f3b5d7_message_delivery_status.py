"""delivery status of outgoing WhatsApp messages

Revision ID: a7c9e1f3b5d7
Revises: f4a6c8e0b2d4
Create Date: 2026-12-03 18:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a7c9e1f3b5d7'
down_revision: Union[str, None] = 'f4a6c8e0b2d4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('messages', sa.Column('wa_status', sa.String(length=16), nullable=True))
    op.add_column('messages', sa.Column('wa_error', sa.Text(), nullable=True))
    op.create_index('ix_messages_wa_status', 'messages', ['wa_status'])
    # The 24-hour window check looks up a participant's latest inbound message.
    op.create_index('ix_messages_user_id_role_created_at', 'messages', ['user_id', 'role', 'created_at'])


def downgrade() -> None:
    op.drop_index('ix_messages_user_id_role_created_at', table_name='messages')
    op.drop_index('ix_messages_wa_status', table_name='messages')
    op.drop_column('messages', 'wa_error')
    op.drop_column('messages', 'wa_status')
