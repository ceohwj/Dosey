"""Add nullable pgvector embedding column and dimension check to knowledge_chunk.

Revision ID: 927a1b2c3d4e
Revises: 926a1b2c3d4e
Create Date: 2026-12-01 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import VECTOR

revision: str = "927a1b2c3d4e"
down_revision: str | Sequence[str] | None = "926a1b2c3d4e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("knowledge_chunk", sa.Column("embedding", VECTOR(), nullable=True))
    op.create_check_constraint(
        "chk_knowledge_chunk_embedding_dimension",
        "knowledge_chunk",
        "embedding IS NULL OR vector_dims(embedding) BETWEEN 1 AND 2000",
    )


def downgrade() -> None:
    op.drop_constraint("chk_knowledge_chunk_embedding_dimension", "knowledge_chunk", type_="check")
    op.drop_column("knowledge_chunk", "embedding")
