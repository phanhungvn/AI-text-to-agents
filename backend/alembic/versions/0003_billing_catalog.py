"""Billing, site settings, model catalogue and token accounting tables.

``0001`` builds from ``Base.metadata``, so a fresh database already has these tables
by the time the revision below runs; ``checkfirst`` keeps both paths working.
``users.plan_id`` is added only when it is missing, because on a fresh database the
column arrives with the table itself.
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

from app.db import Base
import app.models  # noqa: F401

revision = "0003_billing_catalog"
down_revision = "0002_ai_config"
branch_labels = None
depends_on = None

NEW_TABLES = ("plans", "coupons", "site_settings", "ai_models", "usage_events")


def _has_column(table: str, column: str) -> bool:
    bind = op.get_bind()
    return column in {c["name"] for c in sa.inspect(bind).get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()
    for name in NEW_TABLES:
        Base.metadata.tables[name].create(bind, checkfirst=True)
    if not _has_column("users", "plan_id"):
        op.add_column(
            "users",
            sa.Column("plan_id", sa.String(32), sa.ForeignKey("plans.id", ondelete="SET NULL")),
        )
        op.create_index("ix_users_plan_id", "users", ["plan_id"])


def downgrade() -> None:
    bind = op.get_bind()
    if _has_column("users", "plan_id"):
        op.drop_index("ix_users_plan_id", table_name="users")
        op.drop_column("users", "plan_id")
    for name in reversed(NEW_TABLES):
        Base.metadata.tables[name].drop(bind, checkfirst=True)
