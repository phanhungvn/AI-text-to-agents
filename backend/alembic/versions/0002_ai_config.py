"""AI provider settings table.

``0001`` builds from ``Base.metadata``, so a fresh database already has this table by
the time the revision below runs; ``checkfirst`` keeps both paths working.
"""
from __future__ import annotations

from alembic import op

from app.db import Base
import app.models  # noqa: F401

revision = "0002_ai_config"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    Base.metadata.tables["ai_config"].create(op.get_bind(), checkfirst=True)


def downgrade() -> None:
    Base.metadata.tables["ai_config"].drop(op.get_bind(), checkfirst=True)
