"""Phase 5 tests use fixture HTML and never contact public business websites."""
from __future__ import annotations

import tempfile
import unittest
import sys
import socket
from types import ModuleType, SimpleNamespace
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import requests
from urllib3 import HTTPConnectionPool
from urllib3.exceptions import ProtocolError
from sqlalchemy import URL, func, select
from sqlalchemy.orm import sessionmaker

from database import build_engine, utcnow
from email_discovery import (
    EmailSiteResult,
    _ROBOTS_CACHE,
    EmailDiscoveryError,
    _PinnedAddressAdapter,
    _fetch_response,
    discover_emails_for_website,
    extract_public_emails,
)
from email_discovery_api import (
    EmailDiscoveryRequest,
    _run_email_discovery_job,
    create_email_discovery_job,
)
from fastapi import BackgroundTasks
from fastapi import HTTPException
from models import (
    City,
    Country,
    EmailDiscoveryAttempt,
    EmailDiscoveryJob,
    Lead,
    Niche,
    Organization,
    PublicBusinessEmail,
    Region,
)
from run_migrations import upgrade


class FakeResponse:
    def __init__(self, status_code: int, body: str = "", headers: dict[str, str] | None = None):
        self.status_code = status_code
        self._body = body.encode("utf-8")
        self.headers = headers or {"Content-Type": "text/html; charset=utf-8"}

    def iter_content(self, chunk_size: int = 65536):
        for start in range(0, len(self._body), chunk_size):
            yield self._body[start:start + chunk_size]

    def close(self) -> None:
        pass


class FakeSession:
    def __init__(self, pages: dict[str, FakeResponse]):
        self.pages = pages
        self.calls: list[str] = []
        self.trust_env = True

    def get(self, url: str, **kwargs):
        self.calls.append(url)
        return self.pages.get(url, FakeResponse(404, "", {"Content-Type": "text/plain"}))

    def close(self) -> None:
        pass


class EmailDiscoveryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory(prefix="bal-phase5-email-")
        self.url = URL.create("sqlite", database=str(Path(self.temp_dir.name) / "email.sqlite3"))
        upgrade(self.url)
        self.engine = build_engine(self.url)
        self.Session = sessionmaker(bind=self.engine, expire_on_commit=False)
        _ROBOTS_CACHE.clear()

    def tearDown(self) -> None:
        self.engine.dispose()
        self.temp_dir.cleanup()

    def _lead(self, db, website: str = "https://cafe.example.test") -> Lead:
        organization = db.scalar(select(Organization).limit(1))
        country = db.scalar(select(Country).where(Country.code == "IN"))
        niche = db.scalar(select(Niche).where(Niche.slug == "cafes"))
        region = db.scalar(select(Region).where(Region.country_id == country.id).limit(1))
        city = db.scalar(select(City).where(City.region_id == region.id).limit(1))
        lead = Lead(
            organization_id=organization.id,
            business_name="Test Cafe",
            business_category="Cafe",
            niche_id=niche.id,
            country_id=country.id,
            region_id=region.id,
            city_id=city.id,
            website=website,
            discovered_at=utcnow(),
        )
        db.add(lead)
        db.commit()
        db.refresh(lead)
        return lead

    def test_extracts_only_literal_text_and_mailto_addresses_with_source(self) -> None:
        html = """
        <main>Sales enquiries: sales@cafebusiness.example.test</main>
        <a href="mailto:hello@cafebusiness.example.test">Contact us</a>
        <script>bad = "guessed@cafebusiness.example.test"</script>
        """
        emails = extract_public_emails(html, "https://cafebusiness.example.test/contact")
        self.assertEqual({item["email"] for item in emails}, {
            "sales@cafebusiness.example.test",
            "hello@cafebusiness.example.test",
        })
        self.assertTrue(all(item["source_url"] == "https://cafebusiness.example.test/contact" for item in emails))
        self.assertTrue(any(item["email_type"] == "sales" for item in emails))
        self.assertFalse(extract_public_emails("<p>No address is published.</p>", "https://cafe.test/"))

    def test_obeys_robots_disallow_without_requesting_homepage(self) -> None:
        robots_url = "https://cafe.example.test/robots.txt"
        fake = FakeSession({
            robots_url: FakeResponse(200, "User-agent: *\nDisallow: /\n", {"Content-Type": "text/plain"}),
        })
        with self.Session() as db, patch("email_discovery.requests.Session", return_value=fake), \
                patch("email_discovery._assert_public_host"), patch("email_discovery._domain_request_slot"):
            result = discover_emails_for_website(db, "https://cafe.example.test")
        self.assertEqual(result.status, "blocked")
        self.assertIn("robots.txt", result.error_reason or "")
        self.assertEqual(fake.calls, [robots_url])

    def test_checks_homepage_and_relevant_same_host_pages_then_caches(self) -> None:
        home = "https://cafe.example.test/"
        contact = "https://cafe.example.test/contact"
        about = "https://cafe.example.test/about"
        robots = "https://cafe.example.test/robots.txt"
        fake = FakeSession({
            robots: FakeResponse(404, "", {"Content-Type": "text/plain"}),
            home: FakeResponse(200, '<a href="/contact">Contact us</a><a href="/about">About us</a><a href="/login">Login</a><a href="https://other.example.test/contact">Contact other</a>'),
            contact: FakeResponse(200, '<p>Sales: <a href="mailto:sales@cafe.example.test">Email sales</a></p>'),
            about: FakeResponse(200, '<p>For general enquiries email hello@cafe.example.test</p>'),
        })
        with self.Session() as db, patch("email_discovery.requests.Session", return_value=fake), \
                patch("email_discovery._assert_public_host"), patch("email_discovery._domain_request_slot"), \
                patch.dict("os.environ", {"EMAIL_DISCOVERY_MAX_RETRIES": "0"}):
            first = discover_emails_for_website(db, "https://cafe.example.test/?tracking=remove")
            self.assertEqual(first.status, "found")
            self.assertEqual(len(first.emails), 2)
            self.assertIn(contact, fake.calls)
            self.assertIn(about, fake.calls)
            self.assertFalse(any("/login" in url for url in fake.calls))
            self.assertFalse(any("other.example.test" in url for url in fake.calls))
            call_count = len(fake.calls)
            cached = discover_emails_for_website(db, "https://cafe.example.test/")
        self.assertTrue(cached.was_cached)
        self.assertEqual(len(fake.calls), call_count)
        self.assertEqual({item["source_url"] for item in first.emails}, {contact, about})

    def test_http_request_uses_the_validated_ip_without_a_second_dns_lookup(self) -> None:
        answers = ["93.184.216.34", "127.0.0.1"]
        dns_calls: list[tuple[str, int]] = []
        connected: list[tuple[str, str, str]] = []

        def controlled_dns(host: str, port: int, **kwargs):
            dns_calls.append((host, port))
            address = answers[min(len(dns_calls) - 1, len(answers) - 1)]
            return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (address, port))]

        def stop_before_network(pool, **kwargs):
            connected.append((pool.host, kwargs["headers"].get("Host", ""), kwargs["url"]))
            raise ProtocolError("controlled transport stop")

        with self.Session() as db, requests.Session() as client, \
                patch("email_discovery.socket.getaddrinfo", side_effect=controlled_dns), \
                patch.object(HTTPConnectionPool, "urlopen", new=stop_before_network), \
                patch("email_discovery._domain_request_slot"), \
                patch.dict("os.environ", {"EMAIL_DISCOVERY_MAX_RETRIES": "0"}):
            with self.assertRaisesRegex(EmailDiscoveryError, "ConnectionError"):
                _fetch_response(db, client, "http://cafe.example.test/contact", "cafe.example.test")

        self.assertEqual(dns_calls, [("cafe.example.test", 80)])
        self.assertEqual(connected, [("93.184.216.34", "cafe.example.test", "/contact")])

    def test_private_answer_in_a_mixed_dns_result_rejects_the_whole_host(self) -> None:
        records = [
            (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("93.184.216.34", 80)),
            (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("127.0.0.1", 80)),
        ]
        adapter = _PinnedAddressAdapter()
        try:
            with patch("email_discovery.socket.getaddrinfo", return_value=records):
                with self.assertRaisesRegex(EmailDiscoveryError, "non-public address"):
                    adapter.get_connection("http://cafe.example.test/")
        finally:
            adapter.close()

    def test_https_pool_pins_ip_and_keeps_hostname_for_tls_and_http(self) -> None:
        record = (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("93.184.216.34", 8443))
        adapter = _PinnedAddressAdapter()
        try:
            with patch("email_discovery.socket.getaddrinfo", return_value=[record]):
                pool = adapter.get_connection("https://cafe.example.test:8443/contact")
            self.assertEqual(pool.host, "93.184.216.34")
            self.assertEqual(pool.port, 8443)
            self.assertEqual(pool.conn_kw["server_hostname"], "cafe.example.test")
            self.assertEqual(pool.assert_hostname, "cafe.example.test")
            prepared = requests.Request("GET", "https://cafe.example.test:8443/contact").prepare()
            adapter.add_headers(prepared)
            self.assertEqual(prepared.headers["Host"], "cafe.example.test:8443")
        finally:
            adapter.close()

    def test_playwright_routes_fulfill_only_through_the_controlled_http_client(self) -> None:
        home = "https://cafe.example.test/"
        script = "https://cafe.example.test/app.js"
        fake_client = FakeSession({
            home: FakeResponse(200, "<html><body>fixture page</body></html>"),
            script: FakeResponse(200, "window.fixture = true;", {"Content-Type": "application/javascript"}),
        })
        outcomes: list[tuple[str, str, dict[str, str] | None]] = []
        launch_options: list[dict[str, object]] = []

        class FakeRoute:
            def __init__(self, url: str, resource_type: str):
                self.request = SimpleNamespace(url=url, resource_type=resource_type, method="GET")

            def fulfill(self, **kwargs):
                outcomes.append((self.request.url, "fulfilled", kwargs.get("headers")))

            def abort(self):
                outcomes.append((self.request.url, "aborted", None))

            def continue_(self):
                self.fail("A browser request must never connect directly")

            def fail(self, message: str):
                raise AssertionError(message)

        class FakePage:
            url = home

            def set_default_navigation_timeout(self, _timeout):
                pass

            def route(self, _pattern, handler):
                self.handler = handler

            def goto(self, _url, wait_until):
                self.handler(FakeRoute(home, "document"))
                self.handler(FakeRoute(script, "script"))
                self.handler(FakeRoute("https://other.example.test/app.js", "script"))

            def content(self):
                return "<main>hello@cafe.example.test</main>"

            def unroute(self, _pattern, _handler):
                pass

        class FakeContext:
            def new_page(self):
                return FakePage()

            def close(self):
                pass

        class FakeBrowser:
            def new_context(self, **kwargs):
                self.context_options = kwargs
                return FakeContext()

            def close(self):
                pass

        fake_browser = FakeBrowser()

        class FakeChromium:
            def launch(self, **kwargs):
                launch_options.append(kwargs)
                return fake_browser

        class FakePlaywrightManager:
            def __enter__(self):
                return SimpleNamespace(chromium=FakeChromium())

            def __exit__(self, *_args):
                return False

        playwright_package = ModuleType("playwright")
        playwright_package.__path__ = []
        playwright_module = ModuleType("playwright.sync_api")
        playwright_module.sync_playwright = FakePlaywrightManager
        with self.Session() as db, patch.dict(sys.modules, {
            "playwright": playwright_package,
            "playwright.sync_api": playwright_module,
        }), patch("email_discovery._domain_request_slot"), patch("email_discovery.requests.Session", return_value=fake_client):
            from email_discovery import _render_with_playwright
            from urllib.robotparser import RobotFileParser

            robot = RobotFileParser()
            robot.parse([])
            rendered = _render_with_playwright([home], db, "cafe.example.test", robot, fake_client)

        self.assertEqual([item[0] for item in rendered], [home])
        self.assertEqual(fake_client.calls, [home, script])
        self.assertEqual(outcomes, [
            (home, "fulfilled", {"content-type": "text/html; charset=utf-8"}),
            (script, "fulfilled", {"content-type": "application/javascript"}),
            ("https://other.example.test/app.js", "aborted", None),
        ])
        self.assertEqual(launch_options[0]["args"], ["--host-resolver-rules=MAP * ~NOTFOUND"])
        self.assertFalse(any(result[1] == "continued" for result in outcomes))

    def test_private_target_is_rejected_before_http_request(self) -> None:
        fake = FakeSession({})
        with self.Session() as db, patch("email_discovery.requests.Session", return_value=fake):
            result = discover_emails_for_website(db, "http://127.0.0.1/admin")
        self.assertEqual(result.status, "blocked")
        self.assertEqual(fake.calls, [])

    def test_denied_contact_page_is_recorded_without_bypass(self) -> None:
        home = "https://cafe.example.test/"
        contact = "https://cafe.example.test/contact"
        fake = FakeSession({
            "https://cafe.example.test/robots.txt": FakeResponse(404, "", {"Content-Type": "text/plain"}),
            home: FakeResponse(200, '<a href="/contact">Contact</a>'),
            contact: FakeResponse(403, "blocked", {"Content-Type": "text/plain"}),
        })
        with self.Session() as db, patch("email_discovery.requests.Session", return_value=fake), \
                patch("email_discovery._assert_public_host"), patch("email_discovery._domain_request_slot"), \
                patch.dict("os.environ", {"EMAIL_DISCOVERY_MAX_RETRIES": "0"}):
            result = discover_emails_for_website(db, "https://cafe.example.test")
        self.assertEqual(result.status, "no_email")
        self.assertIn("access denied (HTTP 403)", result.error_reason or "")
        self.assertEqual(fake.calls[-1], contact)

    def test_javascript_fallback_receives_robots_policy_and_counts_rendered_page(self) -> None:
        home = "https://cafe.example.test/"
        fake = FakeSession({
            "https://cafe.example.test/robots.txt": FakeResponse(404, "", {"Content-Type": "text/plain"}),
            home: FakeResponse(200, '<html><script src="/app.js"></script><script src="/page.js"></script></html>'),
        })
        rendered = [(home, b"<main>hello@cafe.example.test</main>")]
        with self.Session() as db, patch("email_discovery.requests.Session", return_value=fake), \
                patch("email_discovery._assert_public_host"), patch("email_discovery._domain_request_slot"), \
                patch("email_discovery._render_with_playwright", return_value=rendered) as render, \
                patch.dict("os.environ", {"EMAIL_DISCOVERY_MAX_RETRIES": "0"}):
            result = discover_emails_for_website(db, "https://cafe.example.test")
        self.assertEqual(result.status, "found")
        self.assertEqual(result.pages_checked, 2)
        self.assertEqual(result.emails[0]["email"], "hello@cafe.example.test")
        self.assertTrue(render.call_args.args[3].can_fetch("BusinessAutomationLabsCRMEmailDiscovery/0.1", home))

    def test_job_persists_results_provenance_and_contact_once(self) -> None:
        with self.Session() as db:
            lead = self._lead(db)
            job = EmailDiscoveryJob(
                organization_id=lead.organization_id,
                status="queued",
                requested_businesses=1,
                request_snapshot={},
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
            )
            db.add(job)
            db.commit()
            job_id, lead_id = job.id, lead.id

        result = EmailSiteResult(
            status="found",
            emails=[{
                "email": "hello@cafe.example.test",
                "source_url": "https://cafe.example.test/contact",
                "email_type": "general",
                "extraction_method": "mailto_link",
            }],
            pages_checked=2,
            website_accessed=True,
        )
        with patch("email_discovery_api.discover_emails_for_website", return_value=result):
            _run_email_discovery_job(job_id, [lead_id], self.Session)

        with self.Session() as db:
            stored_job = db.get(EmailDiscoveryJob, job_id)
            stored_lead = db.get(Lead, lead_id)
            record = db.scalar(select(PublicBusinessEmail).where(PublicBusinessEmail.lead_id == lead_id))
            attempt = db.scalar(select(EmailDiscoveryAttempt).where(EmailDiscoveryAttempt.job_id == job_id))
            self.assertEqual(stored_job.status, "completed")
            self.assertEqual(stored_job.businesses_processed, 1)
            self.assertEqual(stored_job.websites_accessed, 1)
            self.assertEqual(stored_job.emails_discovered, 1)
            self.assertEqual(stored_lead.public_email, "hello@cafe.example.test")
            self.assertEqual(record.source_url, "https://cafe.example.test/contact")
            self.assertEqual(record.email_type, "general")
            self.assertEqual(record.extraction_method, "mailto_link")
            self.assertEqual(attempt.status, "found")

    def test_api_creates_bounded_background_job_for_selected_leads(self) -> None:
        with self.Session() as db:
            lead = self._lead(db)
            country_id, niche_id, region_id, city_id = (
                lead.country_id, lead.niche_id, lead.region_id, lead.city_id
            )
            background = BackgroundTasks()
            with patch("email_discovery_api.SessionLocal", self.Session):
                payload = create_email_discovery_job(
                    EmailDiscoveryRequest(
                        country_id=country_id,
                        niche_id=niche_id,
                        region_id=region_id,
                        city_id=city_id,
                        max_businesses=1,
                        confirm_compliance=True,
                    ),
                    background,
                    db,
                )
                self.assertEqual(payload["status"], "queued")
                self.assertEqual(payload["requested_businesses"], 1)
                self.assertEqual(len(background.tasks), 1)
                result = EmailSiteResult(
                    status="no_email",
                    emails=[],
                    pages_checked=1,
                    website_accessed=True,
                )
                with patch("email_discovery_api.discover_emails_for_website", return_value=result):
                    task = background.tasks[0]
                    task.func(*task.args, **task.kwargs)

        with self.Session() as db:
            job = db.get(EmailDiscoveryJob, payload["id"])
            self.assertEqual(job.status, "completed")
            self.assertEqual(job.businesses_without_email, 1)
            self.assertEqual(db.scalar(select(func.count()).select_from(EmailDiscoveryAttempt).where(
                EmailDiscoveryAttempt.job_id == job.id
            )), 1)

    def test_api_rejects_unconfirmed_compliance_before_creating_job(self) -> None:
        with self.Session() as db:
            lead = self._lead(db)
            with self.assertRaises(HTTPException) as raised:
                create_email_discovery_job(
                    EmailDiscoveryRequest(
                        country_id=lead.country_id,
                        niche_id=lead.niche_id,
                        confirm_compliance=False,
                    ),
                    BackgroundTasks(),
                    db,
                )
        self.assertEqual(raised.exception.status_code, 400)


if __name__ == "__main__":
    unittest.main()
