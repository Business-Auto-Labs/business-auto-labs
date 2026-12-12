"""Deterministic coverage for Phase 6; tests never send DNS or SMTP traffic."""
from __future__ import annotations

import unittest
import tempfile
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch

import dns.exception
import dns.resolver
from sqlalchemy import URL, func, select
from sqlalchemy.orm import sessionmaker

from database import build_engine
from email_validation import EmailCheck, validate_business_email
from email_validation_api import list_email_contacts, recheck_email_contact
from models import Country, EmailVerification, Lead, LeadContact, Niche, Organization, Region, City
from run_migrations import upgrade


class FakeRecord:
    def __init__(self, *, exchange: str = "", preference: int = 0, text: str = "") -> None:
        self.exchange = exchange
        self.preference = preference
        self.text = text

    def __str__(self) -> str:
        return self.text


class FakeResolver:
    def __init__(self, outcomes: dict[str, object]) -> None:
        self.outcomes = outcomes
        self.queries: list[str] = []

    def resolve(self, domain: str, record_type: str, *, lifetime: float):
        self.queries.append(record_type)
        outcome = self.outcomes[record_type]
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


class EmailValidationTests(unittest.TestCase):
    def test_invalid_syntax_skips_dns(self) -> None:
        resolver = FakeResolver({})
        result = validate_business_email("not-an-email", resolver=resolver)
        self.assertEqual(result.status, "invalid")
        self.assertEqual(result.syntax_status, "invalid_syntax")
        self.assertEqual(result.domain_status, "not_checked")
        self.assertEqual(resolver.queries, [])

    def test_mx_presence_does_not_claim_mailbox_exists(self) -> None:
        resolver = FakeResolver({"MX": [FakeRecord(exchange="mx.example.test.", preference=10)]})
        result = validate_business_email("sales@example.com", resolver=resolver)
        self.assertEqual(result.status, "unknown")
        self.assertEqual(result.syntax_status, "valid_syntax")
        self.assertEqual(result.domain_status, "domain_valid")
        self.assertEqual(result.mx_status, "mx_present")
        self.assertEqual(result.mailbox_status, "unknown")
        self.assertEqual(resolver.queries, ["MX"])

    def test_null_mx_is_marked_risky(self) -> None:
        resolver = FakeResolver({"MX": [FakeRecord(exchange=".", preference=0)]})
        result = validate_business_email("sales@example.com", resolver=resolver)
        self.assertEqual(result.domain_status, "domain_valid")
        self.assertEqual(result.mx_status, "mx_missing")
        self.assertEqual(result.risk_status, "risky")
        self.assertEqual(result.status, "risky")

    def test_domain_with_address_but_no_mx_is_risky(self) -> None:
        resolver = FakeResolver({
            "MX": dns.resolver.NoAnswer(),
            "A": [FakeRecord(text="192.0.2.25")],
            "AAAA": dns.resolver.NoAnswer(),
        })
        result = validate_business_email("hello@example.com", resolver=resolver)
        self.assertEqual(result.status, "risky")
        self.assertEqual(result.domain_status, "domain_valid")
        self.assertEqual(result.mx_status, "mx_missing")
        self.assertEqual(result.risk_status, "risky")

    def test_nxdomain_is_invalid_without_mailbox_claim(self) -> None:
        resolver = FakeResolver({
            "MX": dns.resolver.NoAnswer(),
            "A": dns.resolver.NXDOMAIN(),
            "AAAA": dns.resolver.NXDOMAIN(),
        })
        result = validate_business_email("hello@example.com", resolver=resolver)
        self.assertEqual(result.status, "invalid")
        self.assertEqual(result.domain_status, "domain_invalid")
        self.assertEqual(result.mailbox_status, "unknown")

    def test_dns_failure_is_unknown(self) -> None:
        resolver = FakeResolver({"MX": dns.exception.Timeout("timeout")})
        result = validate_business_email("hello@example.com", resolver=resolver)
        self.assertEqual(result.status, "unknown")
        self.assertEqual(result.domain_status, "unknown")
        self.assertEqual(result.mx_status, "unknown")


class EmailValidationAPITests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory(prefix="bal-phase6-validation-")
        self.url = URL.create("sqlite", database=str(Path(self.temp_dir.name) / "validation.sqlite3"))
        upgrade(self.url)
        self.engine = build_engine(self.url)
        self.Session = sessionmaker(bind=self.engine, expire_on_commit=False)

        with self.Session() as db:
            organization = db.scalar(select(Organization).where(Organization.slug == "business-automation-labs-workspace"))
            country = db.scalar(select(Country).where(Country.code == "IN"))
            niche = db.scalar(select(Niche).where(Niche.slug == "cafes"))
            region = db.scalar(select(Region).where(Region.country_id == country.id).limit(1))
            city = db.scalar(select(City).where(City.region_id == region.id).limit(1))
            lead = Lead(
                organization_id=organization.id,
                business_name="Test Cafe",
                niche_id=niche.id,
                country_id=country.id,
                region_id=region.id,
                city_id=city.id,
                public_email="hello@example.com",
                crm_status="discovered",
            )
            db.add(lead)
            db.flush()
            contact = LeadContact(
                lead_id=lead.id,
                contact_type="email",
                value="hello@example.com",
                normalized_value="hello@example.com",
                is_primary=True,
                is_public=True,
            )
            db.add(contact)
            db.commit()
            self.contact_id = contact.id

    def tearDown(self) -> None:
        self.engine.dispose()
        self.temp_dir.cleanup()

    def test_manual_recheck_persists_stage_history_and_filter_results(self) -> None:
        check = EmailCheck(
            status="unknown",
            syntax_status="valid_syntax",
            domain_status="domain_valid",
            mx_status="mx_present",
            risk_status="not_risky",
            mailbox_status="unknown",
            dns_records={"MX": [{"preference": 10, "exchange": "mx.example.com"}]},
            result_details="MX is present; mailbox not tested.",
        )
        with self.Session() as db:
            test_admin = SimpleNamespace(role="admin", id=1)
            before = list_email_contacts(filter="not_checked", limit=500, actor=test_admin, db=db)
            self.assertEqual(len(before), 1)
            self.assertEqual(before[0]["mailbox_status"], "not_checked")
            with patch("email_validation_api.validate_business_email", return_value=check):
                payload = recheck_email_contact(self.contact_id, db)
            self.assertEqual(payload["syntax_status"], "valid_syntax")
            self.assertEqual(payload["mx_status"], "mx_present")
            self.assertEqual(payload["mailbox_status"], "unknown")
            self.assertEqual(len(list_email_contacts(filter="mx_present", limit=500, actor=test_admin, db=db)), 1)
            self.assertEqual(len(list_email_contacts(filter="not_checked", limit=500, actor=test_admin, db=db)), 0)
            self.assertEqual(db.scalar(select(func.count()).select_from(EmailVerification)), 1)


if __name__ == "__main__":
    unittest.main()
