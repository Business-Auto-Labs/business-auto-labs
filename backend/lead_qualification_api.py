"""Explainable qualification scores, evidence capture, and manual score history."""
from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from database import get_db
from access_control import manager_required
from crm_api import _current_user, _visibility_condition
from lead_scoring import calculate_qualification, normalize_scoring_rules
from models import Lead, LeadScore, Organization, User


WORKSPACE_SLUG = "business-automation-labs-workspace"
router = APIRouter(prefix="/api/v1/qualification", tags=["lead qualification"])


class Payload(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class EvidenceUpdate(Payload):
    online_enquiry: bool | None = None
    booking_process: bool | None = None
    business_size_indicator: str | None = Field(default=None, max_length=240)
    specific_opportunity: str | None = Field(default=None, max_length=400)
    automation_benefit: bool | None = None
    cost_saving_potential: bool | None = None
    evidence_notes: str | None = Field(default=None, max_length=1000)
    evidence_source_url: str | None = Field(default=None, max_length=512)

    @field_validator("evidence_source_url")
    @classmethod
    def validate_source_url(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        parsed = urlsplit(value.strip())
        if parsed.scheme.casefold() not in {"http", "https"} or not parsed.hostname:
            raise ValueError("Evidence source must be an HTTP or HTTPS URL.")
        if parsed.username is not None or parsed.password is not None:
            raise ValueError("Evidence source URLs cannot contain embedded credentials.")
        return value.strip()


class ManualScoreUpdate(Payload):
    score: int = Field(ge=1, le=10)
    actor_name: str = Field(min_length=2, max_length=120)
    reason: str = Field(min_length=3, max_length=500)


def _workspace_id(db: Session) -> int:
    organization_id = db.scalar(select(Organization.id).where(Organization.slug == WORKSPACE_SLUG))
    if organization_id is None:
        raise HTTPException(status_code=503, detail="The CRM workspace has not been initialized.")
    return organization_id


def _lead_or_404(db: Session, organization_id: int, lead_id: int) -> Lead:
    lead = db.scalar(
        select(Lead)
        .where(Lead.id == lead_id, Lead.organization_id == organization_id)
        .options(
            selectinload(Lead.niche),
            selectinload(Lead.country),
            selectinload(Lead.region),
            selectinload(Lead.city),
            selectinload(Lead.contacts),
            selectinload(Lead.public_emails),
        )
    )
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead was not found in this workspace.")
    return lead


def _display_score(stored_score: float) -> int:
    """Convert the established 0–100 database scale to an easy 1–10 display scale."""
    return max(1, min(10, int(float(stored_score) / 10 + 0.5)))


def _display_factors(factors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert percentage-weight contributions to points on the 1–10 display scale."""
    return [
        {
            **factor,
            "points_awarded": round(float(factor.get("points_awarded", 0)) / 10, 1),
            "points_available": round(float(factor.get("points_available", 0)) / 10, 1),
        }
        for factor in factors
    ]


def _level(score: float, has_positive_evidence: bool) -> str:
    if not has_positive_evidence:
        return "Insufficient evidence"
    if score >= 7:
        return "High priority"
    if score >= 4:
        return "Potential fit"
    if score >= 2:
        return "Early signal"
    return "Needs review"


def _history_row(item: LeadScore) -> dict[str, Any]:
    actor = item.factors.get("actor_name") if isinstance(item.factors, dict) else None
    return {
        "id": item.id,
        "score": _display_score(item.score),
        "score_type": item.score_type,
        "actor_name": actor,
        "notes": item.notes,
        "created_at": item.created_at.isoformat() if item.created_at else None,
    }


def _lead_data(lead: Lead, history: list[LeadScore]) -> dict[str, Any]:
    preview = calculate_qualification(lead, lead.niche)
    latest = history[0] if history else None
    state = "preview"
    score = preview["score"]
    level = preview["qualification_level"]
    reasons = preview["reasons"]
    factors = preview["factors"]
    opportunities = preview["potential_opportunities"]
    score_note = preview["score_note"]

    if latest is not None and latest.score_type == "manual_adjustment":
        state = "manual_override"
        score = latest.score
        level = _level(_display_score(score), True)
        actor = latest.factors.get("actor_name", "Operator")
        reasons = [f"Manually set by {actor}: {latest.notes or 'No reason supplied.'}"]
        factors = latest.factors.get("base_factors", preview["factors"])
        opportunities = latest.factors.get("potential_opportunities", preview["potential_opportunities"])
        score_note = "Manual override. The recorded reason and prior score are available in the audit history."
    elif latest is not None and latest.score_type == "calculated" and isinstance(latest.factors, dict) and latest.factors.get("rules_snapshot"):
        if latest.factors.get("rules_snapshot") == preview["rules_snapshot"]:
            if latest.factors.get("factors") == preview["factors"]:
                state = "calculated"
                score = latest.score
                level = latest.factors.get("qualification_level", preview["qualification_level"])
                reasons = latest.factors.get("reasons", preview["reasons"])
                factors = latest.factors.get("factors", preview["factors"])
                opportunities = latest.factors.get("potential_opportunities", preview["potential_opportunities"])
                score_note = latest.factors.get("score_note", preview["score_note"])
            else:
                state = "evidence_changed"
        else:
            state = "rules_changed"
    elif latest is not None:
        state = "legacy_score"
        score = lead.qualification_score
        level = _level(_display_score(score), score > 0)
        reasons = ["This earlier score has no factor breakdown. Recalculate it to see the current rule-based explanation."]
        score_note = "Historical score retained from an earlier CRM phase."

    return {
        "id": lead.id,
        "business_name": lead.business_name,
        "business_category": lead.business_category,
        "niche": {"id": lead.niche.id, "name": lead.niche.name, "slug": lead.niche.slug},
        "country": lead.country.name if lead.country else None,
        "region": lead.region.name if lead.region else None,
        "city": lead.city.name if lead.city else None,
        "website": lead.website,
        "public_email": lead.public_email or (lead.public_emails[0].email_address if lead.public_emails else None),
        "public_phone": lead.public_phone,
        "source_url": lead.original_source_url,
        "status": lead.crm_status,
        "score": _display_score(score),
        "qualification_level": level,
        "score_state": state,
        "reasons": reasons,
        "factors": _display_factors(factors),
        "potential_opportunities": opportunities,
        "score_note": score_note,
        "qualification_evidence": lead.qualification_evidence or {},
        "score_history": [_history_row(item) for item in history[:10]],
    }


def _score_and_record(db: Session, lead: Lead, *, note: str | None = None) -> list[LeadScore]:
    result = calculate_qualification(lead, lead.niche)
    lead.qualification_score = result["score"]
    history_entry = LeadScore(
        lead_id=lead.id,
        score=result["score"],
        score_type="calculated",
        factors=result,
        notes=note or result["score_note"],
    )
    db.add(history_entry)
    db.flush()
    return [history_entry]


def _history_for_leads(db: Session, lead_ids: list[int]) -> dict[int, list[LeadScore]]:
    if not lead_ids:
        return {}
    entries = db.scalars(
        select(LeadScore)
        .where(LeadScore.lead_id.in_(lead_ids))
        .order_by(LeadScore.lead_id, LeadScore.created_at.desc(), LeadScore.id.desc())
    ).all()
    result: dict[int, list[LeadScore]] = {}
    for entry in entries:
        rows = result.setdefault(entry.lead_id, [])
        if len(rows) < 10:
            rows.append(entry)
    return result


@router.get("/leads")
def list_qualification_leads(
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    niche_id: int | None = Query(default=None, gt=0),
    actor: User = Depends(_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    organization_id = _workspace_id(db)
    filters = [Lead.organization_id == organization_id]
    visibility = _visibility_condition(actor)
    if visibility is not None:
        filters.append(visibility)
    if niche_id is not None:
        filters.append(Lead.niche_id == niche_id)
    total = db.scalar(select(func.count(Lead.id)).where(*filters)) or 0
    leads = db.scalars(
        select(Lead)
        .where(*filters)
        .options(
            selectinload(Lead.niche),
            selectinload(Lead.country),
            selectinload(Lead.region),
            selectinload(Lead.city),
            selectinload(Lead.contacts),
            selectinload(Lead.public_emails),
        )
        .order_by(Lead.created_at.desc(), Lead.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    histories = _history_for_leads(db, [lead.id for lead in leads])
    return {
        "items": [_lead_data(lead, histories.get(lead.id, [])) for lead in leads],
        "total": total,
        "limit": limit,
        "offset": offset,
        "actor_attribution": "No sign-in is configured; names on manual adjustments are self-reported.",
    }


@router.post("/leads/recalculate-batch", dependencies=[Depends(manager_required)])
def recalculate_rule_based_scores(
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    organization_id = _workspace_id(db)
    latest_score_type = (
        select(LeadScore.score_type)
        .where(LeadScore.lead_id == Lead.id)
        .order_by(LeadScore.created_at.desc(), LeadScore.id.desc())
        .limit(1)
        .correlate(Lead)
        .scalar_subquery()
    )
    filters = [
        Lead.organization_id == organization_id,
        or_(latest_score_type.is_(None), latest_score_type != "manual_adjustment"),
    ]
    total = int(db.scalar(select(func.count(Lead.id)).where(*filters)) or 0)
    leads = db.scalars(
        select(Lead)
        .where(*filters)
        .options(
            selectinload(Lead.niche),
            selectinload(Lead.contacts),
            selectinload(Lead.public_emails),
        )
        .order_by(Lead.id)
        .offset(offset)
        .limit(limit)
    ).all()
    try:
        for lead in leads:
            _score_and_record(db, lead, note="Rule-based score refreshed using the current qualification weights.")
        db.commit()
    except Exception:
        db.rollback()
        raise
    next_offset = offset + len(leads)
    return {
        "updated": len(leads),
        "total": total,
        "next_offset": next_offset,
        "done": next_offset >= total,
        "manual_overrides_preserved": True,
    }


@router.post("/leads/{lead_id}/recalculate", dependencies=[Depends(manager_required)])
def recalculate_lead_score(lead_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    organization_id = _workspace_id(db)
    lead = _lead_or_404(db, organization_id, lead_id)
    try:
        _score_and_record(db, lead)
        db.commit()
        db.refresh(lead)
    except Exception:
        db.rollback()
        raise
    return _lead_data(lead, _history_for_leads(db, [lead.id]).get(lead.id, []))


@router.patch("/leads/{lead_id}/evidence", dependencies=[Depends(manager_required)])
def update_lead_evidence(lead_id: int, payload: EvidenceUpdate, db: Session = Depends(get_db)) -> dict[str, Any]:
    organization_id = _workspace_id(db)
    lead = _lead_or_404(db, organization_id, lead_id)
    evidence = dict(lead.qualification_evidence or {})
    evidence.update(payload.model_dump(exclude_unset=True))
    lead.qualification_evidence = evidence
    try:
        _score_and_record(db, lead, note="Score recalculated after qualification evidence was updated.")
        db.commit()
        db.refresh(lead)
    except Exception:
        db.rollback()
        raise
    return _lead_data(lead, _history_for_leads(db, [lead.id]).get(lead.id, []))


@router.patch("/leads/{lead_id}/score", dependencies=[Depends(manager_required)])
def manually_adjust_lead_score(lead_id: int, payload: ManualScoreUpdate, db: Session = Depends(get_db)) -> dict[str, Any]:
    organization_id = _workspace_id(db)
    lead = _lead_or_404(db, organization_id, lead_id)
    calculated = calculate_qualification(lead, lead.niche)
    previous_score = lead.qualification_score
    stored_score = payload.score * 10
    factors = {
        "actor_name": payload.actor_name,
        "reason": payload.reason,
        "previous_score": previous_score,
        "previous_display_score": _display_score(previous_score),
        "base_score": calculated["score"],
        "base_display_score": _display_score(calculated["score"]),
        "base_factors": calculated["factors"],
        "potential_opportunities": calculated["potential_opportunities"],
        "rules_snapshot": calculated["rules_snapshot"],
    }
    lead.qualification_score = stored_score
    db.add(LeadScore(
        lead_id=lead.id,
        score=stored_score,
        score_type="manual_adjustment",
        factors=factors,
        notes=payload.reason,
    ))
    try:
        db.commit()
        db.refresh(lead)
    except Exception:
        db.rollback()
        raise
    return _lead_data(lead, _history_for_leads(db, [lead.id]).get(lead.id, []))
