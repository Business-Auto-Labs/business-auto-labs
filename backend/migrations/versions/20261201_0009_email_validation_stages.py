"""Store syntax, domain, MX, and risk results independently."""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision = "20261201_0009"
down_revision = "20261130_0008"
branch_labels = None
depends_on = None


STAGE_COLUMNS = (
    ("syntax_status", sa.String(length=24), "not_checked"),
    ("domain_status", sa.String(length=24), "not_checked"),
    ("mx_status", sa.String(length=24), "not_checked"),
    ("risk_status", sa.String(length=24), "not_checked"),
    ("mailbox_status", sa.String(length=24), "not_checked"),
)
INDEXES = (
    ("ix_email_verifications_status", ["status"]),
    ("ix_email_verifications_syntax_status", ["syntax_status"]),
    ("ix_email_verifications_domain_status", ["domain_status"]),
    ("ix_email_verifications_mx_status", ["mx_status"]),
    ("ix_email_verifications_risk_status", ["risk_status"]),
)


def upgrade() -> None:
    bind = op.get_bind()
    if "email_verifications" not in inspect(bind).get_table_names():
        raise RuntimeError("The Phase 2 email_verifications table is required before Phase 6.")

    existing_columns = {column["name"] for column in inspect(bind).get_columns("email_verifications")}
    for name, column_type, default in STAGE_COLUMNS:
        if name not in existing_columns:
            op.add_column(
                "email_verifications",
                sa.Column(name, column_type, nullable=False, server_default=default),
            )
    if "dns_records" not in existing_columns:
        op.add_column(
            "email_verifications",
            sa.Column("dns_records", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        )

    existing_indexes = {index["name"] for index in inspect(bind).get_indexes("email_verifications")}
    for name, columns in INDEXES:
        if name not in existing_indexes:
            op.create_index(name, "email_verifications", columns, unique=False)


def downgrade() -> None:
    raise RuntimeError(
        "Phase 6 validation history is forward-only. Restore a verified database backup to reverse it."
    )
