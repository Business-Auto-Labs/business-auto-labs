"""Seed selectable starter regions and cities for the Phase 3 country catalog.

These are configuration records, not leads. City lists are representative starter
locations and can be expanded by administrators in Countries & locations.
"""
from __future__ import annotations

from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op
from sqlalchemy import func, select


revision = "20261128_0006"
down_revision = "20261127_0005"
branch_labels = None
depends_on = None


# Country subdivisions plus commonly targeted cities. This is intentionally a
# starter catalog, not an exhaustive world gazetteer.
GEOGRAPHY: dict[str, tuple[tuple[str, str, tuple[str, ...]], ...]] = {
    "IN": (
        ("Andhra Pradesh", "state", ("Amaravati", "Tirupati", "Vijayawada", "Visakhapatnam")),
        ("Arunachal Pradesh", "state", ("Itanagar",)),
        ("Assam", "state", ("Dibrugarh", "Guwahati")),
        ("Bihar", "state", ("Gaya", "Patna")),
        ("Chhattisgarh", "state", ("Bilaspur", "Raipur")),
        ("Goa", "state", ("Panaji",)),
        ("Gujarat", "state", ("Ahmedabad", "Surat", "Vadodara")),
        ("Haryana", "state", ("Faridabad", "Gurugram")),
        ("Himachal Pradesh", "state", ("Dharamshala", "Shimla")),
        ("Jharkhand", "state", ("Jamshedpur", "Ranchi")),
        ("Karnataka", "state", ("Bengaluru", "Mysuru")),
        ("Kerala", "state", ("Kochi", "Kozhikode", "Thiruvananthapuram")),
        ("Madhya Pradesh", "state", ("Bhopal", "Indore")),
        ("Maharashtra", "state", ("Mumbai", "Nagpur", "Pune")),
        ("Manipur", "state", ("Imphal",)),
        ("Meghalaya", "state", ("Shillong",)),
        ("Mizoram", "state", ("Aizawl",)),
        ("Nagaland", "state", ("Kohima",)),
        ("Odisha", "state", ("Bhubaneswar", "Cuttack")),
        ("Punjab", "state", ("Amritsar", "Ludhiana")),
        ("Rajasthan", "state", ("Jaipur", "Jodhpur", "Udaipur")),
        ("Sikkim", "state", ("Gangtok",)),
        ("Tamil Nadu", "state", ("Chennai", "Coimbatore", "Madurai")),
        ("Telangana", "state", ("Hyderabad", "Warangal")),
        ("Tripura", "state", ("Agartala",)),
        ("Uttar Pradesh", "state", ("Agra", "Kanpur", "Lucknow", "Varanasi")),
        ("Uttarakhand", "state", ("Dehradun", "Haridwar")),
        ("West Bengal", "state", ("Kolkata", "Siliguri")),
        ("Andaman and Nicobar Islands", "union_territory", ("Port Blair",)),
        ("Chandigarh", "union_territory", ("Chandigarh",)),
        ("Dadra and Nagar Haveli and Daman and Diu", "union_territory", ("Daman", "Silvassa")),
        ("Delhi", "union_territory", ("New Delhi",)),
        ("Jammu and Kashmir", "union_territory", ("Jammu", "Srinagar")),
        ("Ladakh", "union_territory", ("Leh",)),
        ("Lakshadweep", "union_territory", ("Kavaratti",)),
        ("Puducherry", "union_territory", ("Puducherry",)),
    ),
    "US": (
        ("Alabama", "state", ("Birmingham", "Montgomery")),
        ("Alaska", "state", ("Anchorage", "Juneau")),
        ("Arizona", "state", ("Phoenix", "Tucson")),
        ("Arkansas", "state", ("Little Rock",)),
        ("California", "state", ("Los Angeles", "San Diego", "San Francisco")),
        ("Colorado", "state", ("Colorado Springs", "Denver")),
        ("Connecticut", "state", ("Hartford", "New Haven")),
        ("Delaware", "state", ("Dover", "Wilmington")),
        ("Florida", "state", ("Miami", "Orlando", "Tampa")),
        ("Georgia", "state", ("Atlanta", "Savannah")),
        ("Hawaii", "state", ("Honolulu",)),
        ("Idaho", "state", ("Boise",)),
        ("Illinois", "state", ("Chicago", "Springfield")),
        ("Indiana", "state", ("Indianapolis",)),
        ("Iowa", "state", ("Des Moines",)),
        ("Kansas", "state", ("Topeka", "Wichita")),
        ("Kentucky", "state", ("Lexington", "Louisville")),
        ("Louisiana", "state", ("Baton Rouge", "New Orleans")),
        ("Maine", "state", ("Bangor", "Portland")),
        ("Maryland", "state", ("Baltimore", "Annapolis")),
        ("Massachusetts", "state", ("Boston", "Worcester")),
        ("Michigan", "state", ("Detroit", "Grand Rapids")),
        ("Minnesota", "state", ("Minneapolis", "Saint Paul")),
        ("Mississippi", "state", ("Jackson",)),
        ("Missouri", "state", ("Kansas City", "St. Louis")),
        ("Montana", "state", ("Billings", "Helena")),
        ("Nebraska", "state", ("Lincoln", "Omaha")),
        ("Nevada", "state", ("Las Vegas", "Reno")),
        ("New Hampshire", "state", ("Concord", "Manchester")),
        ("New Jersey", "state", ("Jersey City", "Newark")),
        ("New Mexico", "state", ("Albuquerque", "Santa Fe")),
        ("New York", "state", ("Buffalo", "New York City")),
        ("North Carolina", "state", ("Charlotte", "Raleigh")),
        ("North Dakota", "state", ("Bismarck", "Fargo")),
        ("Ohio", "state", ("Cincinnati", "Cleveland", "Columbus")),
        ("Oklahoma", "state", ("Oklahoma City", "Tulsa")),
        ("Oregon", "state", ("Eugene", "Portland")),
        ("Pennsylvania", "state", ("Philadelphia", "Pittsburgh")),
        ("Rhode Island", "state", ("Newport", "Providence")),
        ("South Carolina", "state", ("Charleston", "Columbia")),
        ("South Dakota", "state", ("Pierre", "Sioux Falls")),
        ("Tennessee", "state", ("Knoxville", "Memphis", "Nashville")),
        ("Texas", "state", ("Austin", "Dallas", "Houston", "San Antonio")),
        ("Utah", "state", ("Provo", "Salt Lake City")),
        ("Vermont", "state", ("Burlington", "Montpelier")),
        ("Virginia", "state", ("Norfolk", "Richmond")),
        ("Washington", "state", ("Seattle", "Spokane")),
        ("West Virginia", "state", ("Charleston", "Morgantown")),
        ("Wisconsin", "state", ("Madison", "Milwaukee")),
        ("Wyoming", "state", ("Casper", "Cheyenne")),
        ("District of Columbia", "district", ("Washington",)),
    ),
    "GB": (
        ("England", "constituent_country", ("Birmingham", "Leeds", "Liverpool", "London", "Manchester")),
        ("Northern Ireland", "constituent_country", ("Belfast", "Derry")),
        ("Scotland", "constituent_country", ("Aberdeen", "Edinburgh", "Glasgow")),
        ("Wales", "constituent_country", ("Cardiff", "Swansea")),
    ),
    "CA": (
        ("Alberta", "province", ("Calgary", "Edmonton")),
        ("British Columbia", "province", ("Victoria", "Vancouver")),
        ("Manitoba", "province", ("Winnipeg",)),
        ("New Brunswick", "province", ("Fredericton", "Moncton")),
        ("Newfoundland and Labrador", "province", ("Corner Brook", "St. John's")),
        ("Northwest Territories", "territory", ("Yellowknife",)),
        ("Nova Scotia", "province", ("Halifax",)),
        ("Nunavut", "territory", ("Iqaluit",)),
        ("Ontario", "province", ("Ottawa", "Toronto")),
        ("Prince Edward Island", "province", ("Charlottetown",)),
        ("Quebec", "province", ("Montreal", "Quebec City")),
        ("Saskatchewan", "province", ("Regina", "Saskatoon")),
        ("Yukon", "territory", ("Whitehorse",)),
    ),
    "AU": (
        ("Australian Capital Territory", "territory", ("Canberra",)),
        ("New South Wales", "state", ("Newcastle", "Sydney", "Wollongong")),
        ("Northern Territory", "territory", ("Alice Springs", "Darwin")),
        ("Queensland", "state", ("Brisbane", "Cairns", "Gold Coast")),
        ("South Australia", "state", ("Adelaide",)),
        ("Tasmania", "state", ("Hobart", "Launceston")),
        ("Victoria", "state", ("Geelong", "Melbourne")),
        ("Western Australia", "state", ("Perth",)),
    ),
}


def upgrade() -> None:
    bind = op.get_bind()
    now = datetime.now(timezone.utc)
    countries = sa.table(
        "countries",
        sa.column("id", sa.Integer),
        sa.column("code", sa.String),
    )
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
    cities = sa.table(
        "cities",
        sa.column("id", sa.Integer),
        sa.column("region_id", sa.Integer),
        sa.column("name", sa.String),
        sa.column("is_active", sa.Boolean),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )

    for code, entries in GEOGRAPHY.items():
        country_id = bind.scalar(
            select(countries.c.id).where(func.upper(countries.c.code) == code).limit(1)
        )
        if country_id is None:
            # Initial country codes are seeded by Phase 3; skip a country
            # intentionally removed by an administrator.
            continue

        for region_name, region_type, city_names in entries:
            region_id = bind.scalar(
                select(regions.c.id).where(
                    regions.c.country_id == country_id,
                    func.lower(regions.c.name) == region_name.casefold(),
                ).limit(1)
            )
            if region_id is None:
                bind.execute(sa.insert(regions).values(
                    country_id=country_id,
                    name=region_name,
                    region_type=region_type,
                    is_active=True,
                    created_at=now,
                    updated_at=now,
                ))
                region_id = bind.scalar(
                    select(regions.c.id).where(
                        regions.c.country_id == country_id,
                        func.lower(regions.c.name) == region_name.casefold(),
                    ).limit(1)
                )

            for city_name in city_names:
                existing_city_id = bind.scalar(
                    select(cities.c.id).where(
                        cities.c.region_id == region_id,
                        func.lower(cities.c.name) == city_name.casefold(),
                    ).limit(1)
                )
                if existing_city_id is None:
                    bind.execute(sa.insert(cities).values(
                        region_id=region_id,
                        name=city_name,
                        is_active=True,
                        created_at=now,
                        updated_at=now,
                    ))


def downgrade() -> None:
    raise RuntimeError(
        "This migration seeds location catalog entries that may become referenced. "
        "Restore a verified backup to reverse it."
    )
