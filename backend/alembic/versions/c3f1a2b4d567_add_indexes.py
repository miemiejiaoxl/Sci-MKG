"""add indexes for query performance

Revision ID: c3f1a2b4d567
Revises: 8a81baeb7571
Create Date: 2026-05-21
"""
from alembic import op

revision = "c3f1a2b4d567"
down_revision = "8a81baeb7571"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index("ix_batch_files_batch_id", "batch_files", ["batch_id"])
    op.create_index("ix_batch_files_file_id", "batch_files", ["file_id"])
    op.create_index("ix_batch_files_status", "batch_files", ["status"])
    op.create_index("ix_project_sources_project_id", "project_sources", ["project_id"])
    op.create_index("ix_project_sources_file_id", "project_sources", ["file_id"])
    op.create_index("ix_batches_status", "batches", ["status"])


def downgrade():
    op.drop_index("ix_batches_status", "batches")
    op.drop_index("ix_project_sources_file_id", "project_sources")
    op.drop_index("ix_project_sources_project_id", "project_sources")
    op.drop_index("ix_batch_files_status", "batch_files")
    op.drop_index("ix_batch_files_file_id", "batch_files")
    op.drop_index("ix_batch_files_batch_id", "batch_files")
