"""Phase 4 API behavior tests use temporary SQLite and stub public network calls."""
from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError, URLError
from unittest.mock import patch

from fastapi import HTTPException
from sqlalchemy import URL, func, select
from sqlalchemy.orm import sessionmaker

from database import build_engine
from configuration_api import CityUpdate, NicheUpdate, get_configuration_catalog, update_city, update_niche
from discovery_api import (
    CsvImportRequest,
    CsvInspectRequest,
    CsvPreviewRequest,
    OSMDiscoveryRequest,
    create_osm_job,
    import_csv,
    inspect_csv,
    list_discovery_jobs,
    preview_csv,
)
from discovery_engine import ProviderRateLimited, ProviderUnavailable, _check_and_mark_request, _fetch_overpass, build_overpass_query
from models import City, Country, DataSource, DiscoveryProviderState, Lead, LeadSource, Niche, Region, ScrapingJob
from run_migrations import upgrade


class DiscoveryAPITests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory(prefix="bal-phase4-api-")
        self.db_path = Path(self.temp_dir.name) / "discovery.sqlite3"
        self.url = URL.create("sqlite", database=str(self.db_path))
        upgrade(self.url)
        self.engine = build_engine(self.url)
        self.Session = sessionmaker(bind=self.engine, expire_on_commit=False)

    def tearDown(self) -> None:
        self.engine.dispose()
        self.temp_dir.cleanup()

    def _selection(self) -> tuple[int, int, int, int]:
        with self.Session() as db:
            country = db.scalar(select(Country).where(Country.code == "US"))
            niche = db.scalar(select(Niche).where(Niche.slug == "cafes"))
            region = db.scalar(select(Region).where(Region.country_id == country.id, Region.name == "California"))
            city = db.scalar(select(City).where(City.region_id == region.id, City.name == "Los Angeles"))
            return country.id, niche.id, region.id, city.id

    def test_remote_http_overpass_endpoint_is_rejected_before_network_access(self) -> None:
        with patch("discovery_engine._OVERPASS_ENDPOINT", "http://example.com/api/interpreter"):
            with patch("discovery_engine.urlopen") as request:
                with self.assertRaisesRegex(ProviderUnavailable, "HTTPS.*localhost"):
                    _fetch_overpass("[out:json];node(1);out;")
                request.assert_not_called()

    def test_local_overpass_connection_refusal_explains_how_to_start_service(self) -> None:
        with patch("discovery_engine._OVERPASS_ENDPOINT", "http://127.0.0.1:12345/api/interpreter"):
            with patch("discovery_engine.urlopen", side_effect=URLError(ConnectionRefusedError(10061, "refused"))) as request:
                with patch("discovery_engine.time.sleep"):
                    with self.assertRaisesRegex(ProviderUnavailable, "start-india.ps1"):
                        _fetch_overpass("[out:json];node(1);out;")
            self.assertEqual(request.call_count, 1)

    def test_overpass_capacity_error_surfaces_server_message(self) -> None:
        first = HTTPError(
            "https://overpass-api.de/api/interpreter", 502, "Bad Gateway", {},
            BytesIO(b"This Overpass API server is currently at capacity. Query workers are busy."),
        )
        second = HTTPError(
            "https://overpass-api.de/api/interpreter", 502, "Bad Gateway", {},
            BytesIO(b"This Overpass API server is currently at capacity. Query workers are busy."),
        )
        with patch("discovery_engine._OVERPASS_ENDPOINT", "https://overpass-api.de/api/interpreter"):
            with patch("discovery_engine.urlopen", side_effect=[first, second]):
                with patch("discovery_engine.time.sleep"):
                    with self.assertRaisesRegex(ProviderUnavailable, "server is at capacity"):
                        _fetch_overpass("[out:json];node(1);out;")

    def test_local_overpass_is_not_blocked_by_public_cooldown(self) -> None:
        with self.Session() as db:
            state = DiscoveryProviderState(provider_key="overpass", last_request_at=datetime.now(timezone.utc))
            db.add(state)
            db.commit()
            with patch("discovery_engine._OVERPASS_ENDPOINT", "http://127.0.0.1:12345/api/interpreter"):
                _check_and_mark_request(db)
            db.refresh(state)
            self.assertIsNotNone(state.last_request_at)

    def test_public_overpass_keeps_configured_cooldown(self) -> None:
        with self.Session() as db:
            db.add(DiscoveryProviderState(provider_key="overpass", last_request_at=datetime.now(timezone.utc)))
            db.commit()
            with patch("discovery_engine._OVERPASS_ENDPOINT", "https://overpass-api.de/api/interpreter"):
                with self.assertRaises(ProviderRateLimited):
                    _check_and_mark_request(db)

    def test_query_can_search_multiple_administrative_areas(self) -> None:
        query = build_overpass_query(
            [3_607_964_375, 3_607_964_376, 3_607_964_375],
            [{"key": "amenity", "value": "cafe"}], [], 5,
        )
        self.assertEqual(query.count('nwr["amenity"="cafe"]'), 2)
        self.assertIn("(area:3607964375)", query)
        self.assertIn("(area:3607964376)", query)

    def test_query_does_not_require_public_contact_tags(self) -> None:
        query = build_overpass_query(
            3_607_964_375,
            [{"key": "office", "value": "advertising_agency"}],
            ["marketing agency"], 5,
        )
        self.assertIn('nwr["office"="advertising_agency"]["name"](area:3607964375);', query)
        self.assertIn('nwr["name"~"marketing', query)
        self.assertIn('(area:3607964375);', query)
        self.assertNotIn("phone", query.lower())
        self.assertNotIn("email", query.lower())

    def test_small_osm_job_imports_once_then_reuses_cached_response(self) -> None:
        country_id, niche_id, region_id, city_id = self._selection()
        element = {
            "type": "node", "id": 901234,
            "lat": 34.0512, "lon": -118.2437,
            "tags": {
                "name": "Phase Four Test Cafe", "amenity": "cafe",
                "addr:housenumber": "15", "addr:street": "Test Street",
                "website": "https://example.test", "phone": "+1 555 0100",
            },
        }
        contactless_element = {
            "type": "node", "id": 901235,
            "lat": 34.0520, "lon": -118.2440,
            "tags": {
                "name": "Phase Four Test Cafe Without Contact", "amenity": "cafe",
            },
        }
        with self.Session() as db:
            city = db.get(City, city_id)
            city.overpass_area_id = 3_600_207_359
            db.commit()
            payload = OSMDiscoveryRequest(
                country_id=country_id, niche_id=niche_id, region_id=region_id,
                city_id=city_id, selected_terms=[], max_results=3,
            )
            with patch("discovery_engine._fetch_overpass", return_value=[element, contactless_element]) as fetch:
                first = create_osm_job(payload, db)
                self.assertEqual(first["records_imported"], 2)
                self.assertEqual(first["discovered_count"], 2)
                self.assertEqual(first["contactless_found"], 1)
                self.assertEqual(first["contactless_skipped"], 0)
                second = create_osm_job(payload, db)
                self.assertTrue(second["was_cached"])
                self.assertEqual(second["duplicates_skipped"], 2)
                self.assertEqual(second["contactless_found"], 1)
                self.assertEqual(fetch.call_count, 1)

            leads = db.scalars(select(Lead).where(Lead.business_name == "Phase Four Test Cafe")).all()
            self.assertEqual(len(leads), 1)
            self.assertEqual(leads[0].latitude, 34.0512)
            self.assertEqual(leads[0].longitude, -118.2437)
            contactless_lead = db.scalar(select(Lead).where(
                Lead.business_name == "Phase Four Test Cafe Without Contact"
            ))
            self.assertIsNotNone(contactless_lead)
            self.assertIsNone(contactless_lead.public_phone)
            self.assertIsNone(contactless_lead.public_email)
            source = db.scalar(select(LeadSource).where(LeadSource.source_record_id == "node/901234"))
            self.assertIsNotNone(source)
            self.assertEqual(source.source_url, "https://www.openstreetmap.org/node/901234")
            self.assertEqual(db.scalar(select(func.count()).select_from(ScrapingJob)), 2)

    def test_csv_preview_import_validation_and_duplicate_counts(self) -> None:
        country_id, niche_id, region_id, city_id = self._selection()
        csv_text = (
            "Business,Public email,Lat,Lon,Source URL\n"
            "Maple Street Cafe,contact@maple.example,34.01,-118.20,https://example.test/maple\n"
            "Maple Street Cafe,contact@maple.example,34.01,-118.20,https://example.test/maple\n"
            "Missing Location,,north,-118.20,\n"
        )
        mapping = {
            "business_name": "Business", "email": "Public email", "latitude": "Lat",
            "longitude": "Lon", "source_url": "Source URL",
        }
        common = {
            "csv_text": csv_text, "mapping": mapping, "country_id": country_id,
            "niche_id": niche_id, "region_id": region_id, "city_id": city_id,
        }
        with self.Session() as db:
            inspected = inspect_csv(CsvInspectRequest(csv_text=csv_text))
            self.assertEqual(inspected["total_rows"], 3)
            preview = preview_csv(CsvPreviewRequest(**common), db)
            self.assertEqual(preview["valid_rows"], 2)
            self.assertEqual(preview["duplicate_rows"], 1)
            self.assertEqual(preview["failed_rows"], 1)

            imported = import_csv(CsvImportRequest(**common), db)
            job = imported["job"]
            self.assertEqual(job["records_imported"], 1)
            self.assertEqual(job["duplicates_skipped"], 1)
            self.assertEqual(job["failed_records"], 1)
            self.assertEqual(imported["row_errors"][0]["row_number"], 4)
            self.assertEqual(db.scalar(select(func.count()).select_from(Lead).where(Lead.business_name == "Maple Street Cafe")), 1)
            self.assertIsNotNone(db.scalar(select(DataSource).where(DataSource.name == "CSV Import")))

    def test_missing_overpass_area_returns_actionable_configuration_error(self) -> None:
        country_id, niche_id, region_id, city_id = self._selection()
        with self.Session() as db:
            payload = OSMDiscoveryRequest(
                country_id=country_id, niche_id=niche_id, region_id=region_id,
                city_id=city_id, selected_terms=[], max_results=3,
            )
            with self.assertRaises(HTTPException) as caught:
                create_osm_job(payload, db)
            self.assertEqual(caught.exception.status_code, 422)
            self.assertIn("area ID", caught.exception.detail)

    def test_admin_configuration_persists_area_and_niche_tag_mapping(self) -> None:
        _, niche_id, _, city_id = self._selection()
        area_id = 3_600_207_359
        with self.Session() as db:
            area_ids = [area_id, area_id + 1]
            city = update_city(city_id, CityUpdate(overpass_area_id=area_id, overpass_area_ids=area_ids), db)
            niche = update_niche(niche_id, NicheUpdate(osm_tag_filters=[{"key": "amenity", "value": "cafe"}]), db)
            self.assertEqual(city["overpass_area_id"], area_id)
            self.assertEqual(city["overpass_area_ids"], area_ids)
            self.assertEqual(niche["osm_tag_filters"], [{"key": "amenity", "value": "cafe"}])
            catalog = get_configuration_catalog(db)
            cafe = next(item for item in catalog["niches"] if item["id"] == niche_id)
            self.assertEqual(cafe["osm_tag_filters"], [{"key": "amenity", "value": "cafe"}])
            stored_city = next(
                city_data for country in catalog["countries"] for region in country["regions"]
                for city_data in region["cities"] if city_data["id"] == city_id
            )
            self.assertEqual(stored_city["overpass_area_id"], area_id)
            self.assertEqual(stored_city["overpass_area_ids"], area_ids)

    def test_country_wide_result_limit_is_lower(self) -> None:
        country_id, niche_id, _, _ = self._selection()
        with self.Session() as db:
            country = db.get(Country, country_id)
            country.overpass_area_id = 3_600_000_000
            db.commit()
            request = OSMDiscoveryRequest(
                country_id=country_id, niche_id=niche_id,
                selected_terms=[], max_results=26,
            )
            with self.assertRaises(HTTPException) as caught:
                create_osm_job(request, db)
            self.assertEqual(caught.exception.status_code, 422)
            self.assertIn("25", caught.exception.detail)

    def test_unavailable_overpass_endpoint_is_recorded_as_failed_job(self) -> None:
        country_id, niche_id, region_id, city_id = self._selection()
        with self.Session() as db:
            city = db.get(City, city_id)
            city.overpass_area_id = 3_600_207_359
            db.commit()
            payload = OSMDiscoveryRequest(
                country_id=country_id, niche_id=niche_id, region_id=region_id,
                city_id=city_id, selected_terms=[], max_results=3,
            )
            with patch("discovery_engine._fetch_overpass", side_effect=RuntimeError("offline")):
                response = create_osm_job(payload, db)
            self.assertEqual(response["status"], "failed")
            self.assertIn("unexpectedly", response["error_message"])
            self.assertEqual(len(list_discovery_jobs(db)), 1)


if __name__ == "__main__":
    unittest.main()
