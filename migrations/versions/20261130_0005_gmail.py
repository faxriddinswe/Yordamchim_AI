"""gmail accounts state email_items

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-30 19:06:06.294034
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0005'
down_revision: str | None = '0004'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('email_items',
    sa.Column('id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), autoincrement=True, nullable=False),
    sa.Column('user_id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), nullable=False),
    sa.Column('gmail_message_id', sa.String(length=64), nullable=False),
    sa.Column('thread_id', sa.String(length=64), nullable=True),
    sa.Column('sender', sa.String(length=200), nullable=True),
    sa.Column('subject', sa.String(length=300), nullable=True),
    sa.Column('received_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('category', sa.String(length=10), nullable=False),
    sa.Column('summary', sa.String(length=300), nullable=True),
    sa.Column('filter_reason', sa.String(length=40), nullable=True),
    sa.Column('sensitive', sa.Boolean(), nullable=False),
    sa.Column('llm_used', sa.Boolean(), nullable=False),
    sa.Column('tag', sa.String(length=24), nullable=True),
    sa.Column('content_hash', sa.String(length=64), nullable=True),
    sa.Column('notified_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint("category IN ('important','other','ignore')", name=op.f('ck_email_items_category_values')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_email_items_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_email_items')),
    sa.UniqueConstraint('user_id', 'gmail_message_id', name=op.f('uq_email_items_user_id'))
    )
    with op.batch_alter_table('email_items', schema=None) as batch_op:
        batch_op.create_index('ix_email_items_user_id_category_notified_at', ['user_id', 'category', 'notified_at'], unique=False)
        batch_op.create_index('ix_email_items_user_id_content_hash', ['user_id', 'content_hash'], unique=False)
        batch_op.create_index('ix_email_items_user_id_received_at', ['user_id', 'received_at'], unique=False)

    op.create_table('gmail_accounts',
    sa.Column('id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), autoincrement=True, nullable=False),
    sa.Column('user_id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), nullable=False),
    sa.Column('email_masked', sa.String(length=120), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('scopes', sa.String(length=255), nullable=False),
    sa.Column('token_encrypted', sa.Text(), nullable=False),
    sa.Column('access_expires_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('refresh_obtained_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('last_error_code', sa.String(length=64), nullable=True),
    sa.Column('connected_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint("status IN ('connected','reauth_required')", name=op.f('ck_gmail_accounts_status_values')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_gmail_accounts_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_gmail_accounts')),
    sa.UniqueConstraint('user_id', name=op.f('uq_gmail_accounts_user_id'))
    )
    op.create_table('gmail_state',
    sa.Column('user_id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), nullable=False),
    sa.Column('history_id', sa.String(length=32), nullable=True),
    sa.Column('last_synced_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_full_sync_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_error_code', sa.String(length=64), nullable=True),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_gmail_state_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('user_id', name=op.f('pk_gmail_state'))
    )


def downgrade() -> None:
    op.drop_table('gmail_state')
    op.drop_table('gmail_accounts')
    with op.batch_alter_table('email_items', schema=None) as batch_op:
        batch_op.drop_index('ix_email_items_user_id_received_at')
        batch_op.drop_index('ix_email_items_user_id_content_hash')
        batch_op.drop_index('ix_email_items_user_id_category_notified_at')

    op.drop_table('email_items')
