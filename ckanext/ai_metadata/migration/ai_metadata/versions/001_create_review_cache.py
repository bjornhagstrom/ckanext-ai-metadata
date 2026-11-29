"""Create the table of cached AI reviews.

The first migration of ckanext-ai-metadata (0.3.0). It was ckanext-metadata-assistant until then, and that extension's
migrations are not carried over.

Revision ID: ai_metadata_001
Revises:
"""

from alembic import op
import sqlalchemy as sa


revision = "ai_metadata_001"
down_revision = None
branch_labels = None
depends_on = None

TABLE = "ai_metadata_review_cache"


def upgrade():
    op.create_table(
        TABLE,
        sa.Column("digest", sa.String(length=64), nullable=False),
        sa.Column("package_id", sa.String(length=36), nullable=False),
        sa.Column("result", sa.Text(), nullable=False),
        sa.Column("created", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("digest"),
    )
    op.create_index("idx_ai_metadata_review_cache_package", TABLE, ["package_id"])


def downgrade():
    op.drop_index("idx_ai_metadata_review_cache_package", table_name=TABLE)
    op.drop_table(TABLE)
