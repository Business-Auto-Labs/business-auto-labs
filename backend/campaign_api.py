"""Campaign preparation APIs. This module stores drafts only and never sends mail."""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from crm_api import _current_user, _visibility_condition, _workspace_id, _require_manager
from database import get_db
from models import (
    Campaign, CampaignContact, CampaignNiche, City, Country, DoNotContact,
    EmailDraft, Lead, LeadContact, Niche, PublicBusinessEmail, Region,
    SuppressionRecord, User,
)


router = APIRouter(prefix="/api/v1/crm/campaigns", tags=["campaign preparation"])


class Payload(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class CampaignCreate(Payload):
    name: str = Field(min_length=2, max_length=150)
    description: str | None = Field(default=None, max_length=2000)
    niche_ids: list[int] = Field(default_factory=list, max_length=30)


class CampaignUpdate(Payload):
    name: str = Field(min_length=2, max_length=150)
    description: str | None = Field(default=None, max_length=2000)
    status: Literal["draft", "preparing", "archived"]


class ContactSelection(Payload):
    lead_ids: list[int] = Field(min_length=1, max_length=100)


class DraftCreate(Payload):
    subject: str = Field(min_length=1, max_length=500)
    body: str = Field(min_length=1, max_length=10000)
    lead_id: int | None = Field(default=None, gt=0)


class DraftUpdate(Payload):
    subject: str = Field(min_length=1, max_length=500)
    body: str = Field(min_length=1, max_length=10000)


def _campaign(db: Session, organization_id: int, campaign_id: int) -> Campaign:
    campaign = db.scalar(select(Campaign).where(
        Campaign.id == campaign_id,
        Campaign.organization_id == organization_id,
    ))
    if campaign is None:
        raise HTTPException(status_code=404, detail="Campaign was not found in this workspace.")
    return campaign


def _email_values(db: Session, lead: Lead) -> list[str]:
    values: list[str] = []
    if lead.public_email:
        values.append(lead.public_email)
    values.extend(db.scalars(select(PublicBusinessEmail.email_address).where(
        PublicBusinessEmail.lead_id == lead.id,
    ).order_by(PublicBusinessEmail.discovered_at.desc(), PublicBusinessEmail.id.desc())).all())
    values.extend(db.scalars(select(LeadContact.value).where(
        LeadContact.lead_id == lead.id,
        LeadContact.contact_type.ilike("email"),
        LeadContact.is_public.is_(True),
    ).order_by(LeadContact.is_primary.desc(), LeadContact.id)).all())
    unique: list[str] = []
    seen: set[str] = set()
    for value in values:
        normalized = value.strip().casefold()
        if normalized and normalized not in seen:
            seen.add(normalized)
            unique.append(value.strip())
    return unique


def _eligible_email(db: Session, lead: Lead, organization_id: int) -> str | None:
    if lead.crm_status == "do_not_contact":
        return None
    values = _email_values(db, lead)
    if not values:
        return None
    snapshot_key = f"campaign_suppression_snapshot:{organization_id}"
    snapshot = db.info.get(snapshot_key)
    if snapshot is None:
        suppressions = db.scalars(select(SuppressionRecord).where(
            or_(SuppressionRecord.organization_id == organization_id, SuppressionRecord.organization_id.is_(None)),
        )).all()
        suppressed_addresses = {
            (item.normalized_value or item.value).strip().casefold()
            for item in suppressions if item.suppression_type.casefold() == "email"
        }
        suppressed_domains = {
            (item.normalized_value or item.value).strip().lstrip("@").casefold()
            for item in suppressions if item.suppression_type.casefold() == "domain"
        }
        dnc_values = {
            item.normalized_value.strip().casefold()
            for item in db.scalars(select(DoNotContact).where(
                or_(DoNotContact.organization_id == organization_id, DoNotContact.organization_id.is_(None)),
            )).all()
        }
        snapshot = (suppressed_addresses, suppressed_domains, dnc_values)
        db.info[snapshot_key] = snapshot
    suppressed_addresses, suppressed_domains, dnc_values = snapshot
    for value in values:
        normalized = value.strip().casefold()
        domain = normalized.rsplit("@", 1)[-1] if "@" in normalized else ""
        if normalized in suppressed_addresses or domain in suppressed_domains or normalized in dnc_values:
            continue
        return value
    return None


def _campaign_payload(db: Session, campaign: Campaign, actor: User) -> dict[str, Any]:
    visibility = _visibility_condition(actor)
    contact_query = select(CampaignContact).join(Lead, CampaignContact.lead_id == Lead.id).options(
        joinedload(CampaignContact.lead),
    ).where(
        CampaignContact.campaign_id == campaign.id,
        Lead.organization_id == campaign.organization_id,
    )
    contact_count_query = select(func.count(CampaignContact.id)).join(Lead, CampaignContact.lead_id == Lead.id).where(
        CampaignContact.campaign_id == campaign.id,
        Lead.organization_id == campaign.organization_id,
    )
    if visibility is not None:
        contact_query = contact_query.where(visibility)
        contact_count_query = contact_count_query.where(visibility)
    contacts = db.scalars(contact_query.order_by(CampaignContact.created_at.desc(), CampaignContact.id.desc()).limit(100)).all()
    contact_count = db.scalar(contact_count_query) or 0
    visible_lead = select(Lead.id).where(
        Lead.id == EmailDraft.lead_id,
        Lead.organization_id == campaign.organization_id,
    )
    if visibility is not None:
        visible_lead = visible_lead.where(visibility)
    draft_scope = or_(EmailDraft.lead_id.is_(None), visible_lead.exists())
    drafts = db.scalars(select(EmailDraft).where(
        EmailDraft.campaign_id == campaign.id,
        draft_scope,
    ).order_by(EmailDraft.updated_at.desc(), EmailDraft.id.desc()).limit(100)).all()
    draft_count = db.scalar(select(func.count(EmailDraft.id)).where(
        EmailDraft.campaign_id == campaign.id,
        draft_scope,
    )) or 0
    niches = db.scalars(select(Niche).join(CampaignNiche).where(
        CampaignNiche.campaign_id == campaign.id,
    ).order_by(Niche.name)).all()
    return {
        "id": campaign.id,
        "name": campaign.name,
        "description": campaign.description,
        "status": campaign.status,
        "created_at": campaign.created_at.isoformat(),
        "updated_at": campaign.updated_at.isoformat(),
        "niches": [{"id": niche.id, "name": niche.name} for niche in niches],
        "contact_count": contact_count,
        "draft_count": draft_count,
        "contacts_truncated": contact_count > len(contacts),
        "drafts_truncated": draft_count > len(drafts),
        "contacts": [
            {
                "id": item.id,
                "lead_id": item.lead_id,
                "business_name": item.lead.business_name,
                "email": _eligible_email(db, item.lead, campaign.organization_id or 0),
                "status": item.status,
                "created_at": item.created_at.isoformat(),
            }
            for item in contacts
        ],
        "drafts": [
            {
                "id": item.id,
                "lead_id": item.lead_id,
                "subject": item.subject,
                "body": item.body,
                "status": item.status,
                "updated_at": item.updated_at.isoformat(),
            }
            for item in drafts
        ],
    }


def _visible_contact_count(db: Session, campaign: Campaign, actor: User) -> int:
    query = select(func.count(CampaignContact.id)).join(Lead, CampaignContact.lead_id == Lead.id).where(
        CampaignContact.campaign_id == campaign.id,
        Lead.organization_id == campaign.organization_id,
    )
    visibility = _visibility_condition(actor)
    if visibility is not None:
        query = query.where(visibility)
    return db.scalar(query) or 0


def _visible_draft_count(db: Session, campaign: Campaign, actor: User) -> int:
    visible_lead = select(Lead.id).where(
        Lead.id == EmailDraft.lead_id,
        Lead.organization_id == campaign.organization_id,
    )
    visibility = _visibility_condition(actor)
    if visibility is not None:
        visible_lead = visible_lead.where(visibility)
    return db.scalar(select(func.count(EmailDraft.id)).where(
        EmailDraft.campaign_id == campaign.id,
        or_(EmailDraft.lead_id.is_(None), visible_lead.exists()),
    )) or 0


@router.get("")
def list_campaigns(
    actor: User = Depends(_current_user),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    organization_id = _workspace_id(db)
    campaigns = db.scalars(select(Campaign).where(
        Campaign.organization_id == organization_id,
    ).order_by(Campaign.updated_at.desc(), Campaign.id.desc())).all()
    result: list[dict[str, Any]] = []
    for item in campaigns:
        result.append({
            "id": item.id,
            "name": item.name,
            "description": item.description,
            "status": item.status,
            "created_at": item.created_at.isoformat(),
            "updated_at": item.updated_at.isoformat(),
            "contact_count": _visible_contact_count(db, item, actor),
            "draft_count": _visible_draft_count(db, item, actor),
        })
    return result


@router.post("", status_code=201)
def create_campaign(
    payload: CampaignCreate,
    actor: User = Depends(_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _require_manager(actor)
    organization_id = _workspace_id(db)
    niche_ids = sorted(set(payload.niche_ids))
    if any(item <= 0 for item in niche_ids):
        raise HTTPException(status_code=422, detail="Niche IDs must be positive.")
    if niche_ids:
        found = set(db.scalars(select(Niche.id).where(
            Niche.id.in_(niche_ids), Niche.is_active.is_(True),
        )).all())
        if found != set(niche_ids):
            raise HTTPException(status_code=422, detail="Choose active niches from the CRM catalog.")
    campaign = Campaign(
        organization_id=organization_id,
        name=payload.name,
        description=payload.description,
        niche_filter=None,
        status="draft",
    )
    db.add(campaign)
    try:
        db.flush()
        for niche_id in niche_ids:
            db.add(CampaignNiche(campaign_id=campaign.id, niche_id=niche_id))
        db.commit()
        db.refresh(campaign)
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(status_code=409, detail="A campaign with that name already exists.") from error
    return _campaign_payload(db, campaign, actor)


@router.patch("/{campaign_id}")
def update_campaign(
    campaign_id: int,
    payload: CampaignUpdate,
    actor: User = Depends(_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _require_manager(actor)
    campaign = _campaign(db, _workspace_id(db), campaign_id)
    campaign.name = payload.name
    campaign.description = payload.description
    campaign.status = payload.status
    try:
        db.commit()
        db.refresh(campaign)
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(status_code=409, detail="A campaign with that name already exists.") from error
    return _campaign_payload(db, campaign, actor)


@router.get("/{campaign_id}")
def get_campaign(
    campaign_id: int,
    actor: User = Depends(_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    campaign = _campaign(db, _workspace_id(db), campaign_id)
    return _campaign_payload(db, campaign, actor)


@router.get("/leads/eligible")
def eligible_leads(
    niche_id: int | None = Query(default=None, gt=0),
    country_id: int | None = Query(default=None, gt=0),
    region_id: int | None = Query(default=None, gt=0),
    city_id: int | None = Query(default=None, gt=0),
    q: str | None = Query(default=None, max_length=255),
    limit: int = Query(default=50, ge=1, le=100),
    actor: User = Depends(_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    organization_id = _workspace_id(db)
    has_public_email = or_(
        Lead.public_email.is_not(None) & (func.trim(Lead.public_email) != ""),
        select(PublicBusinessEmail.id).where(PublicBusinessEmail.lead_id == Lead.id).exists(),
        select(LeadContact.id).where(
            LeadContact.lead_id == Lead.id,
            LeadContact.contact_type.ilike("email"),
            LeadContact.is_public.is_(True),
        ).exists(),
    )
    conditions = [Lead.organization_id == organization_id, has_public_email, Lead.crm_status != "do_not_contact"]
    visibility = _visibility_condition(actor)
    if visibility is not None:
        conditions.append(visibility)
    for value, column in ((niche_id, Lead.niche_id), (country_id, Lead.country_id), (region_id, Lead.region_id), (city_id, Lead.city_id)):
        if value is not None:
            conditions.append(column == value)
    if q and q.strip():
        term = f"%{q.strip()}%"
        conditions.append(or_(Lead.business_name.ilike(term), Lead.business_category.ilike(term)))
    candidates = db.scalars(select(Lead).where(*conditions).order_by(
        Lead.qualification_score.desc(), Lead.business_name,
    ).limit(1000)).all()
    rows: list[dict[str, Any]] = []
    for lead in candidates:
        email = _eligible_email(db, lead, organization_id)
        if email is None:
            continue
        rows.append({
            "id": lead.id,
            "business_name": lead.business_name,
            "email": email,
            "niche": lead.niche.name if lead.niche else None,
            "country": lead.country.name if lead.country else None,
            "region": lead.region.name if lead.region else None,
            "city": lead.city.name if lead.city else None,
            "score": round(lead.qualification_score / 10),
        })
        if len(rows) >= limit:
            break
    return {"items": rows, "showing": len(rows), "candidates_checked": len(candidates), "limit": limit}


@router.post("/{campaign_id}/contacts", status_code=201)
def add_campaign_contacts(
    campaign_id: int,
    payload: ContactSelection,
    actor: User = Depends(_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _require_manager(actor)
    organization_id = _workspace_id(db)
    campaign = _campaign(db, organization_id, campaign_id)
    if len(set(payload.lead_ids)) != len(payload.lead_ids) or any(item <= 0 for item in payload.lead_ids):
        raise HTTPException(status_code=422, detail="Select distinct, positive lead IDs.")
    leads = db.scalars(select(Lead).where(
        Lead.id.in_(payload.lead_ids),
        Lead.organization_id == organization_id,
        _visibility_condition(actor) if _visibility_condition(actor) is not None else True,
    )).all()
    by_id = {lead.id: lead for lead in leads}
    if len(by_id) != len(payload.lead_ids):
        raise HTTPException(status_code=404, detail="One or more leads were not found in your workspace.")
    eligible = {lead.id: _eligible_email(db, lead, organization_id) for lead in leads}
    rejected = [lead_id for lead_id, email in eligible.items() if email is None]
    if rejected:
        raise HTTPException(status_code=422, detail="Remove leads without an eligible public email or with a do-not-contact/suppression match.")
    existing = set(db.scalars(select(CampaignContact.lead_id).where(
        CampaignContact.campaign_id == campaign.id,
        CampaignContact.lead_id.in_(payload.lead_ids),
    )).all())
    for lead_id in payload.lead_ids:
        if lead_id not in existing:
            db.add(CampaignContact(campaign_id=campaign.id, lead_id=lead_id, status="prepared"))
    db.commit()
    return {"added": len(set(payload.lead_ids) - existing), "already_in_campaign": len(existing)}


@router.post("/{campaign_id}/drafts", status_code=201)
def create_email_draft(
    campaign_id: int,
    payload: DraftCreate,
    actor: User = Depends(_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    organization_id = _workspace_id(db)
    campaign = _campaign(db, organization_id, campaign_id)
    if payload.lead_id is not None:
        contact = db.scalar(select(CampaignContact).where(
            CampaignContact.campaign_id == campaign.id,
            CampaignContact.lead_id == payload.lead_id,
        ))
        if contact is None:
            raise HTTPException(status_code=422, detail="Add this lead to the campaign before writing a personalized draft.")
        lead_query = select(Lead).where(Lead.id == payload.lead_id, Lead.organization_id == organization_id)
        visibility = _visibility_condition(actor)
        if visibility is not None:
            lead_query = lead_query.where(visibility)
        lead = db.scalar(lead_query)
        if lead is None or _eligible_email(db, lead, organization_id) is None:
            raise HTTPException(status_code=422, detail="This lead no longer has an eligible public email address.")
    draft = EmailDraft(
        campaign_id=campaign.id,
        lead_id=payload.lead_id,
        created_by_user_id=actor.id,
        subject=payload.subject,
        body=payload.body,
        status="draft",
    )
    db.add(draft)
    db.commit()
    db.refresh(draft)
    return {"id": draft.id, "campaign_id": draft.campaign_id, "lead_id": draft.lead_id, "subject": draft.subject, "body": draft.body, "status": draft.status, "updated_at": draft.updated_at.isoformat()}


@router.patch("/drafts/{draft_id}")
def update_email_draft(
    draft_id: int,
    payload: DraftUpdate,
    actor: User = Depends(_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    organization_id = _workspace_id(db)
    draft = db.scalar(select(EmailDraft).join(Campaign).where(
        EmailDraft.id == draft_id,
        Campaign.organization_id == organization_id,
    ))
    if draft is None:
        raise HTTPException(status_code=404, detail="Draft was not found in this workspace.")
    if draft.lead_id is not None:
        lead_query = select(Lead).where(Lead.id == draft.lead_id, Lead.organization_id == organization_id)
        visibility = _visibility_condition(actor)
        if visibility is not None:
            lead_query = lead_query.where(visibility)
        lead = db.scalar(lead_query)
        if lead is None or _eligible_email(db, lead, organization_id) is None:
            raise HTTPException(status_code=422, detail="This lead no longer has an eligible public email address.")
    draft.subject = payload.subject
    draft.body = payload.body
    draft.status = "draft"
    db.commit()
    db.refresh(draft)
    return {"id": draft.id, "campaign_id": draft.campaign_id, "lead_id": draft.lead_id, "subject": draft.subject, "body": draft.body, "status": draft.status, "updated_at": draft.updated_at.isoformat()}
