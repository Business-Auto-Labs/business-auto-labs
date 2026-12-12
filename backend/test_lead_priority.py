from __future__ import annotations

import asyncio
import csv
import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import URL, select
from sqlalchemy.orm import sessionmaker

from crm_api import LeadFilterOptions, _filtered_statement, _lead_select, export_leads_csv
from crm_services import discover_or_merge_lead
from database import build_engine
from configuration_api import WORKSPACE_SLUG
from lead_scoring import calculate_qualification, normalize_scoring_rules
from models import Country, Lead, LeadContact, LeadScore, Niche, Organization
from run_migrations import upgrade


class LeadPriorityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory(prefix="bal-lead-priority-")
        self.url = URL.create("sqlite", database=str(Path(self.temp_dir.name) / "priority.sqlite3"))
        upgrade(self.url)
        self.engine = build_engine(self.url)
        self.Session = sessionmaker(bind=self.engine, expire_on_commit=False)

    def tearDown(self) -> None:
        self.engine.dispose()
        self.temp_dir.cleanup()

    def _base_records(self, db):
        organization = db.scalar(select(Organization).where(Organization.slug == WORKSPACE_SLUG))
        if organization is None:
            organization = Organization(name="Priority Test Org", slug=WORKSPACE_SLUG)
            db.add(organization)
        niche = Niche(name="Priority Test Dental Clinics", slug="priority-test-dental-clinics", business_categories=["dentist"])
        country = Country(name="Testland", code="TP")
        db.add_all([niche, country])
        db.commit()
        return organization, niche, country

    def test_saved_legacy_niche_rules_normalize_to_phone_first_defaults(self) -> None:
        legacy = {"factor_points": {
            "website": 6, "public_email": 4, "public_phone": 6,
            "category_match": 8, "location_recorded": 4, "online_enquiry": 12,
            "booking_process": 24, "business_size_evidence": 8, "specific_opportunity": 28,
        }}
        rules = normalize_scoring_rules(legacy, "cafes")
        self.assertEqual(rules["factor_points"]["public_phone"], 22)

    def test_whitespace_phone_is_not_scored_as_a_public_phone(self) -> None:
        lead = SimpleNamespace(
            public_phone=" ", public_email=None, public_emails=[], contacts=[],
            business_category=None, city_id=None, region_id=None, address=None,
            website=None, qualification_evidence={},
        )
        niche = SimpleNamespace(slug="cafes", scoring_rules=None, business_categories=[])
        result = calculate_qualification(lead, niche)
        phone = next(item for item in result["factors"] if item["key"] == "public_phone")
        self.assertEqual(phone["status"], "not_recorded")
        self.assertEqual(phone["points_awarded"], 0)

    def test_benefit_and_saving_together_outweigh_phone_signal(self) -> None:
        lead = SimpleNamespace(
            public_phone="+91 20 5555 0100", public_email=None, public_emails=[], contacts=[],
            business_category=None, city_id=None, region_id=None, address=None,
            website=None, qualification_evidence={
                "automation_benefit": True, "cost_saving_potential": True,
            },
        )
        niche = SimpleNamespace(slug="cafes", scoring_rules=None, business_categories=[])
        result = calculate_qualification(lead, niche)
        self.assertEqual(result["score"], 47)

    def test_new_discoveries_receive_saved_explainable_scores(self) -> None:
        with self.Session() as db:
            organization, niche, country = self._base_records(db)
            lead = discover_or_merge_lead(
                db,
                organization_id=organization.id,
                niche_id=niche.id,
                country_id=country.id,
                business_name="Callable Dental Test",
                business_category="dentist",
                website="https://example.test",
                public_phone="+91 20 5555 0100",
            )
            db.flush()
            saved_score = db.scalar(
                select(LeadScore)
                .where(LeadScore.lead_id == lead.id)
                .order_by(LeadScore.created_at.desc(), LeadScore.id.desc())
                .limit(1)
            )
            self.assertGreaterEqual(lead.qualification_score, 22)
            self.assertIsNotNone(saved_score)
            self.assertEqual(saved_score.score_type, "calculated")
            self.assertIn("rules_snapshot", saved_score.factors)

    def test_call_list_excludes_email_only_and_sorts_phone_ahead_of_score(self) -> None:
        with self.Session() as db:
            organization, niche, country = self._base_records(db)
            email_only = discover_or_merge_lead(
                db, organization_id=organization.id, niche_id=niche.id, country_id=country.id,
                business_name="Email Only Test", public_email="public@example.test", score=99,
            )
            phone_lead = discover_or_merge_lead(
                db, organization_id=organization.id, niche_id=niche.id, country_id=country.id,
                business_name="Phone Test", score=5,
            )
            db.add(LeadContact(
                lead_id=phone_lead.id, contact_type="Phone", value="+91 20 5555 0101",
                normalized_value="legacy-phone-test", is_primary=True, is_public=True,
            ))
            db.flush()

            call_filter = LeadFilterOptions(phone_required=True)
            callable_rows = db.scalars(
                select(Lead).where(*_filtered_statement(organization.id, call_filter, None))
            ).all()
            self.assertEqual([item.id for item in callable_rows], [phone_lead.id])

            rows = db.execute(
                _lead_select(
                    organization.id, LeadFilterOptions(), "score", "desc", None,
                )
            ).unique().all()
            self.assertEqual(rows[0][0].id, phone_lead.id)
            self.assertNotEqual(email_only.id, rows[0][0].id)

    def test_contact_filters_cover_all_phone_and_email_combinations(self) -> None:
        with self.Session() as db:
            organization, niche, country = self._base_records(db)
            phone_only = discover_or_merge_lead(
                db, organization_id=organization.id, niche_id=niche.id, country_id=country.id,
                business_name="Phone Only Test", public_phone="+91 20 5555 0201",
            )
            email_only = discover_or_merge_lead(
                db, organization_id=organization.id, niche_id=niche.id, country_id=country.id,
                business_name="Email Only Filter Test", public_email="email-only@example.test",
            )
            both = discover_or_merge_lead(
                db, organization_id=organization.id, niche_id=niche.id, country_id=country.id,
                business_name="Phone And Email Test", public_phone="+91 20 5555 0203",
                public_email="both@example.test",
            )
            no_contact = discover_or_merge_lead(
                db, organization_id=organization.id, niche_id=niche.id, country_id=country.id,
                business_name="Name Only Test",
            )
            db.flush()

            def matching_ids(contact_filter: str) -> set[int]:
                conditions = _filtered_statement(
                    organization.id,
                    LeadFilterOptions(contact_filter=contact_filter),
                )
                return set(db.scalars(select(Lead.id).where(*conditions)).all())

            self.assertEqual(matching_ids("all"), {phone_only.id, email_only.id, both.id, no_contact.id})
            self.assertEqual(matching_ids("any"), {phone_only.id, email_only.id, both.id})
            self.assertEqual(matching_ids("phone"), {phone_only.id, both.id})
            self.assertEqual(matching_ids("email"), {email_only.id, both.id})
            self.assertEqual(matching_ids("email_only"), {email_only.id})
            self.assertEqual(matching_ids("both"), {both.id})
            self.assertEqual(matching_ids("none"), {no_contact.id})

    def test_csv_export_matches_applied_niche_and_contact_filters(self) -> None:
        with self.Session() as db:
            organization, niche, country = self._base_records(db)
            other_niche = Niche(name="Priority Test Cafes", slug="priority-test-cafes")
            db.add(other_niche)
            db.flush()
            phone_match = discover_or_merge_lead(
                db, organization_id=organization.id, niche_id=niche.id, country_id=country.id,
                business_name="Phone Match Test", public_phone="+91 20 5555 0301",
            )
            both_match = discover_or_merge_lead(
                db, organization_id=organization.id, niche_id=niche.id, country_id=country.id,
                business_name="Phone And Email Match Test", public_phone="+91 20 5555 0302",
                public_email="both-match@example.test",
            )
            discover_or_merge_lead(
                db, organization_id=organization.id, niche_id=niche.id, country_id=country.id,
                business_name="Email Only Match Test", public_email="email-only@example.test",
            )
            discover_or_merge_lead(
                db, organization_id=organization.id, niche_id=other_niche.id, country_id=country.id,
                business_name="Other Niche Excluded Test", public_phone="+91 20 5555 0304",
            )
            db.flush()

            def exported_names(contact_filter: str) -> set[str]:
                response = export_leads_csv(
                    q=None, country_id=None, region_id=None, city_id=None, niche_id=niche.id,
                    score_min=None, score_max=None, email_status=None, contact_filter=contact_filter,
                    status=None, source_id=None, contactable_only=False, phone_required=False,
                    sort="score", direction="desc", actor=SimpleNamespace(id=1, role="admin"), db=db,
                )

                async def collect_response() -> str:
                    chunks = [chunk async for chunk in response.body_iterator]
                    return "".join(chunk.decode("utf-8") if isinstance(chunk, bytes) else chunk for chunk in chunks)

                content = asyncio.run(collect_response())
                rows = list(csv.DictReader(io.StringIO(content.lstrip(chr(0xFEFF)))))
                return {row["Business name"] for row in rows}

            self.assertEqual(exported_names("phone"), {phone_match.business_name, both_match.business_name})
            self.assertEqual(
                exported_names("all"),
                {phone_match.business_name, both_match.business_name, "Email Only Match Test"},
            )


if __name__ == "__main__":
    unittest.main()
