"""Phase 3: agent plans, task events, recovery checkpoints, extended
execution steps and approvals.

Revision ID: 0003_phase3_agent
Revises: 0002_phase2_models
Create Date: 2025-01-03 00:00:00

Additive: creates three tables, extends two existing tables with nullable
columns. No existing column is altered or dropped.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0003_phase3_agent"
down_revision = "0002_phase2_models"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # --- agent_plans ---------------------------------------------------
    op.create_table(
        "agent_plans",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "task_id",
            sa.Integer(),
            sa.ForeignKey("tasks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column(
            "rationale", sa.Text(), nullable=False, server_default=""
        ),
        sa.Column(
            "missing_information", sa.JSON(), nullable=False
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "task_id", "revision", name="uq_agent_plans_task_revision"
        ),
    )
    op.create_index("ix_agent_plans_task_id", "agent_plans", ["task_id"])
    op.create_index("ix_agent_plans_created_at", "agent_plans", ["created_at"])

    # --- agent_plan_steps ----------------------------------------------
    op.create_table(
        "agent_plan_steps",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "plan_id",
            sa.Integer(),
            sa.ForeignKey("agent_plans.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("step_id", sa.String(length=64), nullable=False),
        sa.Column("step_index", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column(
            "description", sa.Text(), nullable=False, server_default=""
        ),
        sa.Column("tool_id", sa.String(length=200), nullable=True),
        sa.Column("tool_input", sa.JSON(), nullable=True),
        sa.Column("depends_on", sa.JSON(), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=True),
        sa.Column("expected_outcome", sa.Text(), nullable=True),
        sa.Column("risk_hint", sa.String(length=32), nullable=True),
        sa.Column("timeout_seconds", sa.Integer(), nullable=True),
        sa.UniqueConstraint(
            "plan_id", "step_id", name="uq_agent_plan_steps_plan_step_id"
        ),
    )
    op.create_index("ix_agent_plan_steps_plan_id", "agent_plan_steps", ["plan_id"])

    # --- task_events ---------------------------------------------------
    op.create_table(
        "task_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "task_id",
            sa.Integer(),
            sa.ForeignKey("tasks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=64), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("task_id", "seq", name="uq_task_events_task_seq"),
    )
    op.create_index("ix_task_events_task_id", "task_events", ["task_id"])
    op.create_index("ix_task_events_kind", "task_events", ["kind"])
    op.create_index("ix_task_events_created_at", "task_events", ["created_at"])

    # --- recovery_checkpoints ------------------------------------------
    op.create_table(
        "recovery_checkpoints",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "task_id",
            sa.Integer(),
            sa.ForeignKey("tasks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("plan_revision", sa.Integer(), nullable=False),
        sa.Column("next_step_index", sa.Integer(), nullable=True),
        sa.Column(
            "iteration_count",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
        sa.Column(
            "tool_call_count",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
        sa.Column(
            "last_observation_status", sa.String(length=32), nullable=True
        ),
        sa.Column("state_json", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_recovery_checkpoints_task_id", "recovery_checkpoints", ["task_id"]
    )
    op.create_index(
        "ix_recovery_checkpoints_created_at",
        "recovery_checkpoints",
        ["created_at"],
    )

    # --- extend execution_steps ----------------------------------------
    with op.batch_alter_table("execution_steps", schema=None) as batch:
        batch.add_column(sa.Column("plan_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("plan_step_id", sa.Integer(), nullable=True))
        batch.add_column(
            sa.Column("observation_status", sa.String(length=32), nullable=True)
        )
        batch.add_column(sa.Column("evidence_json", sa.JSON(), nullable=True))
        batch.add_column(
            sa.Column("verification_status", sa.String(length=32), nullable=True)
        )
        batch.add_column(sa.Column("verification_summary", sa.Text(), nullable=True))
        batch.add_column(
            sa.Column("risk_level", sa.String(length=32), nullable=True)
        )
        batch.add_column(sa.Column("scope", sa.String(length=200), nullable=True))
        batch.add_column(sa.Column("duration_ms", sa.Float(), nullable=True))
        batch.add_column(
            sa.Column(
                "attempt_number",
                sa.Integer(),
                nullable=False,
                server_default="1",
            )
        )
        batch.add_column(
            sa.Column(
                "invocation_fingerprint", sa.String(length=128), nullable=True
            )
        )
        batch.create_index("ix_execution_steps_plan_id", ["plan_id"])
        batch.create_index("ix_execution_steps_plan_step_id", ["plan_step_id"])
        batch.create_index(
            "ix_execution_steps_observation_status", ["observation_status"]
        )
        batch.create_index(
            "ix_execution_steps_invocation_fingerprint",
            ["invocation_fingerprint"],
        )

    # --- extend approvals ----------------------------------------------
    with op.batch_alter_table("approvals", schema=None) as batch:
        batch.add_column(
            sa.Column(
                "invocation_fingerprint", sa.String(length=128), nullable=True
            )
        )
        batch.add_column(
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch.create_index(
            "ix_approvals_invocation_fingerprint", ["invocation_fingerprint"]
        )
        batch.create_index("ix_approvals_expires_at", ["expires_at"])


def downgrade() -> None:
    with op.batch_alter_table("approvals", schema=None) as batch:
        batch.drop_index("ix_approvals_expires_at")
        batch.drop_index("ix_approvals_invocation_fingerprint")
        batch.drop_column("expires_at")
        batch.drop_column("invocation_fingerprint")

    with op.batch_alter_table("execution_steps", schema=None) as batch:
        batch.drop_index("ix_execution_steps_invocation_fingerprint")
        batch.drop_index("ix_execution_steps_observation_status")
        batch.drop_index("ix_execution_steps_plan_step_id")
        batch.drop_index("ix_execution_steps_plan_id")
        batch.drop_column("invocation_fingerprint")
        batch.drop_column("attempt_number")
        batch.drop_column("duration_ms")
        batch.drop_column("scope")
        batch.drop_column("risk_level")
        batch.drop_column("verification_summary")
        batch.drop_column("verification_status")
        batch.drop_column("evidence_json")
        batch.drop_column("observation_status")
        batch.drop_column("plan_step_id")
        batch.drop_column("plan_id")

    op.drop_table("recovery_checkpoints")
    op.drop_table("task_events")
    op.drop_table("agent_plan_steps")
    op.drop_table("agent_plans")