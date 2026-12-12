"""Phase 4: chunk embeddings for optional semantic search.

Revision ID: 0005_phase4_semantic
Revises: 0004_phase4_filesystem
Create Date: 2025-01-04 00:00:01

Additive: creates one table and its indexes. The table is empty until
the user enables semantic search and triggers an embedding pass.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0005_phase4_semantic"
down_revision = "0004_phase4_filesystem"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "chunk_embeddings",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "chunk_id",
            sa.Integer(),
            sa.ForeignKey("file_chunks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("model", sa.String(length=200), nullable=False),
        sa.Column("dimension", sa.Integer(), nullable=False),
        sa.Column("vector", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("chunk_id", name="uq_chunk_embeddings_chunk_id"),
    )
    op.create_index(
        "ix_chunk_embeddings_model", "chunk_embeddings", ["model"]
    )
    op.create_index(
        "ix_chunk_embeddings_created_at", "chunk_embeddings", ["created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_chunk_embeddings_created_at", table_name="chunk_embeddings")
    op.drop_index("ix_chunk_embeddings_model", table_name="chunk_embeddings")
    op.drop_table("chunk_embeddings")