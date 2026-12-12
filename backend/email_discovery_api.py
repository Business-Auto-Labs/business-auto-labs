"""API and persisted job history for public business email discovery."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Callable

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from configuration_api import Schema, Selection, _resolve_selection, _workspace
from access_control import manager_required
from crm_api import _current_user, _visibility_condition
from database import SessionLocal, get_db
from email_discovery import EmailSiteResult, discover_emails_for_website
from models import (
    EmailDiscoveryAttempt,
    EmailDiscoveryJob,
    Lead,
    LeadContact,
    Organization,
    PublicBusinessEmail,
    User,
)


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/email-discovery", tags=["email discovery"])


class EmailDiscoveryRequest(Schema):
    country_id: int = Field(gt=0)
    niche_id: int = Field(gt=0)
    region_id: int | None = Field(default=None, gt=0)
    city_id: int | None = Field(default=None, gt=0)
    max_businesses: int = Field(default=10, ge=1, le=50)
    confirm_compliance: bool = Field()


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _job_payload(job: EmailDiscoveryJob) -> dict[str, Any]:
    return {
        "id": job.id,
        "status": job.status,
        "requested_businesses": job.requested_businesses,
        "businesses_processed": job.businesses_processed,
        "websites_accessed": job.websites_accessed,
        "emails_discovered": job.emails_discovered,
        "businesses_without_email": job.businesses_without_email,
        "failed_website_requests": job.failed_website_requests,
        "cached_lookups": job.cached_lookups,
        "created_at": _iso(job.created_at),
        "started_at": _iso(job.started_at),
        "finished_at": _iso(job.finished_at),
        "error_message": job.error_message,
    }


def _persist_email(db: Session, lead: Lead, item: dict[str, str | None]) -> bool:
    address = (item.get("email") or "").strip()
    normalized = address.casefold()
    if not address or not normalized:
        return False
    existing = db.scalar(select(PublicBusinessEmail).where(
        PublicBusinessEmail.lead_id == lead.id,
        PublicBusinessEmail.normalized_email == normalized,
    ))
    if existing is not None:
        return False

    record = PublicBusinessEmail(
        lead_id=lead.id,
        email_address=address[:320],
        normalized_email=normalized[:320],
        source_url=(item.get("source_url") or lead.website or "")[:2000],
        email_type=(item.get("email_type") or None),
        extraction_method=(item.get("extraction_method") or "requests_beautifulsoup")[:60],
    )
    db.add(record)
    contact = db.scalar(select(LeadContact).where(
        LeadContact.lead_id == lead.id,
        LeadContact.contact_type == "email",
        LeadContact.normalized_value == normalized,
    ))
    if contact is None:
        db.add(LeadContact(
            lead_id=lead.id,
            contact_type="email",
            value=address[:512],
            normalized_value=normalized[:512],
            is_primary=not bool(lead.public_email),
            is_public=True,
        ))
    if not lead.public_email:
        lead.public_email = address[:320]
    db.flush()
    return True


def _run_email_discovery_job(
    job_id: int,
    lead_ids: list[int],
    session_factory: Callable[[], Session] = SessionLocal,
) -> None:
    """Run in FastAPI's background pool; progress is committed after each business."""
    with session_factory() as db:
        job = db.get(EmailDiscoveryJob, job_id)
        if job is None:
            return
        job.status = "running"
        job.started_at = datetime.now(timezone.utc)
        db.commit()
        try:
            for lead_id in lead_ids:
                lead = db.get(Lead, lead_id)
                if lead is None:
                    job.businesses_processed += 1
                    job.failed_website_requests += 1
                    db.commit()
                    continue

                started = datetime.now(timezone.utc)
                try:
                    result: EmailSiteResult = discover_emails_for_website(db, lead.website or "")
                    for item in result.emails:
                        _persist_email(db, lead, item)

                    attempt_status = result.status
                    attempt = EmailDiscoveryAttempt(
                        job_id=job.id,
                        lead_id=lead.id,
                        status=attempt_status,
                        website_url=(lead.website or "")[:2000] or None,
                        pages_checked=result.pages_checked,
                        emails_found=len(result.emails),
                        was_cached=result.was_cached,
                        error_reason=(result.error_reason or "")[:1000] or None,
                        started_at=started,
                        finished_at=datetime.now(timezone.utc),
                    )
                    db.add(attempt)
                    job.businesses_processed += 1
                    job.websites_accessed += int(result.website_accessed)
                    job.emails_discovered += len(result.emails)
                    job.businesses_without_email += int(
                        result.website_accessed and not result.emails
                    )
                    job.failed_website_requests += int(
                        result.status in {"failed", "blocked"} or bool(result.error_reason)
                    )
                    job.cached_lookups += int(result.was_cached)
                    db.commit()
                except Exception as exc:
                    db.rollback()
                    logger.exception("Email discovery failed for lead %s", lead_id)
                    job = db.get(EmailDiscoveryJob, job_id)
                    if job is None:
                        return
                    db.add(EmailDiscoveryAttempt(
                        job_id=job_id,
                        lead_id=lead_id,
                        status="failed",
                        website_url=(lead.website or "")[:2000] or None,
                        pages_checked=0,
                        emails_found=0,
                        was_cached=False,
                        error_reason=f"Unexpected processing error: {type(exc).__name__}."[:1000],
                        started_at=started,
                        finished_at=datetime.now(timezone.utc),
                    ))
                    job.businesses_processed += 1
                    job.failed_website_requests += 1
                    db.commit()

            job = db.get(EmailDiscoveryJob, job_id)
            if job is not None:
                job.status = "completed_with_errors" if job.failed_website_requests else "completed"
                job.finished_at = datetime.now(timezone.utc)
                db.commit()
        except Exception as exc:
            db.rollback()
            logger.exception("Email discovery job %s failed", job_id)
            job = db.get(EmailDiscoveryJob, job_id)
            if job is not None:
                job.status = "failed"
                job.error_message = f"Email discovery job failed: {type(exc).__name__}."[:1000]
                job.finished_at = datetime.now(timezone.utc)
                db.commit()


@router.get("/jobs")
def list_email_discovery_jobs(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    organization = _workspace(db)
    jobs = db.scalars(
        select(EmailDiscoveryJob)
        .where(EmailDiscoveryJob.organization_id == organization.id)
        .order_by(EmailDiscoveryJob.created_at.desc(), EmailDiscoveryJob.id.desc())
        .limit(30)
    ).all()
    return [_job_payload(job) for job in jobs]


@router.post("/jobs", status_code=201, dependencies=[Depends(manager_required)])
def create_email_discovery_job(
    payload: EmailDiscoveryRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if not payload.confirm_compliance:
        raise HTTPException(
            status_code=400,
            detail="Confirm that the lookup complies with each website's terms and applicable law.",
        )
    resolved = _resolve_selection(db, Selection(
        country_id=payload.country_id,
        niche_id=payload.niche_id,
        region_id=payload.region_id,
        city_id=payload.city_id,
        selected_terms=[],
        custom_keyword=None,
    ))
    organization: Organization = _workspace(db)

    active_job = db.scalar(select(EmailDiscoveryJob.id).where(
        EmailDiscoveryJob.organization_id == organization.id,
        EmailDiscoveryJob.status.in_(("queued", "running")),
    ).limit(1))
    if active_job is not None:
        raise HTTPException(status_code=409, detail="An email discovery job is already running for this workspace.")

    statement = select(Lead.id).where(
        Lead.organization_id == organization.id,
        Lead.country_id == resolved["country"].id,
        Lead.niche_id == resolved["niche"].id,
        Lead.website.is_not(None),
        Lead.website != "",
    )
    if resolved["region"] is not None:
        statement = statement.where(Lead.region_id == resolved["region"].id)
    if resolved["city"] is not None:
        statement = statement.where(Lead.city_id == resolved["city"].id)
    lead_ids = list(db.scalars(
        statement.order_by(Lead.discovered_at.desc(), Lead.id.desc()).limit(payload.max_businesses)
    ).all())

    job = EmailDiscoveryJob(
        organization_id=organization.id,
        status="queued" if lead_ids else "completed",
        requested_businesses=len(lead_ids),
        businesses_processed=0,
        websites_accessed=0,
        emails_discovered=0,
        businesses_without_email=0,
        failed_website_requests=0,
        cached_lookups=0,
        request_snapshot={
            "country_id": resolved["country"].id,
            "niche_id": resolved["niche"].id,
            "region_id": resolved["region"].id if resolved["region"] else None,
            "city_id": resolved["city"].id if resolved["city"] else None,
            "lead_ids": lead_ids,
        },
        created_at=datetime.now(timezone.utc),
        finished_at=None if lead_ids else datetime.now(timezone.utc),
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    if lead_ids:
        background_tasks.add_task(_run_email_discovery_job, job.id, lead_ids, SessionLocal)
    return _job_payload(job)


@router.get("/emails")
def list_public_business_emails(
    limit: int = 50,
    actor: User = Depends(_current_user),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    if not 1 <= limit <= 200:
        raise HTTPException(status_code=422, detail="Limit must be between 1 and 200.")
    organization = _workspace(db)
    statement = (
        select(PublicBusinessEmail, Lead.business_name)
        .join(Lead, PublicBusinessEmail.lead_id == Lead.id)
        .where(Lead.organization_id == organization.id)
        .order_by(PublicBusinessEmail.discovered_at.desc(), PublicBusinessEmail.id.desc())
    )
    visibility = _visibility_condition(actor)
    if visibility is not None:
        statement = statement.where(visibility)
    rows = db.execute(statement.limit(limit)).all()
    return [
        {
            "id": record.id,
            "lead_id": record.lead_id,
            "business_name": business_name,
            "email_address": record.email_address,
            "source_url": record.source_url,
            "discovered_at": _iso(record.discovered_at),
            "email_type": record.email_type,
            "extraction_method": record.extraction_method,
        }
        for record, business_name in rows
    ]
