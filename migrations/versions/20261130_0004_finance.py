"""finance: finance_categories, finance_entries, budgets, budget_alerts

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-30 19:03:54.801984
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0004'
down_revision: str | None = '0003'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('finance_categories',
    sa.Column('id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), autoincrement=True, nullable=False),
    sa.Column('user_id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), nullable=False),
    sa.Column('name', sa.String(length=40), nullable=False),
    sa.Column('kind', sa.String(length=7), nullable=False),
    sa.Column('code', sa.String(length=24), nullable=True),
    sa.Column('archived', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint("kind IN ('income','expense')", name=op.f('ck_finance_categories_kind_values')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_finance_categories_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_finance_categories')),
    sa.UniqueConstraint('user_id', 'name', 'kind', name=op.f('uq_finance_categories_user_id'))
    )
    with op.batch_alter_table('finance_categories', schema=None) as batch_op:
        batch_op.create_index('ix_finance_categories_user_id_kind', ['user_id', 'kind'], unique=False)

    op.create_table('budgets',
    sa.Column('id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), autoincrement=True, nullable=False),
    sa.Column('user_id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), nullable=False),
    sa.Column('category_id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), nullable=True),
    sa.Column('period', sa.String(length=5), nullable=False),
    sa.Column('limit_minor', sa.BigInteger(), nullable=False),
    sa.Column('currency', sa.String(length=3), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint("period IN ('month')", name=op.f('ck_budgets_period_values')),
    sa.CheckConstraint('limit_minor > 0', name=op.f('ck_budgets_limit_positive')),
    sa.ForeignKeyConstraint(['category_id'], ['finance_categories.id'], name=op.f('fk_budgets_category_id_finance_categories'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_budgets_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_budgets')),
    sa.UniqueConstraint('user_id', 'category_id', 'period', name=op.f('uq_budgets_user_id'))
    )
    op.create_table('finance_entries',
    sa.Column('id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), autoincrement=True, nullable=False),
    sa.Column('user_id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), nullable=False),
    sa.Column('kind', sa.String(length=7), nullable=False),
    sa.Column('amount_minor', sa.BigInteger(), nullable=False),
    sa.Column('currency', sa.String(length=3), nullable=False),
    sa.Column('category_id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), nullable=True),
    sa.Column('occurred_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('note', sa.String(length=200), nullable=True),
    sa.Column('source', sa.String(length=8), nullable=False),
    sa.Column('confidence', sa.Float(), nullable=True),
    sa.Column('status', sa.String(length=9), nullable=False),
    sa.Column('idempotency_key', sa.String(length=64), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint("kind IN ('income','expense')", name=op.f('ck_finance_entries_kind_values')),
    sa.CheckConstraint("source IN ('text','voice','manual','import','auto')", name=op.f('ck_finance_entries_source_values')),
    sa.CheckConstraint("status IN ('pending','confirmed')", name=op.f('ck_finance_entries_status_values')),
    sa.CheckConstraint('amount_minor > 0', name=op.f('ck_finance_entries_amount_positive')),
    sa.ForeignKeyConstraint(['category_id'], ['finance_categories.id'], name=op.f('fk_finance_entries_category_id_finance_categories'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_finance_entries_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_finance_entries')),
    sa.UniqueConstraint('user_id', 'idempotency_key', name=op.f('uq_finance_entries_user_id'))
    )
    with op.batch_alter_table('finance_entries', schema=None) as batch_op:
        batch_op.create_index('ix_finance_entries_user_id_category_id_occurred_at', ['user_id', 'category_id', 'occurred_at'], unique=False)
        batch_op.create_index('ix_finance_entries_user_id_occurred_at', ['user_id', 'occurred_at'], unique=False)

    op.create_table('budget_alerts',
    sa.Column('id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), autoincrement=True, nullable=False),
    sa.Column('budget_id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), nullable=False),
    sa.Column('period_start', sa.Date(), nullable=False),
    sa.Column('threshold_pct', sa.Integer(), nullable=False),
    sa.Column('sent_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['budget_id'], ['budgets.id'], name=op.f('fk_budget_alerts_budget_id_budgets'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_budget_alerts')),
    sa.UniqueConstraint('budget_id', 'period_start', 'threshold_pct', name=op.f('uq_budget_alerts_budget_id'))
    )


def downgrade() -> None:
    op.drop_table('budget_alerts')
    with op.batch_alter_table('finance_entries', schema=None) as batch_op:
        batch_op.drop_index('ix_finance_entries_user_id_occurred_at')
        batch_op.drop_index('ix_finance_entries_user_id_category_id_occurred_at')

    op.drop_table('finance_entries')
    op.drop_table('budgets')
    with op.batch_alter_table('finance_categories', schema=None) as batch_op:
        batch_op.drop_index('ix_finance_categories_user_id_kind')

    op.drop_table('finance_categories')
