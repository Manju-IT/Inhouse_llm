"""Phase 2: provider configuration, discovered models, model preferences.

Revision ID: 0002_phase2_models
Revises: 0001_initial
Create Date: 2025-01-02 00:00:00

Adds three tables and their indexes. No Phase 1 table is altered.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0002_phase2_models"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # --- provider_configs ----------------------------------------------
    op.create_table(
        "provider_configs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("provider_id", sa.String(length=64), nullable=False),
        sa.Column(
            "enabled", sa.Boolean(), nullable=False, server_default=sa.text("1")
        ),
        sa.Column("base_url", sa.String(length=500), nullable=True),
        sa.Column("request_timeout_seconds", sa.Float(), nullable=True),
        sa.Column(
            "concurrency_limit",
            sa.Integer(),
            nullable=False,
            server_default="1",
        ),
        sa.Column("keep_alive", sa.String(length=32), nullable=True),
        sa.Column("extra", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_provider_configs_provider_id",
        "provider_configs",
        ["provider_id"],
        unique=True,
    )
    op.create_index(
        "ix_provider_configs_created_at",
        "provider_configs",
        ["created_at"],
    )

    # --- discovered_models ---------------------------------------------
    op.create_table(
        "discovered_models",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("provider_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("family", sa.String(length=120), nullable=True),
        sa.Column("parameter_size", sa.String(length=64), nullable=True),
        sa.Column("quantization", sa.String(length=64), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("modified_at", sa.String(length=64), nullable=True),
        sa.Column("context_length", sa.Integer(), nullable=True),
        sa.Column("capabilities", sa.JSON(), nullable=False),
        sa.Column("raw_metadata", sa.JSON(), nullable=True),
        sa.Column("discovered_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "provider_id",
            "name",
            name="uq_discovered_models_provider_name",
        ),
    )
    op.create_index(
        "ix_discovered_models_provider_id",
        "discovered_models",
        ["provider_id"],
    )
    op.create_index(
        "ix_discovered_models_name",
        "discovered_models",
        ["name"],
    )
    op.create_index(
        "ix_discovered_models_discovered_at",
        "discovered_models",
        ["discovered_at"],
    )

    # --- model_preferences ---------------------------------------------
    op.create_table(
        "model_preferences",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("provider_id", sa.String(length=64), nullable=False),
        sa.Column("chat_model", sa.String(length=200), nullable=True),
        sa.Column("planner_model", sa.String(length=200), nullable=True),
        sa.Column("embedding_model", sa.String(length=200), nullable=True),
        sa.Column("vision_model", sa.String(length=200), nullable=True),
        sa.Column("temperature", sa.Float(), nullable=True),
        sa.Column("context_length", sa.Integer(), nullable=True),
        sa.Column("output_limit", sa.Integer(), nullable=True),
        sa.Column("request_timeout_seconds", sa.Float(), nullable=True),
        sa.Column("keep_alive", sa.String(length=32), nullable=True),
        sa.Column("capability_overrides", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_model_preferences_provider_id",
        "model_preferences",
        ["provider_id"],
        unique=True,
    )
    op.create_index(
        "ix_model_preferences_created_at",
        "model_preferences",
        ["created_at"],
    )


def downgrade() -> None:
    op.drop_table("model_preferences")
    op.drop_table("discovered_models")
    op.drop_table("provider_configs")