"""Workspace-scoped, manually triggered local email validation endpoints."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from configuration_api import _workspace
from access_control import manager_required
from crm_api import _current_user, _visibility_condition
from crm_services import record_email_validation
from database import get_db
from email_validation import validate_business_email
from models import EmailVerification, Lead, LeadContact, User


router = APIRouter(prefix="/api/v1/email-validation", tags=["email validation"])
ValidationFilter = Literal[
    "all", "syntax_valid", "domain_valid", "mx_present", "invalid", "risky", "unknown", "not_checked"
]


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _payload(contact: LeadContact, lead: Lead, verification: EmailVerification | None) -> dict[str, Any]:
    return {
        "lead_contact_id": contact.id,
        "lead_id": lead.id,
        "business_name": lead.business_name,
        "email_address": contact.value,
        "is_public": contact.is_public,
        "status": verification.status if verification else "not_checked",
        "syntax_status": verification.syntax_status if verification else "not_checked",
        "domain_status": verification.domain_status if verification else "not_checked",
        "mx_status": verification.mx_status if verification else "not_checked",
        "risk_status": verification.risk_status if verification else "not_checked",
        "mailbox_status": verification.mailbox_status if verification else "not_checked",
        "dns_records": verification.dns_records if verification else {},
        "result_details": verification.result_details if verification else None,
        "checked_at": _iso(verification.verified_at) if verification else None,
    }


def _filtered(statement, filter_name: ValidationFilter):
    latest = EmailVerification
    if filter_name == "syntax_valid":
        return statement.where(latest.syntax_status == "valid_syntax")
    if filter_name == "domain_valid":
        return statement.where(latest.domain_status == "domain_valid")
    if filter_name == "mx_present":
        return statement.where(latest.mx_status == "mx_present")
    if filter_name == "invalid":
        return statement.where(
            (latest.status == "invalid")
            | (latest.syntax_status == "invalid_syntax")
            | (latest.domain_status == "domain_invalid")
        )
    if filter_name == "risky":
        return statement.where((latest.status == "risky") | (latest.risk_status == "risky"))
    if filter_name == "unknown":
        return statement.where(latest.status == "unknown")
    if filter_name == "not_checked":
        return statement.where(
            (EmailVerification.id.is_(None))
            | (latest.syntax_status == "not_checked")
        )
    return statement


@router.get("/contacts")
def list_email_contacts(
    filter: ValidationFilter = Query(default="all"),
    limit: int = Query(default=500, ge=1, le=500),
    actor: User = Depends(_current_user),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    organization = _workspace(db)
    latest_id = (
        select(func.max(EmailVerification.id))
        .where(EmailVerification.lead_contact_id == LeadContact.id)
        .correlate(LeadContact)
        .scalar_subquery()
    )
    statement = (
        select(LeadContact, Lead, EmailVerification)
        .join(Lead, Lead.id == LeadContact.lead_id)
        .outerjoin(EmailVerification, EmailVerification.id == latest_id)
        .where(
            Lead.organization_id == organization.id,
            LeadContact.contact_type == "email",
            LeadContact.is_public.is_(True),
        )
        .order_by(Lead.business_name, LeadContact.id)
    )
    visibility = _visibility_condition(actor)
    if visibility is not None:
        statement = statement.where(visibility)
    if filter != "all":
        statement = _filtered(statement, filter)
    rows = db.execute(statement.limit(limit)).all()
    return [_payload(contact, lead, verification) for contact, lead, verification in rows]


@router.post("/contacts/{lead_contact_id}/recheck", dependencies=[Depends(manager_required)])
def recheck_email_contact(lead_contact_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    organization = _workspace(db)
    contact = db.scalar(
        select(LeadContact)
        .join(Lead, Lead.id == LeadContact.lead_id)
        .where(
            LeadContact.id == lead_contact_id,
            LeadContact.contact_type == "email",
            LeadContact.is_public.is_(True),
            Lead.organization_id == organization.id,
        )
    )
    if contact is None:
        raise HTTPException(status_code=404, detail="Public email contact was not found in this workspace.")

    checked = validate_business_email(contact.value)
    try:
        verification = record_email_validation(
            db,
            lead_contact_id=contact.id,
            status=checked.status,
            validation_method="local_dns",
            result_details=checked.result_details,
            syntax_status=checked.syntax_status,
            domain_status=checked.domain_status,
            mx_status=checked.mx_status,
            risk_status=checked.risk_status,
            mailbox_status=checked.mailbox_status,
            dns_records=checked.dns_records,
        )
        db.commit()
        db.refresh(verification)
    except Exception:
        db.rollback()
        raise
    return _payload(contact, contact.lead, verification)
