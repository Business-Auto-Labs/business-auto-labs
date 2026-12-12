"""Phase 9 campaign preparation tests use temporary SQLite and never send email."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import URL, select
from sqlalchemy.orm import sessionmaker

from database import build_engine, get_db
from main import app
from models import (
    Country, Lead, Niche, Organization, PublicBusinessEmail, SuppressionRecord,
)
from run_migrations import upgrade


class CampaignAPITests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory(prefix="bal-phase9-campaign-")
        self.url = URL.create("sqlite", database=str(Path(self.temp_dir.name) / "campaign.sqlite3"))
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
            "email": "admin@example.test",
            "password": "correct-horse-battery-staple",
        })
        self.assertEqual(setup.status_code, 201, setup.text)
        with self.Session() as db:
            self.organization = db.scalar(select(Organization).where(Organization.slug == "business-automation-labs-workspace"))
            self.country = db.scalar(select(Country).where(Country.code == "IN"))
            self.niche = db.scalar(select(Niche).where(Niche.slug == "cafes"))
            self.contactable = Lead(
                organization_id=self.organization.id,
                business_name="Public Email Cafe",
                niche_id=self.niche.id,
                country_id=self.country.id,
                public_email="hello@cafe.example.test",
                crm_status="discovered",
                qualification_score=80,
            )
            self.suppressed = Lead(
                organization_id=self.organization.id,
                business_name="Suppressed Cafe",
                niche_id=self.niche.id,
                country_id=self.country.id,
                public_email="stop@cafe.example.test",
                crm_status="discovered",
            )
            self.do_not_contact = Lead(
                organization_id=self.organization.id,
                business_name="Do Not Contact Cafe",
                niche_id=self.niche.id,
                country_id=self.country.id,
                public_email="no@cafe.example.test",
                crm_status="do_not_contact",
            )
            db.add_all([self.contactable, self.suppressed, self.do_not_contact])
            db.flush()
            db.add(SuppressionRecord(
                organization_id=self.organization.id,
                value="stop@cafe.example.test",
                normalized_value="stop@cafe.example.test",
                suppression_type="email",
                reason="User opted out",
            ))
            db.commit()
            self.contactable_id = self.contactable.id
            self.suppressed_id = self.suppressed.id
            self.do_not_contact_id = self.do_not_contact.id

    def tearDown(self) -> None:
        app.dependency_overrides.pop(get_db, None)
        self.engine.dispose()
        self.temp_dir.cleanup()

    def test_campaign_creation_contact_suppression_and_draft_only_workflow(self) -> None:
        created = self.client.post("/api/v1/crm/campaigns", json={
            "name": "Mumbai cafe introduction",
            "description": "Manual preparation only",
            "niche_ids": [self.niche.id],
        })
        self.assertEqual(created.status_code, 201, created.text)
        campaign = created.json()
        campaign_id = campaign["id"]

        eligible = self.client.get("/api/v1/crm/campaigns/leads/eligible", params={
            "niche_id": self.niche.id,
            "country_id": self.country.id,
        })
        self.assertEqual(eligible.status_code, 200, eligible.text)
        self.assertEqual([row["id"] for row in eligible.json()["items"]], [self.contactable_id])

        rejected = self.client.post(f"/api/v1/crm/campaigns/{campaign_id}/contacts", json={
            "lead_ids": [self.contactable_id, self.suppressed_id],
        })
        self.assertEqual(rejected.status_code, 422)
        added = self.client.post(f"/api/v1/crm/campaigns/{campaign_id}/contacts", json={
            "lead_ids": [self.contactable_id],
        })
        self.assertEqual(added.status_code, 201, added.text)
        self.assertEqual(added.json()["added"], 1)
        duplicate = self.client.post(f"/api/v1/crm/campaigns/{campaign_id}/contacts", json={
            "lead_ids": [self.contactable_id],
        })
        self.assertEqual(duplicate.status_code, 201, duplicate.text)
        self.assertEqual(duplicate.json()["added"], 0)

        draft = self.client.post(f"/api/v1/crm/campaigns/{campaign_id}/drafts", json={
            "lead_id": self.contactable_id,
            "subject": "A question for {{business_name}}",
            "body": "Hello {{business_name}},\n\nWould a short call be useful?",
        })
        self.assertEqual(draft.status_code, 201, draft.text)
        self.assertEqual(draft.json()["status"], "draft")
        detail = self.client.get(f"/api/v1/crm/campaigns/{campaign_id}")
        self.assertEqual(detail.status_code, 200, detail.text)
        self.assertEqual(detail.json()["contact_count"], 1)
        self.assertEqual(detail.json()["draft_count"], 1)
        self.assertEqual(detail.json()["contacts"][0]["email"], "hello@cafe.example.test")

    def test_campaign_and_draft_are_workspace_scoped_and_writes_require_origin(self) -> None:
        campaign = self.client.post("/api/v1/crm/campaigns", json={"name": "Scoped campaign"}).json()
        self.assertEqual(self.client.get("/api/v1/crm/campaigns/999999").status_code, 404)
        no_origin = TestClient(app)
        self.assertEqual(no_origin.post("/api/v1/crm/campaigns", json={"name": "No origin"}).status_code, 403)
        self.assertEqual(self.client.post(f"/api/v1/crm/campaigns/{campaign['id']}/drafts", json={
            "lead_id": self.suppressed_id,
            "subject": "No",
            "body": "Do not send",
        }).status_code, 422)

    def test_private_apis_require_login_and_configuration_changes_require_manager(self) -> None:
        anonymous = TestClient(app)
        self.assertEqual(anonymous.get("/api/v1/configuration/catalog").status_code, 401)
        campaign = self.client.post("/api/v1/crm/campaigns", json={"name": "Manager-only contact set"}).json()
        self.client.post(f"/api/v1/crm/campaigns/{campaign['id']}/contacts", json={
            "lead_ids": [self.contactable_id],
        })
        self.client.post(f"/api/v1/crm/campaigns/{campaign['id']}/drafts", json={
            "lead_id": self.contactable_id,
            "subject": "Private lead draft",
            "body": "Private draft content",
        })
        member = self.client.post("/api/v1/crm/team", json={
            "display_name": "Test Caller",
            "email": "caller@example.test",
            "role": "team_member",
            "temporary_password": "another-correct-horse-staple",
        })
        self.assertEqual(member.status_code, 201, member.text)
        self.client.post("/api/v1/crm/logout")
        login = self.client.post("/api/v1/crm/login", json={
            "email": "caller@example.test",
            "password": "another-correct-horse-staple",
        })
        self.assertEqual(login.status_code, 200, login.text)
        self.assertEqual(self.client.get("/api/v1/configuration/catalog").status_code, 200)
        team_campaign = self.client.get(f"/api/v1/crm/campaigns/{campaign['id']}")
        self.assertEqual(team_campaign.status_code, 200, team_campaign.text)
        self.assertEqual(team_campaign.json()["contact_count"], 0)
        self.assertEqual(team_campaign.json()["draft_count"], 0)
        self.assertEqual(team_campaign.json()["contacts"], [])
        self.assertEqual(team_campaign.json()["drafts"], [])
        forbidden = self.client.post("/api/v1/niches", json={"name": "Unauthorized niche"})
        self.assertEqual(forbidden.status_code, 403, forbidden.text)


if __name__ == "__main__":
    unittest.main()
