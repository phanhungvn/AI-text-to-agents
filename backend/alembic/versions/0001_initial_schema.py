"""Initial schema: users, sessions, messages, tool runs, artifacts, audit, limits.

The revision builds from ``Base.metadata`` so the migration and the ORM mapping
cannot drift apart.
"""
from __future__ import annotations

from alembic import op

from app.db import Base
import app.models  # noqa: F401

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind)


def downgrade() -> None:
    bind = op.get_bind()
    Base.metadata.drop_all(bind)
