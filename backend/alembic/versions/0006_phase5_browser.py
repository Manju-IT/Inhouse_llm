"""Phase 5: persistent browser session audit record.

Revision ID: 0006_phase5_browser
Revises: 0005_phase4_semantic
Create Date: 2025-01-05 00:00:00

Additive: creates one table with its indexes. No existing column is
altered or dropped.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0006_phase5_browser"
down_revision = "0005_phase4_semantic"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "browser_sessions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("public_id", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=200), nullable=True),
        sa.Column(
            "profile_name",
            sa.String(length=100),
            nullable=False,
            server_default="default",
        ),
        sa.Column("channel", sa.String(length=32), nullable=True),
        sa.Column(
            "headless", sa.Boolean(), nullable=False, server_default=sa.text("0")
        ),
        sa.Column("user_agent", sa.String(length=500), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_active_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("exit_reason", sa.Text(), nullable=True),
        sa.Column("initial_url", sa.String(length=2000), nullable=True),
    )
    op.create_index(
        "ix_browser_sessions_public_id", "browser_sessions", ["public_id"], unique=True
    )
    op.create_index(
        "ix_browser_sessions_profile_name", "browser_sessions", ["profile_name"]
    )
    op.create_index(
        "ix_browser_sessions_started_at", "browser_sessions", ["started_at"]
    )
    op.create_index(
        "ix_browser_sessions_last_active_at",
        "browser_sessions",
        ["last_active_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_browser_sessions_last_active_at", table_name="browser_sessions")
    op.drop_index("ix_browser_sessions_started_at", table_name="browser_sessions")
    op.drop_index("ix_browser_sessions_profile_name", table_name="browser_sessions")
    op.drop_index("ix_browser_sessions_public_id", table_name="browser_sessions")
    op.drop_table("browser_sessions")