"""Add editable, provider-neutral niche and geography configuration."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy import func, inspect, select


revision = "20261126_0003"
down_revision = "20261124_0002"
branch_labels = None
depends_on = None


NICHES = [
    ("coaching-institutes", "Coaching institutes", "Education and test preparation businesses.", ["coaching institute", "coaching center", "tuition center"], ["test preparation", "exam coaching", "training institute"], ["education", "test preparation"]),
    ("restaurants", "Restaurants", "Restaurants and dining businesses.", ["restaurant", "dining", "food service"], ["eatery", "family restaurant", "fine dining"], ["restaurant", "food service"]),
    ("cafes", "Cafes", "Cafes, coffee shops, and casual beverage businesses.", ["cafe", "coffee shop", "coffee house"], ["tea house", "espresso bar", "breakfast cafe"], ["cafe", "coffee shop"]),
    ("real-estate-agencies", "Real estate agencies", "Residential and commercial real estate agencies.", ["real estate agency", "real estate agent", "property broker"], ["estate agency", "property consultant", "realtor"], ["real estate", "property services"]),
    ("dental-clinics", "Dental clinics", "Dental practices and oral health clinics.", ["dental clinic", "dentist", "dental office"], ["orthodontist", "oral health clinic", "family dentist"], ["dental clinic", "dentistry"]),
    ("gyms", "Gyms", "Fitness centers, gyms, and strength-training facilities.", ["gym", "fitness center", "fitness club"], ["health club", "strength training", "personal training"], ["gym", "fitness"]),
    ("salons", "Salons", "Hair, beauty, and personal-care salons.", ["salon", "hair salon", "beauty salon"], ["barber shop", "nail salon", "beauty studio"], ["salon", "personal care"]),
    ("gaming-cafes", "Gaming cafes", "Gaming cafes, esports lounges, and PC gaming venues.", ["gaming cafe", "internet cafe gaming", "esports lounge"], ["PC gaming cafe", "LAN gaming center", "gaming lounge"], ["gaming cafe", "esports"]),
    ("marketing-agencies", "Marketing agencies", "Marketing, advertising, and digital agencies.", ["marketing agency", "digital marketing agency", "advertising agency"], ["SEO agency", "creative agency", "growth marketing"], ["marketing agency", "advertising"]),
    ("e-commerce-businesses", "E-commerce businesses", "Businesses primarily selling products online.", ["e-commerce business", "online store", "online retailer"], ["web shop", "internet retailer", "direct-to-consumer brand"], ["e-commerce", "online retail"]),
    ("wholesalers-and-distributors", "Wholesalers and distributors", "Wholesale suppliers and product distributors.", ["wholesaler", "distributor", "wholesale supplier"], ["trade supplier", "bulk supplier", "distribution company"], ["wholesale", "distribution"]),
    ("other-businesses", "Other businesses", "Businesses that do not fit another configured niche.", ["local business", "small business"], ["independent business", "business services"], ["other"]),
]

COUNTRIES = [
    ("IN", "India", "en-IN"),
    ("US", "United States", "en-US"),
    ("GB", "United Kingdom", "en-GB"),
    ("CA", "Canada", "en-CA"),
    ("AU", "Australia", "en-AU"),
]


def _add_columns(table_name: str, columns: list[sa.Column[Any]]) -> None:
    existing = {item["name"] for item in inspect(op.get_bind()).get_columns(table_name)}
    missing = [column for column in columns if column.name not in existing]
    if missing:
        with op.batch_alter_table(table_name) as batch:
            for column in missing:
                batch.add_column(column)


def _ensure_index(table: str, name: str, columns: list[str]) -> None:
    if name not in {item["name"] for item in inspect(op.get_bind()).get_indexes(table)}:
        op.create_index(name, table, columns)


def _seed_catalog(bind: sa.Connection) -> None:
    now = datetime.now(timezone.utc)
    organizations = sa.table(
        "organizations",
        sa.column("id", sa.Integer),
        sa.column("name", sa.String),
        sa.column("slug", sa.String),
        sa.column("timezone", sa.String),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    org_id = bind.scalar(select(organizations.c.id).where(
        organizations.c.slug == "business-automation-labs-workspace"
    ))
    if org_id is None:
        bind.execute(sa.insert(organizations).values(
            name="Business Automation Labs",
            slug="business-automation-labs-workspace",
            timezone="UTC",
            created_at=now,
            updated_at=now,
        ))
        org_id = bind.scalar(select(organizations.c.id).where(
            organizations.c.slug == "business-automation-labs-workspace"
        ))

    niches = sa.table(
        "niches",
        sa.column("id", sa.Integer),
        sa.column("name", sa.String),
        sa.column("slug", sa.String),
        sa.column("description", sa.Text),
        sa.column("search_keywords", sa.JSON),
        sa.column("alternative_terms", sa.JSON),
        sa.column("business_categories", sa.JSON),
        sa.column("qualification_criteria", sa.JSON),
        sa.column("custom_fields", sa.JSON),
        sa.column("is_active", sa.Boolean),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    niche_ids: list[int] = []
    for slug, name, description, keywords, alternatives, categories in NICHES:
        row = bind.execute(select(niches).where(
            sa.or_(func.lower(niches.c.slug) == slug, func.lower(niches.c.name) == name.lower())
        )).mappings().first()
        if row is None:
            bind.execute(sa.insert(niches).values(
                name=name,
                slug=slug,
                description=description,
                search_keywords=keywords,
                alternative_terms=alternatives,
                business_categories=categories,
                qualification_criteria={},
                custom_fields=[],
                is_active=True,
                created_at=now,
                updated_at=now,
            ))
            niche_id = bind.scalar(select(niches.c.id).where(func.lower(niches.c.slug) == slug))
        else:
            niche_id = row["id"]
            updates: dict[str, Any] = {}
            if not row["description"]:
                updates["description"] = description
            for key, value in (
                ("search_keywords", keywords),
                ("alternative_terms", alternatives),
                ("business_categories", categories),
            ):
                if not row[key]:
                    updates[key] = value
            if updates:
                updates["updated_at"] = now
                bind.execute(sa.update(niches).where(niches.c.id == niche_id).values(**updates))
        niche_ids.append(niche_id)

    countries = sa.table(
        "countries",
        sa.column("id", sa.Integer),
        sa.column("name", sa.String),
        sa.column("code", sa.String),
        sa.column("default_language", sa.String),
        sa.column("search_configuration", sa.JSON),
        sa.column("is_active", sa.Boolean),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    country_ids: dict[str, int] = {}
    for code, name, language in COUNTRIES:
        row = bind.execute(select(countries).where(
            sa.or_(func.upper(countries.c.code) == code, func.lower(countries.c.name) == name.lower())
        )).mappings().first()
        if row is None:
            bind.execute(sa.insert(countries).values(
                name=name,
                code=code,
                default_language=language,
                search_configuration={},
                is_active=True,
                created_at=now,
                updated_at=now,
            ))
            country_id = bind.scalar(select(countries.c.id).where(func.upper(countries.c.code) == code))
        else:
            country_id = row["id"]
            updates = {}
            if not row["default_language"]:
                updates["default_language"] = language
            if not row["search_configuration"]:
                updates["search_configuration"] = {}
            if updates:
                updates["updated_at"] = now
                bind.execute(sa.update(countries).where(countries.c.id == country_id).values(**updates))
        country_ids[code] = country_id

    organization_niches = sa.table(
        "organization_niches",
        sa.column("id", sa.Integer),
        sa.column("organization_id", sa.Integer),
        sa.column("niche_id", sa.Integer),
        sa.column("is_active", sa.Boolean),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    for niche_id in niche_ids:
        linked = bind.scalar(select(organization_niches.c.id).where(
            organization_niches.c.organization_id == org_id,
            organization_niches.c.niche_id == niche_id,
        ))
        if linked is None:
            bind.execute(sa.insert(organization_niches).values(
                organization_id=org_id,
                niche_id=niche_id,
                is_active=True,
                created_at=now,
                updated_at=now,
            ))

    regions = sa.table(
        "regions",
        sa.column("id", sa.Integer),
        sa.column("country_id", sa.Integer),
        sa.column("name", sa.String),
        sa.column("region_type", sa.String),
        sa.column("is_active", sa.Boolean),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    us_id = country_ids["US"]
    region_id = bind.scalar(select(regions.c.id).where(
        regions.c.country_id == us_id,
        func.lower(regions.c.name) == "california",
    ))
    if region_id is None:
        bind.execute(sa.insert(regions).values(
            country_id=us_id,
            name="California",
            region_type="state",
            is_active=True,
            created_at=now,
            updated_at=now,
        ))
        region_id = bind.scalar(select(regions.c.id).where(
            regions.c.country_id == us_id,
            func.lower(regions.c.name) == "california",
        ))

    cities = sa.table(
        "cities",
        sa.column("id", sa.Integer),
        sa.column("region_id", sa.Integer),
        sa.column("name", sa.String),
        sa.column("is_active", sa.Boolean),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    city_id = bind.scalar(select(cities.c.id).where(
        cities.c.region_id == region_id,
        func.lower(cities.c.name) == "los angeles",
    ))
    if city_id is None:
        bind.execute(sa.insert(cities).values(
            region_id=region_id,
            name="Los Angeles",
            is_active=True,
            created_at=now,
            updated_at=now,
        ))


def upgrade() -> None:
    _add_columns("niches", [
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("search_keywords", sa.JSON(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column("alternative_terms", sa.JSON(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column("business_categories", sa.JSON(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column("qualification_criteria", sa.JSON(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("custom_fields", sa.JSON(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
    ])
    _add_columns("countries", [
        sa.Column("default_language", sa.String(length=35), server_default="en", nullable=False),
        sa.Column("search_configuration", sa.JSON(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
    ])
    _add_columns("regions", [
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
    ])
    _add_columns("cities", [
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
    ])

    _ensure_index("niches", "ix_niches_active_name", ["is_active", "name"])
    _ensure_index("countries", "ix_countries_active_name", ["is_active", "name"])
    _ensure_index("regions", "ix_regions_country_active", ["country_id", "is_active", "name"])
    _ensure_index("cities", "ix_cities_region_active", ["region_id", "is_active", "name"])
    _ensure_index(
        "search_configurations",
        "ix_search_configs_org_active_name",
        ["organization_id", "is_active", "name"],
    )

    _seed_catalog(op.get_bind())


def downgrade() -> None:
    raise RuntimeError(
        "Phase 3 configuration migration is forward-only to preserve catalog references. "
        "Restore a verified database backup to reverse it."
    )