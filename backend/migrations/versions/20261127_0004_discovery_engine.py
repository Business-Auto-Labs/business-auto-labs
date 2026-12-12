"""Add bounded OSM discovery, provenance, and CSV import job storage."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect, select


revision = "20261127_0004"
down_revision = "20261126_0003"
branch_labels = None
depends_on = None


OSM_TAGS: dict[str, list[dict[str, str]]] = {
    "cafes": [{"key": "amenity", "value": "cafe"}],
    "restaurants": [{"key": "amenity", "value": "restaurant"}],
    "gyms": [
        {"key": "leisure", "value": "fitness_centre"},
        {"key": "leisure", "value": "sports_centre"},
    ],
    "dental-clinics": [{"key": "healthcare", "value": "dentist"}],
    "coaching-institutes": [
        {"key": "amenity", "value": "college"},
        {"key": "amenity", "value": "language_school"},
        {"key": "office", "value": "educational_institution"},
    ],
    "salons": [
        {"key": "shop", "value": "hairdresser"},
        {"key": "shop", "value": "beauty"},
    ],
    "gaming-cafes": [{"key": "amenity", "value": "internet_cafe"}],
    "real-estate-agencies": [{"key": "office", "value": "estate_agent"}],
    "marketing-agencies": [{"key": "office", "value": "advertising_agency"}],
    "wholesalers-and-distributors": [{"key": "shop", "value": "wholesale"}],
    "e-commerce-businesses": [],
    "other-businesses": [],
}


def _add_columns(table_name: str, columns: list[sa.Column[Any]]) -> None:
    existing = {column["name"] for column in inspect(op.get_bind()).get_columns(table_name)}
    missing = [column for column in columns if column.name not in existing]
    if missing:
        with op.batch_alter_table(table_name) as batch:
            for column in missing:
                batch.add_column(column)


def _create_index(name: str, table: str, columns: list[str], **kwargs: Any) -> None:
    if name not in {item["name"] for item in inspect(op.get_bind()).get_indexes(table)}:
        op.create_index(name, table, columns, **kwargs)


def _ensure_check(table: str, name: str, expression: str) -> None:
    existing = {item["name"] for item in inspect(op.get_bind()).get_check_constraints(table)}
    if name not in existing:
        with op.batch_alter_table(table) as batch:
            batch.create_check_constraint(name, expression)


def _seed_sources_and_tags(bind: sa.Connection) -> None:
    now = datetime.now(timezone.utc)
    data_sources = sa.table(
        "data_sources",
        sa.column("id", sa.Integer),
        sa.column("name", sa.String),
        sa.column("base_url", sa.String),
        sa.column("source_kind", sa.String),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    for name, base_url, kind in (
        ("OpenStreetMap Overpass", "https://overpass-api.de/api/interpreter", "open_data"),
        ("CSV Import", None, "csv"),
    ):
        if bind.scalar(select(data_sources.c.id).where(data_sources.c.name == name)) is None:
            bind.execute(sa.insert(data_sources).values(
                name=name, base_url=base_url, source_kind=kind,
                created_at=now, updated_at=now,
            ))

    niches = sa.table(
        "niches", sa.column("id", sa.Integer), sa.column("slug", sa.String),
        sa.column("osm_tag_filters", sa.JSON), sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    for slug, tags in OSM_TAGS.items():
        row = bind.execute(select(niches).where(niches.c.slug == slug)).mappings().first()
        if row is not None and not row["osm_tag_filters"]:
            bind.execute(sa.update(niches).where(niches.c.id == row["id"]).values(
                osm_tag_filters=tags, updated_at=now,
            ))


def upgrade() -> None:
    _add_columns("niches", [
        sa.Column("osm_tag_filters", sa.JSON(), server_default=sa.text("'[]'"), nullable=False),
    ])
    for table in ("countries", "regions", "cities"):
        _add_columns(table, [sa.Column("overpass_area_id", sa.BigInteger(), nullable=True)])
    _add_columns("leads", [
        sa.Column("latitude", sa.Float(), nullable=True),
        sa.Column("longitude", sa.Float(), nullable=True),
    ])
    _add_columns("lead_sources", [sa.Column("source_record_id", sa.String(length=160), nullable=True)])
    _add_columns("scraping_jobs", [
        sa.Column("query_text", sa.Text(), nullable=True),
        sa.Column("query_hash", sa.String(length=64), nullable=True),
        sa.Column("request_snapshot", sa.JSON(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("max_results", sa.Integer(), nullable=True),
        sa.Column("discovered_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("duplicates_skipped", sa.Integer(), server_default="0", nullable=False),
        sa.Column("records_imported", sa.Integer(), server_default="0", nullable=False),
        sa.Column("failed_records", sa.Integer(), server_default="0", nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("was_cached", sa.Boolean(), server_default=sa.false(), nullable=False),
    ])

    for name, table in (("discovery_query_cache", "discovery_query_cache"), ("discovery_provider_state", "discovery_provider_state")):
        if name in inspect(op.get_bind()).get_table_names():
            continue
        if table == "discovery_query_cache":
            op.create_table(
                table,
                sa.Column("query_hash", sa.String(length=64), primary_key=True),
                sa.Column("query_text", sa.Text(), nullable=False),
                sa.Column("results", sa.JSON(), nullable=False),
                sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
                sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            )
            op.create_index("ix_discovery_query_cache_expires_at", table, ["expires_at"])
        else:
            op.create_table(
                table,
                sa.Column("provider_key", sa.String(length=80), primary_key=True),
                sa.Column("last_request_at", sa.DateTime(timezone=True), nullable=True),
            )

    _ensure_check("leads", "ck_leads_latitude_range", "latitude IS NULL OR latitude BETWEEN -90 AND 90")
    _ensure_check("leads", "ck_leads_longitude_range", "longitude IS NULL OR longitude BETWEEN -180 AND 180")
    _ensure_check(
        "scraping_jobs", "ck_scraping_job_counts_nonnegative",
        "discovered_count >= 0 AND duplicates_skipped >= 0 AND records_imported >= 0 AND failed_records >= 0",
    )
    _ensure_check("scraping_jobs", "ck_scraping_job_max_results", "max_results IS NULL OR max_results BETWEEN 1 AND 200")
    _create_index("ix_scraping_jobs_query_hash", "scraping_jobs", ["query_hash"])
    _create_index(
        "uq_lead_source_record", "lead_sources", ["data_source_id", "source_record_id"], unique=True,
        sqlite_where=sa.text("data_source_id IS NOT NULL AND source_record_id IS NOT NULL"),
        postgresql_where=sa.text("data_source_id IS NOT NULL AND source_record_id IS NOT NULL"),
    )
    _seed_sources_and_tags(op.get_bind())


def downgrade() -> None:
    raise RuntimeError(
        "Phase 4 migration is forward-only to preserve discovery history. "
        "Restore a verified database backup to reverse it."
    )
