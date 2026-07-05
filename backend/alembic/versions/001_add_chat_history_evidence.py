"""add chat_history evidence column

Revision ID: 001_evidence
Revises:
Create Date: 2026-07-04
"""
from alembic import op
from sqlalchemy import text, inspect

revision = "001_evidence"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Guard: only run if the table already exists (i.e. not a fresh DB where
    # create_all will build the table with the column already in the ORM model).
    bind = op.get_bind()
    inspector = inspect(bind)
    if "chat_history" in inspector.get_table_names():
        op.execute("ALTER TABLE chat_history ADD COLUMN IF NOT EXISTS evidence JSONB")


def downgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    if "chat_history" in inspector.get_table_names():
        op.execute("ALTER TABLE chat_history DROP COLUMN IF EXISTS evidence")

