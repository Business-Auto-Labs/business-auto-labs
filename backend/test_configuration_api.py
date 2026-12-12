"""Phase 3 configuration API tests using temporary SQLite databases."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import URL, select
from sqlalchemy.orm import sessionmaker

from database import build_engine, get_db
from main import app
from models import City, Country, Lead, Niche, Region, SearchConfiguration
from run_migrations import upgrade


class ConfigurationAPITests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory(prefix="bal-phase3-api-")
        self.db_path = Path(self.temp_dir.name) / "configuration.sqlite3"
        self.url = URL.create("sqlite", database=str(self.db_path))
        upgrade(self.url)
        self.engine = build_engine(self.url)
        self.Session = sessionmaker(bind=self.engine, expire_on_commit=False)

        def override_get_db():
            db = self.Session()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(app)
        self.client.headers.update({"origin": "http://localhost:3000"})
        setup = self.client.post("/api/v1/crm/setup", json={
            "display_name": "Test Admin",
            "email": "config-admin@example.test",
            "password": "correct-horse-battery-staple",
        })
        self.assertEqual(setup.status_code, 201, setup.text)

    def tearDown(self) -> None:
        app.dependency_overrides.pop(get_db, None)
        self.engine.dispose()
        self.temp_dir.cleanup()

    def _ids(self) -> tuple[int, int, int, int]:
        catalog = self.client.get("/api/v1/configuration/catalog").json()
        us = next(country for country in catalog["countries"] if country["code"] == "US")
        cafe = next(niche for niche in catalog["niches"] if niche["slug"] == "cafes")
        california = next(region for region in us["regions"] if region["name"] == "California")
        los_angeles = next(city for city in california["cities"] if city["name"] == "Los Angeles")
        return us["id"], cafe["id"], california["id"], los_angeles["id"]

    def test_seeded_catalog_and_preview_are_configuration_driven(self) -> None:
        response = self.client.get("/api/v1/configuration/catalog")
        self.assertEqual(response.status_code, 200)
        catalog = response.json()
        self.assertEqual(len(catalog["niches"]), 12)
        self.assertEqual(len(catalog["countries"]), 5)
        us_id, cafe_id, region_id, city_id = self._ids()

        preview = self.client.post("/api/v1/configuration/preview", json={
            "country_id": us_id,
            "niche_id": cafe_id,
            "region_id": region_id,
            "city_id": city_id,
            "selected_terms": ["cafe", "coffee shop"],
            "custom_keyword": "open late",
        })
        self.assertEqual(preview.status_code, 200, preview.text)
        payload = preview.json()
        self.assertIn('"Los Angeles"', payload["query_text"])
        self.assertIn('"California"', payload["query_text"])
        self.assertIn('"open late"', payload["query_text"])
        self.assertEqual(payload["options"]["country"]["default_language"], "en-US")
        self.assertEqual(payload["options"]["niche"]["business_categories"], ["cafe", "coffee shop"])

    def test_catalog_crud_hierarchy_and_duplicate_protection(self) -> None:
        created = self.client.post("/api/v1/niches", json={
            "name": "Community Repair Shops",
            "description": "Local repair businesses",
            "search_keywords": ["repair shop", "appliance repair"],
            "alternative_terms": ["service center"],
            "business_categories": ["repair"],
            "qualification_criteria": {"public_website": True},
            "custom_fields": [{"name": "Service area", "type": "text"}],
        })
        self.assertEqual(created.status_code, 201, created.text)
        niche = created.json()
        self.assertEqual(niche["slug"], "community-repair-shops")
        self.assertEqual(niche["custom_fields"][0]["name"], "Service area")

        duplicate = self.client.post("/api/v1/niches", json={"name": "community REPAIR shops"})
        self.assertEqual(duplicate.status_code, 409)
        updated = self.client.patch(f"/api/v1/niches/{niche['id']}", json={
            "description": "Updated description",
            "is_active": False,
        })
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertFalse(updated.json()["is_active"])

        country = self.client.post("/api/v1/countries", json={
            "name": "Test Country",
            "code": "XZ",
            "default_language": "en-XZ",
            "search_configuration": {"search_language": "en"},
        })
        self.assertEqual(country.status_code, 201, country.text)
        country_id = country.json()["id"]
        region = self.client.post(f"/api/v1/countries/{country_id}/regions", json={
            "name": "Test Region",
            "region_type": "state",
        })
        self.assertEqual(region.status_code, 201, region.text)
        region_id = region.json()["id"]
        city = self.client.post(f"/api/v1/regions/{region_id}/cities", json={"name": "Test City"})
        self.assertEqual(city.status_code, 201, city.text)

        us_id, cafe_id, _, _ = self._ids()
        invalid = self.client.post("/api/v1/configuration/preview", json={
            "country_id": us_id,
            "niche_id": cafe_id,
            "region_id": region_id,
            "city_id": city.json()["id"],
        })
        self.assertEqual(invalid.status_code, 422)

        inactive_country = self.client.patch(f"/api/v1/countries/{country_id}", json={"is_active": False})
        self.assertEqual(inactive_country.status_code, 200)
        self.assertFalse(inactive_country.json()["is_active"])

    def test_saved_search_persistence_and_historical_lead_safety(self) -> None:
        us_id, cafe_id, region_id, city_id = self._ids()
        saved = self.client.post("/api/v1/search-configurations", json={
            "name": "LA cafes",
            "country_id": us_id,
            "niche_id": cafe_id,
            "region_id": region_id,
            "city_id": city_id,
            "selected_terms": ["cafe"],
            "custom_keyword": "patio",
        })
        self.assertEqual(saved.status_code, 201, saved.text)
        config = saved.json()

        with self.Session() as db:
            cafe = db.get(Niche, cafe_id)
            us = db.get(Country, us_id)
            lead = Lead(
                business_name="Historical Cafe Test",
                niche_id=cafe.id,
                country_id=us.id,
                crm_status="discovered",
            )
            db.add(lead)
            db.commit()
            lead_id = lead.id

        replacement_niche = next(
            item["id"] for item in self.client.get("/api/v1/configuration/catalog").json()["niches"]
            if item["slug"] == "restaurants"
        )
        replacement = self.client.put(f"/api/v1/search-configurations/{config['id']}", json={
            "name": "LA restaurants",
            "country_id": us_id,
            "niche_id": replacement_niche,
            "region_id": region_id,
            "city_id": city_id,
            "selected_terms": ["restaurant"],
        })
        self.assertEqual(replacement.status_code, 200, replacement.text)
        self.assertEqual(replacement.json()["options"]["niche"]["slug"], "restaurants")

        listed = self.client.get("/api/v1/search-configurations")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.json()[0]["query_text"], replacement.json()["query_text"])
        self.assertEqual(listed.json()[0]["options"]["niche"]["slug"], "restaurants")

        refused_delete = self.client.delete(f"/api/v1/niches/{cafe_id}")
        self.assertEqual(refused_delete.status_code, 409)
        disabled = self.client.patch(f"/api/v1/niches/{cafe_id}", json={"is_active": False})
        self.assertEqual(disabled.status_code, 200)
        with self.Session() as db:
            unchanged = db.scalar(select(Lead).where(Lead.id == lead_id))
            self.assertEqual(unchanged.niche_id, cafe_id)
            self.assertEqual(unchanged.business_name, "Historical Cafe Test")

    def test_unused_configuration_can_be_deleted(self) -> None:
        created = self.client.post("/api/v1/niches", json={"name": "Temporary Test Niche"})
        self.assertEqual(created.status_code, 201)
        deleted = self.client.delete(f"/api/v1/niches/{created.json()['id']}")
        self.assertEqual(deleted.status_code, 200)
        self.assertTrue(deleted.json()["deleted"])
        with self.Session() as db:
            self.assertIsNone(db.scalar(select(Niche).where(Niche.slug == "temporary-test-niche")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
