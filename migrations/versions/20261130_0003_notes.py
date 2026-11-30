"""notes, note_tags, notes_fts (FTS5) va sinxronizatsiya triggerlari

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-30 18:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0003'
down_revision: str | None = '0002'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_FTS = (
    "CREATE VIRTUAL TABLE notes_fts USING fts5("
    "search_text, content='notes', content_rowid='id', "
    "tokenize='unicode61 remove_diacritics 2')"
)
_TRG_AI = (
    "CREATE TRIGGER notes_fts_ai AFTER INSERT ON notes BEGIN "
    "INSERT INTO notes_fts(rowid, search_text) VALUES (new.id, new.search_text); END"
)
_TRG_AD = (
    "CREATE TRIGGER notes_fts_ad AFTER DELETE ON notes BEGIN "
    "INSERT INTO notes_fts(notes_fts, rowid, search_text) "
    "VALUES ('delete', old.id, old.search_text); END"
)
_TRG_AU = (
    "CREATE TRIGGER notes_fts_au AFTER UPDATE ON notes BEGIN "
    "INSERT INTO notes_fts(notes_fts, rowid, search_text) "
    "VALUES ('delete', old.id, old.search_text); "
    "INSERT INTO notes_fts(rowid, search_text) VALUES (new.id, new.search_text); END"
)


def upgrade() -> None:
    op.create_table('notes',
    sa.Column('id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), autoincrement=True, nullable=False),
    sa.Column('user_id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), nullable=False),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('search_text', sa.Text(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_notes_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_notes'))
    )
    with op.batch_alter_table('notes', schema=None) as batch_op:
        batch_op.create_index('ix_notes_user_id_created_at', ['user_id', 'created_at'], unique=False)

    op.create_table('note_tags',
    sa.Column('note_id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), nullable=False),
    sa.Column('tag', sa.String(length=64), nullable=False),
    sa.ForeignKeyConstraint(['note_id'], ['notes.id'], name=op.f('fk_note_tags_note_id_notes'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('note_id', 'tag', name=op.f('pk_note_tags'))
    )
    with op.batch_alter_table('note_tags', schema=None) as batch_op:
        batch_op.create_index('ix_note_tags_tag', ['tag'], unique=False)

    # FTS5: faqat SQLite. Postgres: tsvector GENERATED + GIN (ADR-0005), keyingi faza.
    if op.get_bind().dialect.name == "sqlite":
        op.execute(_FTS)
        op.execute(_TRG_AI)
        op.execute(_TRG_AD)
        op.execute(_TRG_AU)


def downgrade() -> None:
    if op.get_bind().dialect.name == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS notes_fts_au")
        op.execute("DROP TRIGGER IF EXISTS notes_fts_ad")
        op.execute("DROP TRIGGER IF EXISTS notes_fts_ai")
        op.execute("DROP TABLE IF EXISTS notes_fts")
    with op.batch_alter_table('note_tags', schema=None) as batch_op:
        batch_op.drop_index('ix_note_tags_tag')

    op.drop_table('note_tags')
    with op.batch_alter_table('notes', schema=None) as batch_op:
        batch_op.drop_index('ix_notes_user_id_created_at')

    op.drop_table('notes')
