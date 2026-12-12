"""Align legacy Phase 3 tables with mapped timestamp/provenance fields."""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect


revision = "20261127_0005"
down_revision = "20261127_0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    if "updated_at" not in {column["name"] for column in inspector.get_columns("scraping_jobs")}:
        with op.batch_alter_table("scraping_jobs") as batch:
            batch.add_column(sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True))
        bind.exec_driver_sql(
            "UPDATE scraping_jobs SET updated_at = COALESCE(finished_at, started_at, created_at, CURRENT_TIMESTAMP)"
        )
        with op.batch_alter_table("scraping_jobs") as batch:
            batch.alter_column("updated_at", existing_type=sa.DateTime(timezone=True), nullable=False)

    columns = {column["name"] for column in inspect(bind).get_columns("email_verifications")}
    if "provider_name" not in columns:
        with op.batch_alter_table("email_verifications") as batch:
            batch.add_column(sa.Column("provider_name", sa.String(length=120), nullable=True))


def downgrade() -> None:
    raise RuntimeError(
        "Phase 4 alignment migration is forward-only. Restore a verified database backup to reverse it."
    )
