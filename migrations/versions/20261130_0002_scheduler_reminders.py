"""scheduled_jobs, reminders, reminder_fires

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-30 16:30:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '0002'
down_revision: str | None = '0001'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_PK = sa.BigInteger().with_variant(sa.Integer(), 'sqlite')


def upgrade() -> None:
    op.create_table('scheduled_jobs',
    sa.Column('id', _PK, autoincrement=True, nullable=False),
    sa.Column('user_id', _PK, nullable=False),
    sa.Column('kind', sa.String(length=64), nullable=False),
    sa.Column('ref_id', sa.String(length=64), nullable=False),
    sa.Column('cron', sa.String(length=64), nullable=True),
    sa.Column('interval_seconds', sa.Integer(), nullable=True),
    sa.Column('next_run_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('last_run_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('locked_until', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_status', sa.String(length=20), nullable=True),
    sa.Column('last_error_code', sa.String(length=64), nullable=True),
    sa.Column('misfire_grace_seconds', sa.Integer(), nullable=True),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('enabled', sa.Boolean(), nullable=False),
    sa.CheckConstraint("interval_seconds IS NULL OR interval_seconds > 0", name=op.f('ck_scheduled_jobs_interval_positive')),
    sa.CheckConstraint("last_status IS NULL OR last_status IN ('ok','error','retry','misfire_skipped')", name=op.f('ck_scheduled_jobs_last_status_values')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_scheduled_jobs_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_scheduled_jobs')),
    sa.UniqueConstraint('user_id', 'kind', 'ref_id', name=op.f('uq_scheduled_jobs_user_id'))
    )
    with op.batch_alter_table('scheduled_jobs', schema=None) as batch_op:
        batch_op.create_index('ix_scheduled_jobs_enabled_next_run_at', ['enabled', 'next_run_at'], unique=False)

    op.create_table('reminders',
    sa.Column('id', _PK, autoincrement=True, nullable=False),
    sa.Column('user_id', _PK, nullable=False),
    sa.Column('text', sa.String(length=300), nullable=False),
    sa.Column('due_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('tz', sa.String(length=64), nullable=False),
    sa.Column('rrule', sa.String(length=64), nullable=True),
    sa.Column('series_start_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('offsets', sa.JSON().with_variant(postgresql.JSONB(), 'postgresql'), nullable=False),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('idempotency_key', sa.String(length=64), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint("status IN ('active','fired','done','cancelled')", name=op.f('ck_reminders_status_values')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_reminders_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_reminders')),
    sa.UniqueConstraint('user_id', 'idempotency_key', name=op.f('uq_reminders_user_id'))
    )
    with op.batch_alter_table('reminders', schema=None) as batch_op:
        batch_op.create_index('ix_reminders_user_id_status_due_at', ['user_id', 'status', 'due_at'], unique=False)

    op.create_table('reminder_fires',
    sa.Column('id', _PK, autoincrement=True, nullable=False),
    sa.Column('reminder_id', _PK, nullable=False),
    sa.Column('offset_minutes', sa.Integer(), nullable=False),
    sa.Column('fire_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('locked_until', sa.DateTime(timezone=True), nullable=True),
    sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('tg_message_id', sa.BigInteger(), nullable=True),
    sa.Column('is_snooze', sa.Boolean(), nullable=False),
    sa.CheckConstraint("status IN ('pending','sent','skipped','failed')", name=op.f('ck_reminder_fires_status_values')),
    sa.ForeignKeyConstraint(['reminder_id'], ['reminders.id'], name=op.f('fk_reminder_fires_reminder_id_reminders'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_reminder_fires')),
    sa.UniqueConstraint('reminder_id', 'offset_minutes', 'fire_at', name=op.f('uq_reminder_fires_reminder_id'))
    )
    with op.batch_alter_table('reminder_fires', schema=None) as batch_op:
        batch_op.create_index('ix_reminder_fires_status_fire_at', ['status', 'fire_at'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('reminder_fires', schema=None) as batch_op:
        batch_op.drop_index('ix_reminder_fires_status_fire_at')
    op.drop_table('reminder_fires')
    with op.batch_alter_table('reminders', schema=None) as batch_op:
        batch_op.drop_index('ix_reminders_user_id_status_due_at')
    op.drop_table('reminders')
    with op.batch_alter_table('scheduled_jobs', schema=None) as batch_op:
        batch_op.drop_index('ix_scheduled_jobs_enabled_next_run_at')
    op.drop_table('scheduled_jobs')
