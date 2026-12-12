"""Persist public website email discoveries, jobs, cache, and rate state."""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision = "20261130_0008"
down_revision = "20261128_0007"
branch_labels = None
depends_on = None


def _create_table_if_missing(bind, name: str, *items) -> None:
    if name not in inspect(bind).get_table_names():
        op.create_table(name, *items)


def _create_index_if_missing(bind, name: str, table: str, columns: list[str]) -> None:
    existing = {item["name"] for item in inspect(bind).get_indexes(table)}
    if name not in existing:
        op.create_index(name, table, columns)


def upgrade() -> None:
    bind = op.get_bind()
    _create_table_if_missing(
        bind,
        "email_discovery_jobs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="SET NULL")),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("requested_businesses", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("businesses_processed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("websites_accessed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("emails_discovered", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("businesses_without_email", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failed_website_requests", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cached_lookups", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("request_snapshot", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("error_message", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "requested_businesses >= 0 AND businesses_processed >= 0 AND websites_accessed >= 0 "
            "AND emails_discovered >= 0 AND businesses_without_email >= 0 "
            "AND failed_website_requests >= 0 AND cached_lookups >= 0",
            name="ck_email_discovery_job_counts_nonnegative",
        ),
        sa.CheckConstraint(
            "status IN ('queued','running','completed','completed_with_errors','failed')",
            name="ck_email_discovery_job_status",
        ),
    )
    _create_index_if_missing(bind, "ix_email_discovery_jobs_organization_id", "email_discovery_jobs", ["organization_id"])
    _create_index_if_missing(bind, "ix_email_discovery_jobs_org_created", "email_discovery_jobs", ["organization_id", "created_at"])
    _create_index_if_missing(bind, "ix_email_discovery_jobs_status_created", "email_discovery_jobs", ["status", "created_at"])

    _create_table_if_missing(
        bind,
        "email_discovery_attempts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("job_id", sa.Integer(), sa.ForeignKey("email_discovery_jobs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("lead_id", sa.Integer(), sa.ForeignKey("leads.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("website_url", sa.Text()),
        sa.Column("pages_checked", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("emails_found", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("was_cached", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("error_reason", sa.Text()),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("pages_checked >= 0 AND emails_found >= 0", name="ck_email_discovery_attempt_counts"),
        sa.CheckConstraint(
            "status IN ('found','no_email','failed','blocked')",
            name="ck_email_discovery_attempt_status",
        ),
    )
    _create_index_if_missing(bind, "ix_email_discovery_attempts_job_id", "email_discovery_attempts", ["job_id"])
    _create_index_if_missing(bind, "ix_email_discovery_attempts_lead_id", "email_discovery_attempts", ["lead_id"])
    _create_index_if_missing(bind, "ix_email_discovery_attempts_job_status", "email_discovery_attempts", ["job_id", "status"])

    _create_table_if_missing(
        bind,
        "public_business_emails",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("lead_id", sa.Integer(), sa.ForeignKey("leads.id", ondelete="CASCADE"), nullable=False),
        sa.Column("email_address", sa.String(320), nullable=False),
        sa.Column("normalized_email", sa.String(320), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("discovered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("email_type", sa.String(40)),
        sa.Column("extraction_method", sa.String(60), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("lead_id", "normalized_email", name="uq_public_business_email_lead"),
    )
    _create_index_if_missing(bind, "ix_public_business_emails_lead_id", "public_business_emails", ["lead_id"])
    _create_index_if_missing(bind, "ix_public_business_emails_discovered", "public_business_emails", ["discovered_at"])
    _create_index_if_missing(bind, "ix_public_business_emails_normalized", "public_business_emails", ["normalized_email"])

    _create_table_if_missing(
        bind,
        "email_discovery_cache",
        sa.Column("cache_key", sa.String(64), primary_key=True),
        sa.Column("canonical_url", sa.String(1024), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("results", sa.JSON(), nullable=False),
        sa.Column("error_message", sa.Text()),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    _create_index_if_missing(bind, "ix_email_discovery_cache_expires_at", "email_discovery_cache", ["expires_at"])

    _create_table_if_missing(
        bind,
        "website_domain_rate_limits",
        sa.Column("hostname", sa.String(253), primary_key=True),
        sa.Column("last_request_at", sa.DateTime(timezone=True)),
    )


def downgrade() -> None:
    bind = op.get_bind()
    for name in (
        "email_discovery_attempts",
        "email_discovery_cache",
        "public_business_emails",
        "email_discovery_jobs",
        "website_domain_rate_limits",
    ):
        if name in inspect(bind).get_table_names():
            op.drop_table(name)
