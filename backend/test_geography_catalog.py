"""Tests for the editable starter country/state/city catalog."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from sqlalchemy import URL, func, select
from sqlalchemy.orm import sessionmaker

from database import build_engine
from models import City, Country, Lead, Region
from run_migrations import upgrade


class GeographyCatalogTests(unittest.TestCase):
    def test_each_initial_country_has_regions_and_starter_cities(self) -> None:
        with tempfile.TemporaryDirectory(prefix="bal-geo-test-") as directory:
            url = URL.create("sqlite", database=str(Path(directory) / "geography.sqlite3"))
            upgrade(url)
            engine = build_engine(url)
            Session = sessionmaker(bind=engine, expire_on_commit=False)
            try:
                with Session() as db:
                    countries = {country.code: country for country in db.scalars(select(Country))}
                    self.assertEqual(set(countries), {"IN", "US", "GB", "CA", "AU"})
                    expected_region_counts = {"IN": 36, "US": 51, "GB": 4, "CA": 13, "AU": 8}
                    for code, expected in expected_region_counts.items():
                        country = countries[code]
                        regions = db.scalars(select(Region).where(Region.country_id == country.id)).all()
                        self.assertEqual(len(regions), expected, code)
                        self.assertTrue(all(region.is_active for region in regions), code)
                        for region in regions:
                            self.assertGreater(
                                db.scalar(select(func.count()).select_from(City).where(City.region_id == region.id)),
                                0,
                                f"{code}/{region.name} should have at least one starter city",
                            )
                    self.assertEqual(
                        db.scalar(select(func.count()).select_from(Lead)),
                        0,
                        "Geography seed must never create lead records",
                    )

                with Session() as db:
                    counts_before = (
                        db.scalar(select(func.count()).select_from(Region)),
                        db.scalar(select(func.count()).select_from(City)),
                    )
                upgrade(url)
                with Session() as db:
                    self.assertEqual(
                        (
                            db.scalar(select(func.count()).select_from(Region)),
                            db.scalar(select(func.count()).select_from(City)),
                        ),
                        counts_before,
                        "Migration reruns must not duplicate starter geography",
                    )
            finally:
                engine.dispose()


if __name__ == "__main__":
    unittest.main(verbosity=2)
