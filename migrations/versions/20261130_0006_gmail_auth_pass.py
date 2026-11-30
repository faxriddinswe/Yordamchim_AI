"""email_items.auth_pass: jo'natuvchi autentifikatsiyasi (P34-M3)

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-30 21:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0006'
down_revision: str | None = '0005'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table('email_items') as batch:
        batch.add_column(
            sa.Column('auth_pass', sa.Boolean(), nullable=False, server_default=sa.false())
        )


def downgrade() -> None:
    with op.batch_alter_table('email_items') as batch:
        batch.drop_column('auth_pass')
