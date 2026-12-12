"""Authenticated sales-workspace APIs for Phase 8."""
from __future__ import annotations

import base64
import csv
import hashlib
import hmac
import io
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import case, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload

from workspace import _workspace
from crm_services import assign_lead, change_lead_status, record_do_not_contact
from database import get_db, utcnow
from models import (
    AuthSession, City, Country, CRMActivity, DataSource, EmailVerification,
    FollowUpReminder, Lead, LeadAssignment, LeadContact, LeadSource,
    Niche, PublicBusinessEmail, Region, TeamMember, User,
)
from settings import settings


router = APIRouter(prefix="/api/v1/crm", tags=["sales CRM"])
COOKIE_NAME = "bal_crm_session"
SESSION_HOURS = 12
PASSWORD_ROUNDS = 600_000
MAX_PAGE_SIZE = 200
MAX_EXPORT_ROWS = 50_000

STATUS_LABELS = {
    "new": "New",
    "discovered": "Discovered",
    "email_found": "Email found",
    "verified": "Verified",
    "contact_attempted": "Contact attempted",
    "interested": "Interested",
    "demo_scheduled": "Demo scheduled",
    "proposal_sent": "Proposal sent",
    "won": "Won",
    "lost": "Lost",
    "do_not_contact": "Do not contact",
}
LEGACY_STATUS_ALIASES = {
    "qualified": "verified",
    "contacted": "contact_attempted",
    "meeting_scheduled": "demo_scheduled",
    "proposal": "proposal_sent",
}
CONTACTED_STATUSES = {
    "contact_attempted", "interested", "demo_scheduled", "proposal_sent", "won", "lost",
}


class Payload(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class LoginPayload(Payload):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=256)


class SetupPayload(LoginPayload):
    display_name: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=12, max_length=256)


class TeamMemberCreate(Payload):
    email: str = Field(min_length=3, max_length=255)
    display_name: str = Field(min_length=2, max_length=120)
    role: Literal["administrator", "manager", "team_member"]
    temporary_password: str = Field(min_length=12, max_length=256)


class TeamMemberUpdate(Payload):
    role: Literal["administrator", "manager", "team_member"]
    is_active: bool


class StatusUpdate(Payload):
    status: str = Field(min_length=2, max_length=40)
    note: str | None = Field(default=None, max_length=1000)


class BulkStatusUpdate(StatusUpdate):
    lead_ids: list[int] = Field(min_length=1, max_length=200)

    @field_validator("lead_ids")
    @classmethod
    def ids_must_be_unique(cls, value: list[int]) -> list[int]:
        if any(item <= 0 for item in value) or len(set(value)) != len(value):
            raise ValueError("Select distinct, positive lead IDs.")
        return value


class NoteCreate(Payload):
    note: str = Field(min_length=1, max_length=5000)


class AssignmentUpdate(Payload):
    user_id: int = Field(gt=0)
    team_id: int | None = Field(default=None, gt=0)


class ReminderCreate(Payload):
    due_at: datetime
    notes: str | None = Field(default=None, max_length=1000)
    user_id: int | None = Field(default=None, gt=0)

    @field_validator("due_at")
    @classmethod
    def due_at_must_have_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("Follow-up time must include a timezone.")
        return value.astimezone(timezone.utc)


class LeadFilterOptions(BaseModel):
    q: str | None = None
    country_id: int | None = None
    region_id: int | None = None
    city_id: int | None = None
    niche_id: int | None = None
    score_min: int | None = None
    score_max: int | None = None
    email_status: str | None = None
    contact_filter: Literal["all", "any", "phone", "email", "email_only", "both", "none"] | None = None
    status: str | None = None
    source_id: int | None = None
    contactable_only: bool = False
    phone_required: bool = False


def _email_normalized(value: str) -> str:
    return value.strip().casefold()


def _password_hash(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PASSWORD_ROUNDS)
    salt_text = base64.urlsafe_b64encode(salt).decode("ascii")
    digest_text = base64.urlsafe_b64encode(digest).decode("ascii")
    return "pbkdf2_sha256$" + str(PASSWORD_ROUNDS) + "$" + salt_text + "$" + digest_text


def _verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, rounds_raw, salt_raw, digest_raw = encoded.split("$", 3)
        rounds = int(rounds_raw)
        if scheme != "pbkdf2_sha256" or not 100_000 <= rounds <= 1_000_000:
            return False
        salt = base64.urlsafe_b64decode(salt_raw.encode("ascii"))
        expected = base64.urlsafe_b64decode(digest_raw.encode("ascii"))
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, rounds)
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def _role(user: User) -> str:
    raw = (user.role or "").strip().casefold()
    if raw in {"owner", "admin", "administrator"}:
        return "administrator"
    if raw == "manager":
        return "manager"
    if raw in {"sales_rep", "team_member", "member"}:
        return "team_member"
    raise HTTPException(status_code=403, detail="This account does not have a supported CRM role.")


def _user_payload(user: User) -> dict[str, Any]:
    return {
        "id": user.id,
        "display_name": user.display_name or user.email,
        "email": user.email,
        "role": _role(user),
        "is_active": user.is_active,
    }


def _verify_origin(request: Request) -> None:
    if request.headers.get("origin") not in settings.frontend_origins:
        raise HTTPException(status_code=403, detail="This CRM action must come from the configured local frontend.")


def _session_user(request: Request, db: Session) -> User | None:
    token = request.cookies.get(COOKIE_NAME)
    if not token or len(token) > 256:
        return None
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    stored = db.get(AuthSession, token_hash)
    now = utcnow()
    if stored is None or stored.revoked_at is not None or stored.expires_at <= now:
        return None
    user = db.get(User, stored.user_id)
    if user is None or not user.is_active or user.organization_id is None:
        return None
    return user


def _current_user(request: Request, db: Session = Depends(get_db)) -> User:
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        _verify_origin(request)
    user = _session_user(request, db)
    if user is None:
        raise HTTPException(status_code=401, detail="Sign in to use the sales workspace.")
    organization = _workspace(db)
    if user.organization_id != organization.id:
        raise HTTPException(status_code=403, detail="This account is outside the current CRM workspace.")
    _role(user)
    return user


def _create_session(db: Session, user: User, response: Response, *, secure: bool) -> None:
    token = secrets.token_urlsafe(32)
    db.add(AuthSession(
        token_hash=hashlib.sha256(token.encode("utf-8")).hexdigest(),
        user_id=user.id,
        expires_at=utcnow() + timedelta(hours=SESSION_HOURS),
    ))
    db.commit()
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=SESSION_HOURS * 3600,
        httponly=True,
        secure=secure or settings.secure_session_cookie,
        samesite="strict",
        path="/",
    )


def _commit(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(status_code=409, detail="That change conflicts with existing CRM data.") from error
    except Exception:
        db.rollback()
        raise


def _workspace_id(db: Session) -> int:
    return _workspace(db).id


def _actor_role(user: User) -> str:
    return _role(user)


def _require_manager(user: User) -> None:
    if _actor_role(user) not in {"administrator", "manager"}:
        raise HTTPException(status_code=403, detail="Only administrators and managers can manage assignments or the team.")


def _canonical_status(raw: str) -> str:
    value = raw.strip().casefold().replace("-", "_").replace(" ", "_")
    value = LEGACY_STATUS_ALIASES.get(value, value)
    if value not in STATUS_LABELS:
        raise HTTPException(status_code=422, detail="Choose a supported lead status.")
    return value


def _status_db_values(status: str) -> list[str]:
    aliases = {
        "verified": ["verified", "qualified"],
        "contact_attempted": ["contact_attempted", "contacted"],
        "demo_scheduled": ["demo_scheduled", "meeting_scheduled"],
        "proposal_sent": ["proposal_sent", "proposal"],
    }
    return aliases.get(status, [status])


def _email_exists():
    return or_(
        (Lead.public_email.is_not(None) & (func.trim(Lead.public_email) != "")),
        select(PublicBusinessEmail.id).where(
            PublicBusinessEmail.lead_id == Lead.id,
            func.trim(PublicBusinessEmail.email_address) != "",
        ).exists(),
        select(LeadContact.id).where(
            LeadContact.lead_id == Lead.id,
            func.lower(LeadContact.contact_type) == "email",
            LeadContact.is_public.is_(True),
            func.trim(LeadContact.value) != "",
        ).exists(),
    )


def _phone_exists():
    return or_(
        (Lead.public_phone.is_not(None) & (func.trim(Lead.public_phone) != "")),
        select(LeadContact.id).where(
            LeadContact.lead_id == Lead.id,
            func.lower(LeadContact.contact_type).in_(["phone", "telephone", "mobile", "business_phone"]),
            LeadContact.is_public.is_(True),
            func.trim(LeadContact.value) != "",
        ).exists(),
    )


def _contactable_exists():
    return or_(_phone_exists(), _email_exists())


def _latest_email_validation_exists(*conditions):
    latest_id = (
        select(EmailVerification.id)
        .where(EmailVerification.lead_contact_id == LeadContact.id)
        .order_by(EmailVerification.verified_at.desc(), EmailVerification.id.desc())
        .limit(1)
        .correlate(LeadContact)
        .scalar_subquery()
    )
    return (
        select(LeadContact.id)
        .select_from(LeadContact)
        .join(EmailVerification, EmailVerification.id == latest_id)
        .where(
            LeadContact.lead_id == Lead.id,
            LeadContact.contact_type == "email",
            LeadContact.is_public.is_(True),
            *conditions,
        )
        .exists()
    )


def _latest_verification_field(column: str):
    return (
        select(getattr(EmailVerification, column))
        .join(LeadContact, LeadContact.id == EmailVerification.lead_contact_id)
        .where(
            LeadContact.lead_id == Lead.id,
            LeadContact.contact_type == "email",
            LeadContact.is_public.is_(True),
        )
        .order_by(EmailVerification.verified_at.desc(), EmailVerification.id.desc())
        .limit(1)
        .correlate(Lead)
        .scalar_subquery()
    )


def _email_status_filter(name: str):
    if name == "all":
        return None
    if name == "email_found":
        return _email_exists()
    if name == "valid_syntax_domain":
        return _latest_email_validation_exists(
            EmailVerification.syntax_status == "valid_syntax",
            EmailVerification.domain_status == "domain_valid",
        )
    if name == "invalid":
        return _latest_email_validation_exists(or_(
            EmailVerification.status == "invalid",
            EmailVerification.syntax_status == "invalid_syntax",
            EmailVerification.domain_status == "domain_invalid",
            EmailVerification.mx_status == "mx_missing",
        ))
    if name == "risky":
        return _latest_email_validation_exists(or_(
            EmailVerification.status == "risky",
            EmailVerification.risk_status == "risky",
        ))
    if name == "unknown":
        return _latest_email_validation_exists(or_(
            EmailVerification.status == "unknown",
            EmailVerification.domain_status == "unknown",
            EmailVerification.mx_status == "unknown",
        ))
    if name == "not_checked":
        return _email_exists() & ~_latest_email_validation_exists()
    raise HTTPException(status_code=422, detail="Choose a supported email-status filter.")


def _visibility_condition(actor: User):
    if _role(actor) != "team_member":
        return None
    return or_(
        Lead.assigned_to_user_id == actor.id,
        select(LeadAssignment.id).where(
            LeadAssignment.lead_id == Lead.id,
            LeadAssignment.user_id == actor.id,
            LeadAssignment.is_current.is_(True),
        ).exists(),
    )


def _filtered_statement(organization_id: int, filters: LeadFilterOptions, actor: User | None = None):
    conditions = [Lead.organization_id == organization_id]
    visibility = _visibility_condition(actor) if actor is not None else None
    if visibility is not None:
        conditions.append(visibility)
    if filters.q:
        term = f"%{filters.q.strip()}%"
        conditions.append(or_(
            Lead.business_name.ilike(term),
            Lead.business_category.ilike(term),
            Lead.public_email.ilike(term),
            Lead.public_phone.ilike(term),
            Lead.address.ilike(term),
            Lead.original_source.ilike(term),
            select(PublicBusinessEmail.id).where(
                PublicBusinessEmail.lead_id == Lead.id,
                PublicBusinessEmail.email_address.ilike(term),
            ).exists(),
        ))
    for field, column in (
        ("country_id", Lead.country_id),
        ("region_id", Lead.region_id),
        ("city_id", Lead.city_id),
        ("niche_id", Lead.niche_id),
    ):
        value = getattr(filters, field)
        if value is not None:
            if value <= 0:
                raise HTTPException(status_code=422, detail=f"{field.replace('_', ' ')} must be positive.")
            conditions.append(column == value)
    if filters.score_min is not None:
        if not 1 <= filters.score_min <= 10:
            raise HTTPException(status_code=422, detail="Minimum score must be from 1 to 10.")
        conditions.append(Lead.qualification_score >= filters.score_min * 10)
    if filters.score_max is not None:
        if not 1 <= filters.score_max <= 10:
            raise HTTPException(status_code=422, detail="Maximum score must be from 1 to 10.")
        conditions.append(Lead.qualification_score <= filters.score_max * 10)
    if filters.score_min is not None and filters.score_max is not None and filters.score_min > filters.score_max:
        raise HTTPException(status_code=422, detail="Minimum score cannot exceed maximum score.")
    if filters.status:
        conditions.append(Lead.crm_status.in_(_status_db_values(_canonical_status(filters.status))))
    if filters.source_id is not None:
        if filters.source_id <= 0:
            raise HTTPException(status_code=422, detail="Discovery source must be positive.")
        conditions.append(or_(
            Lead.data_source_id == filters.source_id,
            select(LeadSource.id).where(
                LeadSource.lead_id == Lead.id,
                LeadSource.data_source_id == filters.source_id,
            ).exists(),
        ))
    if filters.contact_filter is not None:
        if filters.contact_filter == "any":
            conditions.append(_contactable_exists())
        elif filters.contact_filter == "phone":
            conditions.append(_phone_exists())
        elif filters.contact_filter == "email":
            conditions.append(_email_exists())
        elif filters.contact_filter == "email_only":
            conditions.append(_email_exists() & ~_phone_exists())
        elif filters.contact_filter == "both":
            conditions.append(_email_exists() & _phone_exists())
        elif filters.contact_filter == "none":
            conditions.append(~_contactable_exists())
    elif filters.phone_required:
        conditions.append(_phone_exists())
    elif filters.contactable_only:
        conditions.append(_contactable_exists())
    if filters.email_status:
        email_condition = _email_status_filter(filters.email_status)
        if email_condition is not None:
            conditions.append(email_condition)
    return conditions


def _sort_expression(sort: str):
    choices = {
        "business_name": Lead.business_name,
        "score": Lead.qualification_score,
        "status": Lead.crm_status,
        "created_at": Lead.created_at,
        "discovered_at": Lead.discovered_at,
    }
    return choices[sort]


def _latest_email_value():
    return (
        select(LeadContact.value)
        .where(
            LeadContact.lead_id == Lead.id,
            LeadContact.contact_type == "email",
            LeadContact.is_public.is_(True),
        )
        .order_by(LeadContact.is_primary.desc(), LeadContact.id)
        .limit(1)
        .correlate(Lead)
        .scalar_subquery()
    )


def _latest_public_business_email_value():
    return (
        select(PublicBusinessEmail.email_address)
        .where(PublicBusinessEmail.lead_id == Lead.id)
        .order_by(PublicBusinessEmail.discovered_at.desc(), PublicBusinessEmail.id.desc())
        .limit(1)
        .correlate(Lead)
        .scalar_subquery()
    )


def _lead_select(organization_id: int, filters: LeadFilterOptions, sort: str, direction: str, actor: User):
    email_value = func.coalesce(Lead.public_email, _latest_public_business_email_value(), _latest_email_value()).label("public_email")
    validation = _latest_verification_field("status").label("validation_status")
    syntax = _latest_verification_field("syntax_status").label("syntax_status")
    domain = _latest_verification_field("domain_status").label("domain_status")
    mx = _latest_verification_field("mx_status").label("mx_status")
    order = _sort_expression(sort)
    order_by = order.asc() if direction == "asc" else order.desc()
    phone_order = case((_phone_exists(), 1), else_=0).desc()
    return (
        select(Lead, email_value, validation, syntax, domain, mx)
        .where(*_filtered_statement(organization_id, filters, actor))
        .options(
            joinedload(Lead.niche),
            joinedload(Lead.country),
            joinedload(Lead.region),
            joinedload(Lead.city),
            joinedload(Lead.data_source),
            joinedload(Lead.assigned_to),
            selectinload(Lead.contacts),
            selectinload(Lead.public_emails),
        )
        .order_by(phone_order, order_by, Lead.id.desc())
    )


def _display_score(score: float | None) -> int:
    return max(1, min(10, int(float(score or 0) / 10 + 0.5)))


def _lead_payload(
    lead: Lead,
    public_email: str | None,
    validation_status: str | None,
    syntax_status: str | None,
    domain_status: str | None,
    mx_status: str | None,
) -> dict[str, Any]:
    status = LEGACY_STATUS_ALIASES.get(lead.crm_status.casefold(), lead.crm_status.casefold())
    return {
        "id": lead.id,
        "business_name": lead.business_name,
        "business_category": lead.business_category,
        "niche_id": lead.niche_id,
        "niche": lead.niche.name if lead.niche else None,
        "country_id": lead.country_id,
        "country": lead.country.name if lead.country else None,
        "region_id": lead.region_id,
        "region": lead.region.name if lead.region else None,
        "city_id": lead.city_id,
        "city": lead.city.name if lead.city else None,
        "address": lead.address,
        "website": lead.website,
        "public_phone": lead.public_phone or next((contact.value for contact in lead.contacts if contact.is_public and contact.contact_type.casefold() in {"phone", "telephone", "mobile", "business_phone"} and contact.value.strip()), None),
        "public_email": public_email or lead.public_email or (lead.public_emails[0].email_address if lead.public_emails else None) or next((contact.value for contact in lead.contacts if contact.is_public and contact.contact_type.casefold() == "email" and contact.value.strip()), None),
        "email_validation_status": validation_status or lead.email_validation_status or "not_checked",
        "syntax_status": syntax_status or "not_checked",
        "domain_status": domain_status or "not_checked",
        "mx_status": mx_status or "not_checked",
        "source": lead.data_source.name if lead.data_source else lead.original_source,
        "source_id": lead.data_source_id,
        "source_url": lead.original_source_url,
        "discovered_at": lead.discovered_at.isoformat() if lead.discovered_at else None,
        "created_at": lead.created_at.isoformat() if lead.created_at else None,
        "updated_at": lead.updated_at.isoformat() if lead.updated_at else None,
        "score": _display_score(lead.qualification_score),
        "status": status,
        "status_label": STATUS_LABELS.get(status, status.replace("_", " ").title()),
        "assigned_user_id": lead.assigned_to_user_id,
        "assigned_user": (
            lead.assigned_to.display_name or lead.assigned_to.email if lead.assigned_to else None
        ),
    }


def _row_payload(row) -> dict[str, Any]:
    lead, public_email, validation_status, syntax_status, domain_status, mx_status = row
    payload = _lead_payload(lead, public_email, validation_status, syntax_status, domain_status, mx_status)
    if not payload["public_phone"]:
        payload["public_phone"] = next((
            contact.value for contact in lead.contacts
            if contact.is_public and contact.contact_type.casefold() in {"phone", "telephone", "mobile", "business_phone"} and contact.value.strip()
        ), None)
    return payload


def _query_rows(
    db: Session,
    organization_id: int,
    filters: LeadFilterOptions,
    *,
    sort: str,
    direction: str,
    actor: User,
    offset: int = 0,
    limit: int = MAX_PAGE_SIZE,
):
    return db.execute(
        _lead_select(organization_id, filters, sort, direction, actor).offset(offset).limit(limit)
    ).unique().all()


def _count(db: Session, organization_id: int, *conditions) -> int:
    return int(db.scalar(
        select(func.count(Lead.id)).where(Lead.organization_id == organization_id, *conditions)
    ) or 0)


def _activity(db: Session, *, lead_id: int, actor: User, activity_type: str, details: str) -> None:
    db.add(CRMActivity(
        lead_id=lead_id,
        user_id=actor.id,
        activity_type=activity_type,
        details=details,
        timestamp=utcnow(),
    ))


def _lead_in_workspace(db: Session, organization_id: int, lead_id: int, actor: User) -> Lead:
    conditions = [Lead.id == lead_id, Lead.organization_id == organization_id]
    visibility = _visibility_condition(actor)
    if visibility is not None:
        conditions.append(visibility)
    lead = db.scalar(
        select(Lead)
        .where(*conditions)
        .options(
            joinedload(Lead.niche),
            joinedload(Lead.country),
            joinedload(Lead.region),
            joinedload(Lead.city),
            joinedload(Lead.data_source),
            joinedload(Lead.assigned_to),
            selectinload(Lead.contacts),
            selectinload(Lead.public_emails),
            selectinload(Lead.sources).joinedload(LeadSource.data_source),
        )
    )
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead was not found in this workspace.")
    return lead


def _record_do_not_contact(db: Session, lead: Lead, actor: User, reason: str) -> None:
    organization_id = lead.organization_id or actor.organization_id
    if organization_id is None:
        return
    values: set[tuple[str, str]] = set()
    if lead.public_email:
        values.add(("email", lead.public_email))
    if lead.public_phone:
        values.add(("phone", lead.public_phone))
    for contact in lead.contacts:
        if contact.is_public and contact.contact_type.casefold() in {"email", "phone"}:
            values.add((contact.contact_type.casefold(), contact.value))
    for contact_type, value in values:
        record_do_not_contact(
            db,
            organization_id=organization_id,
            value=value,
            reason=reason,
            contact_type=contact_type,
            lead_id=lead.id,
            created_by_user_id=actor.id,
        )


@router.get("/session")
def get_session(request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    organization = _workspace(db)
    user_count = db.scalar(select(func.count(User.id)).where(User.organization_id == organization.id)) or 0
    user = _session_user(request, db)
    if user is not None and user.organization_id != organization.id:
        user = None
    return {"setup_required": user_count == 0, "user": _user_payload(user) if user else None}


@router.post("/setup", status_code=201)
def setup_first_administrator(
    payload: SetupPayload,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _verify_origin(request)
    organization = _workspace(db)
    if db.scalar(select(User.id).where(User.organization_id == organization.id).limit(1)) is not None:
        raise HTTPException(status_code=409, detail="The first administrator has already been created. Sign in instead.")
    email = _email_normalized(payload.email)
    if "@" not in email or email.startswith("@") or email.endswith("@"):
        raise HTTPException(status_code=422, detail="Enter a valid email address.")
    user = User(
        organization_id=organization.id,
        email=email,
        hashed_password=_password_hash(payload.password),
        role="admin",
        display_name=payload.display_name.strip(),
        is_active=True,
    )
    db.add(user)
    try:
        db.flush()
        _create_session(db, user, response, secure=request.url.scheme == "https")
    except Exception as error:
        db.rollback()
        raise HTTPException(status_code=409, detail="The administrator account could not be created.") from error
    return {"user": _user_payload(user)}


@router.post("/login")
def login(
    payload: LoginPayload,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _verify_origin(request)
    user = db.scalar(select(User).where(User.email == _email_normalized(payload.email)))
    organization = _workspace(db)
    if (
        user is None
        or not user.is_active
        or user.organization_id != organization.id
        or not _verify_password(payload.password, user.hashed_password)
    ):
        raise HTTPException(status_code=401, detail="Email or password is incorrect.")
    _create_session(db, user, response, secure=request.url.scheme == "https")
    return {"user": _user_payload(user)}


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)) -> dict[str, bool]:
    _verify_origin(request)
    token = request.cookies.get(COOKIE_NAME)
    if token:
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        stored = db.get(AuthSession, token_hash)
        if stored and stored.revoked_at is None:
            stored.revoked_at = utcnow()
            db.commit()
    response.delete_cookie(COOKIE_NAME, path="/", httponly=True, samesite="strict")
    return {"logged_out": True}


@router.get("/team")
def list_team_members(
    actor: User = Depends(_current_user),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    if _role(actor) == "team_member":
        return [_user_payload(actor)]
    organization_id = _workspace_id(db)
    rows = db.scalars(
        select(User)
        .where(User.organization_id == organization_id)
        .order_by(User.is_active.desc(), func.lower(User.display_name), func.lower(User.email))
    ).all()
    return [_user_payload(item) for item in rows]


@router.post("/team", status_code=201)
def create_team_member(
    payload: TeamMemberCreate,
    actor: User = Depends(_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _require_manager(actor)
    organization_id = _workspace_id(db)
    if _actor_role(actor) == "manager" and payload.role != "team_member":
        raise HTTPException(status_code=403, detail="Managers can add team members, but only administrators can add managers or administrators.")
    email = _email_normalized(payload.email)
    if "@" not in email or email.startswith("@") or email.endswith("@"):
        raise HTTPException(status_code=422, detail="Enter a valid email address.")
    if db.scalar(select(User.id).where(User.email == email)) is not None:
        raise HTTPException(status_code=409, detail="An account already uses that email address.")
    role = {"administrator": "admin", "manager": "manager", "team_member": "sales_rep"}[payload.role]
    user = User(
        organization_id=organization_id,
        email=email,
        hashed_password=_password_hash(payload.temporary_password),
        role=role,
        display_name=payload.display_name.strip(),
        is_active=True,
    )
    db.add(user)
    _commit(db)
    return _user_payload(user)


@router.patch("/team/{user_id}")
def update_team_member(
    user_id: int,
    payload: TeamMemberUpdate,
    actor: User = Depends(_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if _actor_role(actor) != "administrator":
        raise HTTPException(status_code=403, detail="Only administrators can change team roles.")
    organization_id = _workspace_id(db)
    user = db.scalar(select(User).where(User.id == user_id, User.organization_id == organization_id))
    if user is None:
        raise HTTPException(status_code=404, detail="Team member was not found.")
    new_role = {"administrator": "admin", "manager": "manager", "team_member": "sales_rep"}[payload.role]
    if user.id == actor.id and (not payload.is_active or new_role != "admin"):
        raise HTTPException(status_code=409, detail="You cannot deactivate or demote your own administrator account.")
    active_admins = int(db.scalar(select(func.count(User.id)).where(
        User.organization_id == organization_id,
        User.is_active.is_(True),
        User.role.in_({"admin", "owner", "administrator"}),
    )) or 0)
    if user.is_active and user.role in {"admin", "owner", "administrator"}:
        if not payload.is_active or new_role != "admin":
            if active_admins <= 1:
                raise HTTPException(status_code=409, detail="The workspace must keep at least one active administrator.")
    user.role = new_role
    user.is_active = payload.is_active
    _commit(db)
    return _user_payload(user)


@router.get("/filters")
def get_filter_options(
    actor: User = Depends(_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return {
        "countries": [
            {"id": row.id, "name": row.name}
            for row in db.scalars(select(Country).where(Country.is_active.is_(True)).order_by(func.lower(Country.name))).all()
        ],
        "regions": [
            {"id": row.id, "country_id": row.country_id, "name": row.name}
            for row in db.scalars(select(Region).where(Region.is_active.is_(True)).order_by(func.lower(Region.name))).all()
        ],
        "cities": [
            {"id": row.id, "region_id": row.region_id, "name": row.name}
            for row in db.scalars(select(City).where(City.is_active.is_(True)).order_by(func.lower(City.name))).all()
        ],
        "niches": [
            {"id": row.id, "name": row.name}
            for row in db.scalars(select(Niche).where(Niche.is_active.is_(True)).order_by(func.lower(Niche.name))).all()
        ],
        "sources": [
            {"id": row.id, "name": row.name}
            for row in db.scalars(select(DataSource).order_by(func.lower(DataSource.name))).all()
        ],
    }


@router.get("/dashboard")
def get_dashboard(
    actor: User = Depends(_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    organization_id = _workspace_id(db)
    visibility = _visibility_condition(actor)
    lead_scope = [Lead.organization_id == organization_id]
    if visibility is not None:
        lead_scope.append(visibility)
    status_rows = db.execute(
        select(Lead.crm_status, func.count(Lead.id))
        .where(*lead_scope)
        .group_by(Lead.crm_status)
    ).all()
    counts = {str(status).casefold(): int(value) for status, value in status_rows}
    canonical_counts = {status: 0 for status in STATUS_LABELS}
    for raw_status, value in counts.items():
        status = LEGACY_STATUS_ALIASES.get(raw_status, raw_status)
        if status in canonical_counts:
            canonical_counts[status] += value
    total = sum(counts.values())
    valid_email = _latest_email_validation_exists(
        EmailVerification.syntax_status == "valid_syntax",
        EmailVerification.domain_status == "domain_valid",
    )
    return {
        "total_leads": total,
        "new_leads": canonical_counts["new"],
        "leads_with_public_emails": _count(db, organization_id, *([visibility] if visibility is not None else []), _email_exists()),
        "leads_with_valid_syntax_and_domain": _count(db, organization_id, *([visibility] if visibility is not None else []), valid_email),
        "contacted_leads": sum(canonical_counts[item] for item in CONTACTED_STATUSES),
        "interested_leads": canonical_counts["interested"],
        "meetings_scheduled": canonical_counts["demo_scheduled"],
        "proposals_sent": canonical_counts["proposal_sent"],
        "won_clients": canonical_counts["won"],
        "lost_leads": canonical_counts["lost"],
        "status_counts": canonical_counts,
    }


@router.get("/leads")
def list_leads(
    q: str | None = Query(default=None, max_length=180),
    country_id: int | None = Query(default=None, gt=0),
    region_id: int | None = Query(default=None, gt=0),
    city_id: int | None = Query(default=None, gt=0),
    niche_id: int | None = Query(default=None, gt=0),
    score_min: int | None = Query(default=None, ge=1, le=10),
    score_max: int | None = Query(default=None, ge=1, le=10),
    email_status: str | None = Query(default=None, max_length=32),
    contact_filter: Literal["all", "any", "phone", "email", "email_only", "both", "none"] | None = Query(default=None),
    status: str | None = Query(default=None, max_length=40),
    source_id: int | None = Query(default=None, gt=0),
    contactable_only: bool = Query(default=False),
    phone_required: bool | None = Query(default=None),
    sort: Literal["business_name", "score", "status", "created_at", "discovered_at"] = "score",
    direction: Literal["asc", "desc"] = "desc",
    limit: int = Query(default=50, ge=1, le=MAX_PAGE_SIZE),
    offset: int = Query(default=0, ge=0),
    actor: User = Depends(_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    organization_id = _workspace_id(db)
    filters = LeadFilterOptions(
        q=q, country_id=country_id, region_id=region_id, city_id=city_id, niche_id=niche_id,
        score_min=score_min, score_max=score_max, email_status=email_status, contact_filter=contact_filter,
        status=status, source_id=source_id,
        contactable_only=contactable_only,
        phone_required=phone_required if phone_required is not None else not contactable_only,
    )
    conditions = _filtered_statement(organization_id, filters, actor)
    total = int(db.scalar(select(func.count(Lead.id)).where(*conditions)) or 0)
    rows = _query_rows(db, organization_id, filters, sort=sort, direction=direction, actor=actor, offset=offset, limit=limit)
    return {"items": [_row_payload(row) for row in rows], "total": total, "limit": limit, "offset": offset}


def _csv_safe(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    if value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


@router.get("/leads/export")
def export_leads_csv(
    q: str | None = Query(default=None, max_length=180),
    country_id: int | None = Query(default=None, gt=0),
    region_id: int | None = Query(default=None, gt=0),
    city_id: int | None = Query(default=None, gt=0),
    niche_id: int | None = Query(default=None, gt=0),
    score_min: int | None = Query(default=None, ge=1, le=10),
    score_max: int | None = Query(default=None, ge=1, le=10),
    email_status: str | None = Query(default=None, max_length=32),
    contact_filter: Literal["all", "any", "phone", "email", "email_only", "both", "none"] | None = Query(default=None),
    status: str | None = Query(default=None, max_length=40),
    source_id: int | None = Query(default=None, gt=0),
    contactable_only: bool = Query(default=True),
    phone_required: bool = Query(default=True),
    sort: Literal["business_name", "score", "status", "created_at", "discovered_at"] = "score",
    direction: Literal["asc", "desc"] = "desc",
    actor: User = Depends(_current_user),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    organization_id = _workspace_id(db)
    filters = LeadFilterOptions(
        q=q, country_id=country_id, region_id=region_id, city_id=city_id, niche_id=niche_id,
        score_min=score_min, score_max=score_max, email_status=email_status, contact_filter=contact_filter,
        status=status, source_id=source_id,
        contactable_only=contactable_only,
        phone_required=phone_required if contact_filter is None else False,
    )
    rows = _query_rows(db, organization_id, filters, sort=sort, direction=direction, actor=actor, limit=MAX_EXPORT_ROWS + 1)
    if len(rows) > MAX_EXPORT_ROWS:
        raise HTTPException(status_code=413, detail=f"Export is limited to {MAX_EXPORT_ROWS:,} rows. Add a filter and try again.")
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([
        "Business name", "Category", "Niche", "Country", "State or region", "City", "Address",
        "Website", "Public phone", "Public business email", "Email status", "Syntax status",
        "Domain status", "MX status", "Lead score (1-10)", "Lead status", "Assigned to",
        "Discovery source", "Source URL", "Discovered at",
    ])
    for row in rows:
        item = _row_payload(row)
        lead = row[0]
        values = [
            item["business_name"], item["business_category"], item["niche"], item["country"], item["region"],
            item["city"], lead.address, lead.website, item["public_phone"], item["public_email"],
            item["email_validation_status"], item["syntax_status"], item["domain_status"], item["mx_status"],
            item["score"], item["status_label"], item["assigned_user"], item["source"], item["source_url"],
            item["discovered_at"],
        ]
        writer.writerow([_csv_safe(value) for value in values])
    content = "\ufeff" + output.getvalue()
    return StreamingResponse(
        iter([content]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="business-automation-labs-leads.csv"'},
    )


@router.get("/leads/{lead_id}")
def get_lead_detail(
    lead_id: int,
    actor: User = Depends(_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    lead = _lead_in_workspace(db, _workspace_id(db), lead_id, actor)
    primary_email = db.scalar(select(LeadContact).where(
        LeadContact.lead_id == lead.id,
        LeadContact.contact_type == "email",
        LeadContact.is_public.is_(True),
    ).order_by(LeadContact.is_primary.desc(), LeadContact.id).limit(1))
    validation = None
    if primary_email is not None:
        validation = db.scalar(select(EmailVerification).where(
            EmailVerification.lead_contact_id == primary_email.id,
        ).order_by(EmailVerification.verified_at.desc(), EmailVerification.id.desc()).limit(1))
    activity_rows = db.execute(
        select(CRMActivity, User)
        .outerjoin(User, User.id == CRMActivity.user_id)
        .where(CRMActivity.lead_id == lead.id)
        .order_by(CRMActivity.timestamp.desc(), CRMActivity.id.desc())
        .limit(100)
    ).all()
    reminder_rows = db.execute(
        select(FollowUpReminder, User)
        .join(User, User.id == FollowUpReminder.user_id)
        .where(FollowUpReminder.lead_id == lead.id)
        .order_by(FollowUpReminder.is_completed.asc(), FollowUpReminder.due_date.asc(), FollowUpReminder.id.desc())
        .limit(50)
    ).all()
    assignment = db.scalar(select(LeadAssignment).where(
        LeadAssignment.lead_id == lead.id, LeadAssignment.is_current.is_(True)
    ).options(joinedload(LeadAssignment.user)))
    email_status = validation.status if validation else lead.email_validation_status or "not_checked"
    syntax_status = validation.syntax_status if validation else "not_checked"
    domain_status = validation.domain_status if validation else "not_checked"
    mx_status = validation.mx_status if validation else "not_checked"
    return {
        **_lead_payload(lead, primary_email.value if primary_email else lead.public_email, email_status, syntax_status, domain_status, mx_status),
        "notes": lead.notes,
        "latitude": lead.latitude,
        "longitude": lead.longitude,
        "email": {
            "email_address": primary_email.value if primary_email else lead.public_email,
            "status": email_status,
            "syntax_status": syntax_status,
            "domain_status": domain_status,
            "mx_status": mx_status,
            "mailbox_status": validation.mailbox_status if validation else "not_checked",
            "checked_at": validation.verified_at.isoformat() if validation else None,
        },
        "contacts": [
            {"id": item.id, "type": item.contact_type, "value": item.value, "is_primary": item.is_primary}
            for item in lead.contacts if item.is_public
        ],
        "sources": [
            {
                "source": item.data_source.name if item.data_source else None,
                "url": item.source_url,
                "is_original": item.is_original,
                "discovered_at": item.discovered_at.isoformat() if item.discovered_at else None,
            }
            for item in lead.sources
        ],
        "assignment": (
            {"user_id": assignment.user_id, "user": assignment.user.display_name or assignment.user.email, "team_id": assignment.team_id}
            if assignment and assignment.user else None
        ),
        "activity_history": [
            {
                "id": activity.id,
                "type": activity.activity_type,
                "details": activity.details,
                "at": activity.timestamp.isoformat(),
                "actor": (user.display_name or user.email) if user else "Former team member",
            }
            for activity, user in activity_rows
        ],
        "reminders": [
            {
                "id": reminder.id,
                "due_at": reminder.due_date.isoformat(),
                "notes": reminder.notes,
                "is_completed": reminder.is_completed,
                "user_id": reminder.user_id,
                "user": user.display_name or user.email,
            }
            for reminder, user in reminder_rows
        ],
    }


@router.post("/leads/{lead_id}/status")
def update_lead_status(
    lead_id: int,
    payload: StatusUpdate,
    actor: User = Depends(_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    organization_id = _workspace_id(db)
    lead = _lead_in_workspace(db, organization_id, lead_id, actor)
    status = _canonical_status(payload.status)
    try:
        change_lead_status(
            db,
            organization_id=organization_id,
            lead_id=lead.id,
            to_status=status,
            actor_user_id=actor.id,
            note=payload.note,
        )
        if status == "do_not_contact":
            _record_do_not_contact(db, lead, actor, payload.note or "Lead marked Do not contact in the CRM.")
        _commit(db)
    except ValueError as error:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"id": lead.id, "status": status, "status_label": STATUS_LABELS[status]}


@router.post("/leads/bulk-status")
def bulk_update_status(
    payload: BulkStatusUpdate,
    actor: User = Depends(_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    organization_id = _workspace_id(db)
    status = _canonical_status(payload.status)
    visibility = _visibility_condition(actor)
    lead_conditions = [Lead.organization_id == organization_id, Lead.id.in_(payload.lead_ids)]
    if visibility is not None:
        lead_conditions.append(visibility)
    leads = db.scalars(select(Lead).where(
        *lead_conditions,
    ).options(selectinload(Lead.contacts))).all()
    if len(leads) != len(payload.lead_ids):
        raise HTTPException(status_code=404, detail="One or more selected leads were not found in this workspace.")
    try:
        for lead in leads:
            change_lead_status(
                db,
                organization_id=organization_id,
                lead_id=lead.id,
                to_status=status,
                actor_user_id=actor.id,
                note=payload.note or "Bulk status update.",
            )
            if status == "do_not_contact":
                _record_do_not_contact(db, lead, actor, payload.note or "Lead marked Do not contact in the CRM.")
        _commit(db)
    except ValueError as error:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"updated": len(leads), "status": status, "status_label": STATUS_LABELS[status]}


@router.post("/leads/{lead_id}/notes", status_code=201)
def add_lead_note(
    lead_id: int,
    payload: NoteCreate,
    actor: User = Depends(_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    lead = _lead_in_workspace(db, _workspace_id(db), lead_id, actor)
    note = payload.note.strip()
    if not note:
        raise HTTPException(status_code=422, detail="Note cannot be blank.")
    timestamp = utcnow()
    lead.notes = f"{lead.notes.rstrip()}\n\n[{timestamp.isoformat()}] {actor.display_name or actor.email}: {note}".strip() if lead.notes else note
    _activity(db, lead_id=lead.id, actor=actor, activity_type="note", details=note)
    _commit(db)
    return {"lead_id": lead.id, "note": note, "created_at": timestamp.isoformat(), "actor": actor.display_name or actor.email}


@router.post("/leads/{lead_id}/assign")
def assign_lead_to_member(
    lead_id: int,
    payload: AssignmentUpdate,
    actor: User = Depends(_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _require_manager(actor)
    organization_id = _workspace_id(db)
    lead = _lead_in_workspace(db, organization_id, lead_id, actor)
    user = db.scalar(select(User).where(
        User.id == payload.user_id, User.organization_id == organization_id, User.is_active.is_(True)
    ))
    if user is None:
        raise HTTPException(status_code=404, detail="Choose an active team member in this workspace.")
    if payload.team_id is not None:
        member = db.scalar(select(TeamMember.id).where(
            TeamMember.team_id == payload.team_id,
            TeamMember.user_id == user.id,
            TeamMember.is_active.is_(True),
        ))
        if member is None:
            raise HTTPException(status_code=422, detail="That user is not an active member of the selected team.")
    try:
        assign_lead(
            db,
            organization_id=organization_id,
            lead_id=lead.id,
            user_id=user.id,
            team_id=payload.team_id,
            assigned_by_user_id=actor.id,
        )
        _activity(db, lead_id=lead.id, actor=actor, activity_type="assignment", details=f"Assigned to {user.display_name or user.email}.")
        _commit(db)
    except ValueError as error:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"lead_id": lead.id, "user_id": user.id, "assigned_to": user.display_name or user.email}


@router.post("/leads/{lead_id}/reminders", status_code=201)
def create_follow_up(
    lead_id: int,
    payload: ReminderCreate,
    actor: User = Depends(_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    organization_id = _workspace_id(db)
    lead = _lead_in_workspace(db, organization_id, lead_id, actor)
    if payload.user_id is not None and payload.user_id != actor.id:
        _require_manager(actor)
    user_id = payload.user_id or actor.id
    assigned_user = db.scalar(select(User).where(
        User.id == user_id, User.organization_id == organization_id, User.is_active.is_(True)
    ))
    if assigned_user is None:
        raise HTTPException(status_code=404, detail="Choose an active team member for this follow-up.")
    reminder = FollowUpReminder(
        lead_id=lead.id,
        user_id=assigned_user.id,
        due_date=payload.due_at,
        notes=payload.notes.strip() if payload.notes else None,
        is_completed=False,
    )
    db.add(reminder)
    _activity(db, lead_id=lead.id, actor=actor, activity_type="follow_up_scheduled", details=f"Follow-up scheduled for {payload.due_at.isoformat()}.")
    _commit(db)
    return {
        "id": reminder.id,
        "lead_id": lead.id,
        "due_at": reminder.due_date.isoformat(),
        "notes": reminder.notes,
        "user_id": reminder.user_id,
        "user": assigned_user.display_name or assigned_user.email,
        "is_completed": reminder.is_completed,
    }


@router.post("/reminders/{reminder_id}/complete")
def complete_follow_up(
    reminder_id: int,
    actor: User = Depends(_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    organization_id = _workspace_id(db)
    reminder = db.scalar(
        select(FollowUpReminder)
        .join(Lead, Lead.id == FollowUpReminder.lead_id)
        .where(FollowUpReminder.id == reminder_id, Lead.organization_id == organization_id)
    )
    if reminder is None:
        raise HTTPException(status_code=404, detail="Follow-up reminder was not found.")
    if reminder.user_id != actor.id:
        _require_manager(actor)
    if not reminder.is_completed:
        reminder.is_completed = True
        reminder.completed_at = utcnow()
        _activity(db, lead_id=reminder.lead_id, actor=actor, activity_type="follow_up_completed", details="Follow-up marked complete.")
        _commit(db)
    return {"id": reminder.id, "is_completed": reminder.is_completed}
