"""Phase 6: integration accounts and OAuth state rows.

Revision ID: 0007_phase6_integrations
Revises: 0006_phase5_browser
Create Date: 2025-01-06 00:00:00

Additive: creates two tables with their indexes. No existing column is
altered or dropped.

The ``integration_accounts`` table stores only metadata + a pointer to
the keyring entry. No OAuth tokens are stored here.

The ``integration_oauth_states`` table stores short-lived PKCE
verifiers used during the OAuth handshake. Rows are deleted on
consumption (``consumed_at``) and purged by the repository after expiry.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0007_phase6_integrations"
down_revision = "0006_phase5_browser"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # --- integration_accounts ------------------------------------------
    op.create_table(
        "integration_accounts",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("account_key", sa.String(length=320), nullable=False),
        sa.Column("display_name", sa.String(length=200), nullable=True),
        sa.Column("email", sa.String(length=320), nullable=True),
        sa.Column("avatar_url", sa.String(length=2000), nullable=True),
        sa.Column(
            "status",
            sa.String(length=32),
            nullable=False,
            server_default="disconnected",
        ),
        sa.Column(
            "auth_kind",
            sa.String(length=16),
            nullable=False,
            server_default="api",
        ),
        sa.Column("scopes", sa.JSON(), nullable=False),
        sa.Column("keyring_service", sa.String(length=100), nullable=False),
        sa.Column("keyring_username", sa.String(length=400), nullable=False),
        sa.Column("token_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_refresh_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("extra", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "provider",
            "account_key",
            name="uq_integration_accounts_provider_key",
        ),
    )
    op.create_index(
        "ix_integration_accounts_provider",
        "integration_accounts",
        ["provider"],
    )
    op.create_index(
        "ix_integration_accounts_account_key",
        "integration_accounts",
        ["account_key"],
    )
    op.create_index(
        "ix_integration_accounts_email",
        "integration_accounts",
        ["email"],
    )
    op.create_index(
        "ix_integration_accounts_status",
        "integration_accounts",
        ["status"],
    )
    op.create_index(
        "ix_integration_accounts_token_expires_at",
        "integration_accounts",
        ["token_expires_at"],
    )
    op.create_index(
        "ix_integration_accounts_created_at",
        "integration_accounts",
        ["created_at"],
    )

    # --- integration_oauth_states --------------------------------------
    op.create_table(
        "integration_oauth_states",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("state", sa.String(length=128), nullable=False),
        sa.Column("code_verifier", sa.String(length=128), nullable=False),
        sa.Column("redirect_uri", sa.String(length=2000), nullable=False),
        sa.Column("scopes", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint(
            "provider",
            "state",
            name="uq_oauth_states_provider_state",
        ),
    )
    op.create_index(
        "ix_integration_oauth_states_provider",
        "integration_oauth_states",
        ["provider"],
    )
    op.create_index(
        "ix_integration_oauth_states_state",
        "integration_oauth_states",
        ["state"],
    )
    op.create_index(
        "ix_integration_oauth_states_created_at",
        "integration_oauth_states",
        ["created_at"],
    )
    op.create_index(
        "ix_integration_oauth_states_expires_at",
        "integration_oauth_states",
        ["expires_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_integration_oauth_states_expires_at",
        table_name="integration_oauth_states",
    )
    op.drop_index(
        "ix_integration_oauth_states_created_at",
        table_name="integration_oauth_states",
    )
    op.drop_index(
        "ix_integration_oauth_states_state",
        table_name="integration_oauth_states",
    )
    op.drop_index(
        "ix_integration_oauth_states_provider",
        table_name="integration_oauth_states",
    )
    op.drop_table("integration_oauth_states")

    op.drop_index(
        "ix_integration_accounts_created_at",
        table_name="integration_accounts",
    )
    op.drop_index(
        "ix_integration_accounts_token_expires_at",
        table_name="integration_accounts",
    )
    op.drop_index(
        "ix_integration_accounts_status",
        table_name="integration_accounts",
    )
    op.drop_index(
        "ix_integration_accounts_email",
        table_name="integration_accounts",
    )
    op.drop_index(
        "ix_integration_accounts_account_key",
        table_name="integration_accounts",
    )
    op.drop_index(
        "ix_integration_accounts_provider",
        table_name="integration_accounts",
    )
    op.drop_table("integration_accounts")