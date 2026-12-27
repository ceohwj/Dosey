"""Allow nullable prescription columns on chat_session for general chat.

Revision ID: 928a1b2c3d4e
Revises: 927a1b2c3d4e
Create Date: 2026-12-27 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "928a1b2c3d4e"
down_revision: str | Sequence[str] | None = "927a1b2c3d4e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("chat_session", "prescription_id", existing_type=sa.CHAR(length=36), nullable=True)
    op.alter_column("chat_session", "prescription_version_id", existing_type=sa.CHAR(length=36), nullable=True)
    op.create_check_constraint(
        "chk_chat_session_prescription_pair",
        "chat_session",
        "(prescription_id IS NULL AND prescription_version_id IS NULL) "
        "OR (prescription_id IS NOT NULL AND prescription_version_id IS NOT NULL)",
    )


def downgrade() -> None:
    connection = op.get_bind()
    connection.execute(sa.text("LOCK TABLE chat_session IN ACCESS EXCLUSIVE MODE"))
    has_nullable_rows = connection.scalar(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM chat_session WHERE prescription_id IS NULL OR prescription_version_id IS NULL)"
        )
    )
    if has_nullable_rows:
        raise RuntimeError("downgrade cannot restore NOT NULL on chat_session while general chat rows exist")

    op.drop_constraint("chk_chat_session_prescription_pair", "chat_session", type_="check")
    op.alter_column("chat_session", "prescription_version_id", existing_type=sa.CHAR(length=36), nullable=False)
    op.alter_column("chat_session", "prescription_id", existing_type=sa.CHAR(length=36), nullable=False)
