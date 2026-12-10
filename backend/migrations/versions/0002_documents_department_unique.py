"""documents: department required (default 'general'); unique on (department, filename)

Revision ID: 0002
Revises: 0001
"""
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("UPDATE documents SET department = 'general' WHERE department IS NULL")
    op.alter_column(
        "documents", "department",
        existing_type=sa.String(100), nullable=False, server_default="general",
    )
    op.drop_constraint("documents_filename_key", "documents", type_="unique")
    op.create_unique_constraint(
        "uq_documents_department_filename", "documents", ["department", "filename"]
    )


def downgrade() -> None:
    # Fails if two departments now share a filename; resolve those rows first.
    op.drop_constraint("uq_documents_department_filename", "documents", type_="unique")
    op.create_unique_constraint("documents_filename_key", "documents", ["filename"])
    op.alter_column(
        "documents", "department",
        existing_type=sa.String(100), nullable=True, server_default=None,
    )
