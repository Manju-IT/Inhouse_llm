"""Phase 4: filesystem search and document intelligence.

Revision ID: 0004_phase4_filesystem
Revises: 0003_phase3_agent
Create Date: 2025-01-04 00:00:00

Additive: creates four tables, an FTS5 virtual table (external-content
mode with sync triggers), and their indexes.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0004_phase4_filesystem"
down_revision = "0003_phase3_agent"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # --- search_roots ---------------------------------------------------
    op.create_table(
        "search_roots",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("path", sa.String(length=2000), nullable=False),
        sa.Column("label", sa.String(length=200), nullable=True),
        sa.Column(
            "enabled", sa.Boolean(), nullable=False, server_default=sa.text("1")
        ),
        sa.Column(
            "recursive", sa.Boolean(), nullable=False, server_default=sa.text("1")
        ),
        sa.Column(
            "follow_symlinks",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "include_hidden",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "priority", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column("include_extensions", sa.JSON(), nullable=True),
        sa.Column("exclude_directories", sa.JSON(), nullable=True),
        sa.Column("exclude_extensions", sa.JSON(), nullable=True),
        sa.Column("extra", sa.JSON(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_search_roots_path", "search_roots", ["path"], unique=True)
    op.create_index("ix_search_roots_enabled", "search_roots", ["enabled"])

    # --- indexed_files --------------------------------------------------
    op.create_table(
        "indexed_files",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "search_root_id",
            sa.Integer(),
            sa.ForeignKey("search_roots.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("path", sa.String(length=2000), nullable=False),
        sa.Column("filename", sa.String(length=500), nullable=False),
        sa.Column(
            "extension", sa.String(length=32), nullable=False, server_default=""
        ),
        sa.Column(
            "size_bytes", sa.BigInteger(), nullable=False, server_default="0"
        ),
        sa.Column("modified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("file_kind", sa.String(length=32), nullable=False),
        sa.Column("document_kind", sa.String(length=32), nullable=False),
        sa.Column("file_fingerprint", sa.String(length=64), nullable=True),
        sa.Column("extracted_text_hash", sa.String(length=64), nullable=True),
        sa.Column(
            "status",
            sa.String(length=32),
            nullable=False,
            server_default="pending",
        ),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("extraction_status", sa.String(length=32), nullable=True),
        sa.Column("language", sa.String(length=32), nullable=True),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("sheet_count", sa.Integer(), nullable=True),
        sa.Column("slide_count", sa.Integer(), nullable=True),
        sa.Column(
            "chunk_count", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "word_count", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "char_count", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "truncated",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("last_indexed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("discovered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("path", name="uq_indexed_files_path"),
    )
    op.create_index(
        "ix_indexed_files_search_root_id", "indexed_files", ["search_root_id"]
    )
    op.create_index("ix_indexed_files_path", "indexed_files", ["path"])
    op.create_index(
        "ix_indexed_files_filename", "indexed_files", ["filename"]
    )
    op.create_index(
        "ix_indexed_files_extension", "indexed_files", ["extension"]
    )
    op.create_index(
        "ix_indexed_files_modified_at", "indexed_files", ["modified_at"]
    )
    op.create_index(
        "ix_indexed_files_file_kind", "indexed_files", ["file_kind"]
    )
    op.create_index(
        "ix_indexed_files_document_kind", "indexed_files", ["document_kind"]
    )
    op.create_index(
        "ix_indexed_files_status", "indexed_files", ["status"]
    )
    op.create_index(
        "ix_indexed_files_file_fingerprint",
        "indexed_files",
        ["file_fingerprint"],
    )
    op.create_index(
        "ix_indexed_files_last_indexed_at",
        "indexed_files",
        ["last_indexed_at"],
    )
    op.create_index(
        "ix_indexed_files_discovered_at",
        "indexed_files",
        ["discovered_at"],
    )
    op.create_index(
        "ix_indexed_files_created_at",
        "indexed_files",
        ["created_at"],
    )

    # --- file_chunks ----------------------------------------------------
    op.create_table(
        "file_chunks",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "file_id",
            sa.Integer(),
            sa.ForeignKey("indexed_files.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("location_label", sa.String(length=200), nullable=True),
        sa.Column(
            "char_start", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "char_end", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "token_estimate", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "file_id", "chunk_index", name="uq_file_chunks_file_chunk"
        ),
    )
    op.create_index("ix_file_chunks_file_id", "file_chunks", ["file_id"])
    op.create_index("ix_file_chunks_created_at", "file_chunks", ["created_at"])

    # --- FTS5 virtual table (external content mode) ---------------------
    # External-content mode: file_chunks is the source of truth; FTS5
    # indexes text via triggers. The application NEVER writes to
    # file_chunks_fts directly.
    op.execute(
        """
        CREATE VIRTUAL TABLE file_chunks_fts USING fts5(
            text,
            content='file_chunks',
            content_rowid='id',
            tokenize='porter unicode61'
        );
        """
    )
    op.execute(
        """
        CREATE TRIGGER file_chunks_ai AFTER INSERT ON file_chunks BEGIN
            INSERT INTO file_chunks_fts(rowid, text)
            VALUES (new.id, new.text);
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER file_chunks_ad AFTER DELETE ON file_chunks BEGIN
            INSERT INTO file_chunks_fts(file_chunks_fts, rowid, text)
            VALUES ('delete', old.id, old.text);
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER file_chunks_au AFTER UPDATE ON file_chunks BEGIN
            INSERT INTO file_chunks_fts(file_chunks_fts, rowid, text)
            VALUES ('delete', old.id, old.text);
            INSERT INTO file_chunks_fts(rowid, text)
            VALUES (new.id, new.text);
        END;
        """
    )

    # --- index_runs -----------------------------------------------------
    op.create_table(
        "index_runs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "status",
            sa.String(length=32),
            nullable=False,
            server_default="running",
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "total_files", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "processed_files", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "indexed_count", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "skipped_count", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "failed_count", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "deleted_count", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "total_bytes", sa.BigInteger(), nullable=False, server_default="0"
        ),
        sa.Column(
            "processed_bytes", sa.BigInteger(), nullable=False, server_default="0"
        ),
        sa.Column(
            "chunks_written", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column("current_path", sa.String(length=2000), nullable=True),
        sa.Column(
            "cancel_requested",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("error", sa.Text(), nullable=True),
    )
    op.create_index("ix_index_runs_status", "index_runs", ["status"])
    op.create_index(
        "ix_index_runs_started_at", "index_runs", ["started_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_index_runs_started_at", table_name="index_runs")
    op.drop_index("ix_index_runs_status", table_name="index_runs")
    op.drop_table("index_runs")

    op.execute("DROP TRIGGER IF EXISTS file_chunks_au;")
    op.execute("DROP TRIGGER IF EXISTS file_chunks_ad;")
    op.execute("DROP TRIGGER IF EXISTS file_chunks_ai;")
    op.execute("DROP TABLE IF EXISTS file_chunks_fts;")

    op.drop_index("ix_file_chunks_created_at", table_name="file_chunks")
    op.drop_index("ix_file_chunks_file_id", table_name="file_chunks")
    op.drop_table("file_chunks")

    for index in (
        "ix_indexed_files_created_at",
        "ix_indexed_files_discovered_at",
        "ix_indexed_files_last_indexed_at",
        "ix_indexed_files_file_fingerprint",
        "ix_indexed_files_status",
        "ix_indexed_files_document_kind",
        "ix_indexed_files_file_kind",
        "ix_indexed_files_modified_at",
        "ix_indexed_files_extension",
        "ix_indexed_files_filename",
        "ix_indexed_files_path",
        "ix_indexed_files_search_root_id",
    ):
        op.drop_index(index, table_name="indexed_files")
    op.drop_table("indexed_files")

    op.drop_index("ix_search_roots_enabled", table_name="search_roots")
    op.drop_index("ix_search_roots_path", table_name="search_roots")
    op.drop_table("search_roots")