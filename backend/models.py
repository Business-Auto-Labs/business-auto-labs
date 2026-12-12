"""Relational CRM models. Optional organization links preserve unmapped legacy rows."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, Float, ForeignKey, Index, Integer, JSON,
    String, Text, UniqueConstraint, text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base, TimestampMixin, UTCDateTime, utcnow


class Organization(TimestampMixin, Base):
    __tablename__ = "organizations"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    slug: Mapped[str] = mapped_column(String(180), unique=True, nullable=False)
    timezone: Mapped[str] = mapped_column(String(80), default="UTC", nullable=False)

    users: Mapped[list["User"]] = relationship(back_populates="organization")
    teams: Mapped[list["Team"]] = relationship(back_populates="organization", cascade="all, delete-orphan")
    niche_links: Mapped[list["OrganizationNiche"]] = relationship(back_populates="organization", cascade="all, delete-orphan")
    search_configurations: Mapped[list["SearchConfiguration"]] = relationship(back_populates="organization")
    leads: Mapped[list["Lead"]] = relationship(back_populates="organization")
    campaigns: Mapped[list["Campaign"]] = relationship(back_populates="organization")


class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int | None] = mapped_column(ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True, index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(50), default="sales_rep", nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(120))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("1"), nullable=False)

    organization: Mapped["Organization | None"] = relationship(back_populates="users")
    team_memberships: Mapped[list["TeamMember"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    assignments: Mapped[list["LeadAssignment"]] = relationship(back_populates="user", foreign_keys="LeadAssignment.user_id")
    assigned_leads: Mapped[list["Lead"]] = relationship(back_populates="assigned_to", foreign_keys="Lead.assigned_to_user_id")
    activities: Mapped[list["CRMActivity"]] = relationship(back_populates="user")
    reminders: Mapped[list["FollowUpReminder"]] = relationship(back_populates="user")
    authored_drafts: Mapped[list["EmailDraft"]] = relationship(back_populates="created_by")


class Team(TimestampMixin, Base):
    __tablename__ = "teams"

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)

    organization: Mapped["Organization"] = relationship(back_populates="teams")
    members: Mapped[list["TeamMember"]] = relationship(back_populates="team", cascade="all, delete-orphan")
    assignments: Mapped[list["LeadAssignment"]] = relationship(back_populates="team")

    __table_args__ = (UniqueConstraint("organization_id", "name", name="uq_teams_org_name"),)


class TeamMember(TimestampMixin, Base):
    __tablename__ = "team_members"

    id: Mapped[int] = mapped_column(primary_key=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(30), default="sales_rep", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    joined_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)

    team: Mapped["Team"] = relationship(back_populates="members")
    user: Mapped["User"] = relationship(back_populates="team_memberships")

    __table_args__ = (
        UniqueConstraint("team_id", "user_id", name="uq_team_members_team_user"),
        CheckConstraint("role IN ('owner','admin','manager','sales_rep')", name="ck_team_members_role"),
    )


class Niche(TimestampMixin, Base):
    __tablename__ = "niches"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    slug: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(Text)
    search_keywords: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    alternative_terms: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    business_categories: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    osm_tag_filters: Mapped[list[dict[str, str]]] = mapped_column(
        JSON, default=list, server_default=text("'[]'"), nullable=False
    )
    qualification_criteria: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    scoring_rules: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, server_default=text("'{}'"), nullable=False)
    custom_fields: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    leads: Mapped[list["Lead"]] = relationship(back_populates="niche", foreign_keys="Lead.niche_id")
    lead_links: Mapped[list["LeadNiche"]] = relationship(back_populates="niche", cascade="all, delete-orphan")
    organization_links: Mapped[list["OrganizationNiche"]] = relationship(back_populates="niche", cascade="all, delete-orphan")
    search_configurations: Mapped[list["SearchConfiguration"]] = relationship(back_populates="niche")
    campaign_links: Mapped[list["CampaignNiche"]] = relationship(back_populates="niche", cascade="all, delete-orphan")

    __table_args__ = (Index("ix_niches_active_name", "is_active", "name"),)

class OrganizationNiche(TimestampMixin, Base):
    __tablename__ = "organization_niches"

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    niche_id: Mapped[int] = mapped_column(ForeignKey("niches.id", ondelete="RESTRICT"), nullable=False, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    organization: Mapped["Organization"] = relationship(back_populates="niche_links")
    niche: Mapped["Niche"] = relationship(back_populates="organization_links")

    __table_args__ = (UniqueConstraint("organization_id", "niche_id", name="uq_organization_niche"),)


class Country(TimestampMixin, Base):
    __tablename__ = "countries"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    code: Mapped[str] = mapped_column(String(3), unique=True, nullable=False, index=True)
    default_language: Mapped[str] = mapped_column(String(35), default="en", nullable=False)
    search_configuration: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    overpass_area_id: Mapped[int | None] = mapped_column(BigInteger)
    overpass_area_ids: Mapped[list[int]] = mapped_column(JSON, default=list, server_default=text("'[]'"), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    regions: Mapped[list["Region"]] = relationship(back_populates="country")
    leads: Mapped[list["Lead"]] = relationship(back_populates="country")

    __table_args__ = (
        CheckConstraint("length(code) BETWEEN 2 AND 3", name="ck_countries_code_length"),
        Index("ix_countries_active_name", "is_active", "name"),
    )

class Region(TimestampMixin, Base):
    __tablename__ = "regions"

    id: Mapped[int] = mapped_column(primary_key=True)
    country_id: Mapped[int] = mapped_column(ForeignKey("countries.id", ondelete="RESTRICT"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    region_type: Mapped[str] = mapped_column(String(40), default="state_or_region", nullable=False)
    overpass_area_id: Mapped[int | None] = mapped_column(BigInteger)
    overpass_area_ids: Mapped[list[int]] = mapped_column(JSON, default=list, server_default=text("'[]'"), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    country: Mapped["Country"] = relationship(back_populates="regions")
    cities: Mapped[list["City"]] = relationship(back_populates="region")
    leads: Mapped[list["Lead"]] = relationship(back_populates="region")
    __table_args__ = (Index("ix_regions_country_active", "country_id", "is_active", "name"),)

class City(TimestampMixin, Base):
    __tablename__ = "cities"

    id: Mapped[int] = mapped_column(primary_key=True)
    region_id: Mapped[int] = mapped_column(ForeignKey("regions.id", ondelete="RESTRICT"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    overpass_area_id: Mapped[int | None] = mapped_column(BigInteger)
    overpass_area_ids: Mapped[list[int]] = mapped_column(JSON, default=list, server_default=text("'[]'"), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    region: Mapped["Region"] = relationship(back_populates="cities")
    leads: Mapped[list["Lead"]] = relationship(back_populates="city")
    __table_args__ = (
        Index("ix_cities_region_name", "region_id", "name"),
        Index("ix_cities_region_active", "region_id", "is_active", "name"),
    )

class DataSource(TimestampMixin, Base):
    __tablename__ = "data_sources"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    base_url: Mapped[str | None] = mapped_column(String(512))
    source_kind: Mapped[str] = mapped_column(String(40), default="other", nullable=False)

    scraping_jobs: Mapped[list["ScrapingJob"]] = relationship(back_populates="data_source")
    leads: Mapped[list["Lead"]] = relationship(back_populates="data_source")
    lead_sources: Mapped[list["LeadSource"]] = relationship(back_populates="data_source")


class SearchConfiguration(TimestampMixin, Base):
    __tablename__ = "search_configurations"

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(140), nullable=False)
    niche_id: Mapped[int | None] = mapped_column(ForeignKey("niches.id", ondelete="SET NULL"), index=True)
    country_id: Mapped[int | None] = mapped_column(ForeignKey("countries.id", ondelete="SET NULL"), index=True)
    region_id: Mapped[int | None] = mapped_column(ForeignKey("regions.id", ondelete="SET NULL"), index=True)
    city_id: Mapped[int | None] = mapped_column(ForeignKey("cities.id", ondelete="SET NULL"), index=True)
    query_text: Mapped[str | None] = mapped_column(Text)
    options: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    organization: Mapped["Organization"] = relationship(back_populates="search_configurations")
    niche: Mapped["Niche | None"] = relationship(back_populates="search_configurations")
    jobs: Mapped[list["ScrapingJob"]] = relationship(back_populates="search_configuration")
    __table_args__ = (Index("ix_search_configs_org_active_name", "organization_id", "is_active", "name"),)

class ScrapingJob(TimestampMixin, Base):
    __tablename__ = "scraping_jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int | None] = mapped_column(ForeignKey("organizations.id", ondelete="SET NULL"), index=True)
    search_configuration_id: Mapped[int | None] = mapped_column(ForeignKey("search_configurations.id", ondelete="SET NULL"), index=True)
    data_source_id: Mapped[int] = mapped_column(ForeignKey("data_sources.id", ondelete="RESTRICT"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(50), default="pending", nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    result_summary: Mapped[str | None] = mapped_column(Text)
    query_text: Mapped[str | None] = mapped_column(Text)
    query_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    request_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict, server_default=text("'{}'"), nullable=False
    )
    max_results: Mapped[int | None] = mapped_column(Integer)
    discovered_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    duplicates_skipped: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    records_imported: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    failed_records: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text)
    was_cached: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)

    data_source: Mapped["DataSource"] = relationship(back_populates="scraping_jobs")
    search_configuration: Mapped["SearchConfiguration | None"] = relationship(back_populates="jobs")
    __table_args__ = (
        Index("ix_scraping_jobs_status_created", "status", "created_at"),
        CheckConstraint("discovered_count >= 0 AND duplicates_skipped >= 0 AND records_imported >= 0 AND failed_records >= 0", name="ck_scraping_job_counts_nonnegative"),
        CheckConstraint("max_results IS NULL OR max_results BETWEEN 1 AND 200", name="ck_scraping_job_max_results"),
    )


class DiscoveryQueryCache(Base):
    __tablename__ = "discovery_query_cache"

    query_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    query_text: Mapped[str] = mapped_column(Text, nullable=False)
    results: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, index=True)


class DiscoveryProviderState(Base):
    __tablename__ = "discovery_provider_state"

    provider_key: Mapped[str] = mapped_column(String(80), primary_key=True)
    last_request_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class Lead(TimestampMixin, Base):
    __tablename__ = "leads"

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int | None] = mapped_column(ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True, index=True)
    business_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    business_category: Mapped[str | None] = mapped_column(String(160))
    niche_id: Mapped[int] = mapped_column(ForeignKey("niches.id", ondelete="RESTRICT"), nullable=False)
    country_id: Mapped[int] = mapped_column(ForeignKey("countries.id", ondelete="RESTRICT"), nullable=False)
    region_id: Mapped[int | None] = mapped_column(ForeignKey("regions.id", ondelete="SET NULL"), index=True)
    city_id: Mapped[int | None] = mapped_column(ForeignKey("cities.id", ondelete="SET NULL"), index=True)
    address: Mapped[str | None] = mapped_column(Text)
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    website: Mapped[str | None] = mapped_column(String(512))
    public_phone: Mapped[str | None] = mapped_column(String(80))
    public_email: Mapped[str | None] = mapped_column(String(320))
    email_validation_status: Mapped[str] = mapped_column(String(30), default="unknown", server_default="unknown", nullable=False)
    original_source: Mapped[str | None] = mapped_column(String(120))
    original_source_url: Mapped[str | None] = mapped_column(Text)
    data_source_id: Mapped[int | None] = mapped_column(ForeignKey("data_sources.id", ondelete="SET NULL"), index=True)
    discovered_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    crm_status: Mapped[str] = mapped_column(String(50), default="discovered", server_default="discovered", nullable=False, index=True)
    qualification_score: Mapped[float] = mapped_column(Float, default=0.0, server_default="0", nullable=False)
    qualification_evidence: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, server_default=text("'{}'"), nullable=False)
    normalized_name: Mapped[str | None] = mapped_column(String(255))
    dedupe_key: Mapped[str | None] = mapped_column(String(64))
    notes: Mapped[str | None] = mapped_column(Text)
    assigned_to_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)

    organization: Mapped["Organization | None"] = relationship(back_populates="leads")
    niche: Mapped["Niche"] = relationship(back_populates="leads", foreign_keys=[niche_id])
    country: Mapped["Country"] = relationship(back_populates="leads")
    region: Mapped["Region | None"] = relationship(back_populates="leads")
    city: Mapped["City | None"] = relationship(back_populates="leads")
    data_source: Mapped["DataSource | None"] = relationship(back_populates="leads")
    assigned_to: Mapped["User | None"] = relationship(back_populates="assigned_leads", foreign_keys=[assigned_to_user_id])
    niche_links: Mapped[list["LeadNiche"]] = relationship(back_populates="lead", cascade="all, delete-orphan")
    niches: Mapped[list["Niche"]] = relationship(secondary="lead_niches", viewonly=True)
    contacts: Mapped[list["LeadContact"]] = relationship(back_populates="lead", cascade="all, delete-orphan")
    public_emails: Mapped[list["PublicBusinessEmail"]] = relationship(
        back_populates="lead", cascade="all, delete-orphan"
    )
    sources: Mapped[list["LeadSource"]] = relationship(back_populates="lead", cascade="all, delete-orphan")
    score_history: Mapped[list["LeadScore"]] = relationship(back_populates="lead", cascade="all, delete-orphan")
    assignments: Mapped[list["LeadAssignment"]] = relationship(back_populates="lead", cascade="all, delete-orphan")
    activities: Mapped[list["CRMActivity"]] = relationship(back_populates="lead", cascade="all, delete-orphan")
    status_history: Mapped[list["LeadStatusHistory"]] = relationship(back_populates="lead", cascade="all, delete-orphan")
    reminders: Mapped[list["FollowUpReminder"]] = relationship(back_populates="lead", cascade="all, delete-orphan")
    campaign_contacts: Mapped[list["CampaignContact"]] = relationship(back_populates="lead", cascade="all, delete-orphan")
    do_not_contact_records: Mapped[list["DoNotContact"]] = relationship(back_populates="lead")

    __table_args__ = (
        CheckConstraint("latitude IS NULL OR latitude BETWEEN -90 AND 90", name="ck_leads_latitude_range"),
        CheckConstraint("longitude IS NULL OR longitude BETWEEN -180 AND 180", name="ck_leads_longitude_range"),
        Index("ix_leads_org_status", "organization_id", "crm_status"),
        Index("ix_leads_org_niche_country", "organization_id", "niche_id", "country_id"),
        Index("ix_leads_org_discovered", "organization_id", "discovered_at"),
        Index("ix_leads_org_score", "organization_id", "qualification_score"),
        Index("uq_leads_org_dedupe", "organization_id", "dedupe_key", unique=True,
              sqlite_where=text("organization_id IS NOT NULL AND dedupe_key IS NOT NULL"),
              postgresql_where=text("organization_id IS NOT NULL AND dedupe_key IS NOT NULL")),
    )


class LeadNiche(Base):
    __tablename__ = "lead_niches"

    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), nullable=False, index=True)
    niche_id: Mapped[int] = mapped_column(ForeignKey("niches.id", ondelete="RESTRICT"), nullable=False, index=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    added_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    lead: Mapped["Lead"] = relationship(back_populates="niche_links")
    niche: Mapped["Niche"] = relationship(back_populates="lead_links")
    __table_args__ = (UniqueConstraint("lead_id", "niche_id", name="uq_lead_niche"),)


class LeadContact(TimestampMixin, Base):
    __tablename__ = "lead_contacts"

    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), nullable=False, index=True)
    contact_type: Mapped[str] = mapped_column(String(50), nullable=False)
    value: Mapped[str] = mapped_column(String(512), nullable=False)
    normalized_value: Mapped[str | None] = mapped_column(String(512))
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_public: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("1"), nullable=False)

    lead: Mapped["Lead"] = relationship(back_populates="contacts")
    verifications: Mapped[list["EmailVerification"]] = relationship(back_populates="contact", cascade="all, delete-orphan")
    do_not_contact_records: Mapped[list["DoNotContact"]] = relationship(back_populates="contact")
    __table_args__ = (
        Index("uq_lead_contact_normalized", "lead_id", "contact_type", "normalized_value", unique=True),
        Index("ix_lead_contact_type_value", "contact_type", "normalized_value"),
    )


class LeadSource(TimestampMixin, Base):
    __tablename__ = "lead_sources"

    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), nullable=False, index=True)
    data_source_id: Mapped[int | None] = mapped_column(ForeignKey("data_sources.id", ondelete="SET NULL"), index=True)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    source_record_id: Mapped[str | None] = mapped_column(String(160))
    is_original: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    discovered_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)

    lead: Mapped["Lead"] = relationship(back_populates="sources")
    data_source: Mapped["DataSource | None"] = relationship(back_populates="lead_sources")
    __table_args__ = (
        UniqueConstraint("lead_id", "normalized_url", name="uq_lead_source_url"),
        Index(
            "uq_lead_source_record",
            "data_source_id",
            "source_record_id",
            unique=True,
            sqlite_where=text("data_source_id IS NOT NULL AND source_record_id IS NOT NULL"),
            postgresql_where=text("data_source_id IS NOT NULL AND source_record_id IS NOT NULL"),
        ),
    )


class EmailVerification(TimestampMixin, Base):
    __tablename__ = "email_verifications"

    id: Mapped[int] = mapped_column(primary_key=True)
    lead_contact_id: Mapped[int] = mapped_column(ForeignKey("lead_contacts.id", ondelete="CASCADE"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(50), nullable=False)
    validation_method: Mapped[str] = mapped_column(String(40), default="manual", server_default="manual", nullable=False)
    provider_name: Mapped[str | None] = mapped_column(String(120))
    result_details: Mapped[str | None] = mapped_column(Text)
    smtp_response: Mapped[str | None] = mapped_column(Text)
    # Independent local checks; mailbox_status intentionally remains unknown because
    # this application never probes SMTP mailboxes.
    syntax_status: Mapped[str] = mapped_column(String(24), default="not_checked", server_default="not_checked", nullable=False)
    domain_status: Mapped[str] = mapped_column(String(24), default="not_checked", server_default="not_checked", nullable=False)
    mx_status: Mapped[str] = mapped_column(String(24), default="not_checked", server_default="not_checked", nullable=False)
    risk_status: Mapped[str] = mapped_column(String(24), default="not_checked", server_default="not_checked", nullable=False)
    mailbox_status: Mapped[str] = mapped_column(String(24), default="not_checked", server_default="not_checked", nullable=False)
    dns_records: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, server_default=text("'{}'"), nullable=False)
    verified_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    contact: Mapped["LeadContact"] = relationship(back_populates="verifications")

    __table_args__ = (
        Index("ix_email_verifications_status", "status"),
        Index("ix_email_verifications_syntax_status", "syntax_status"),
        Index("ix_email_verifications_domain_status", "domain_status"),
        Index("ix_email_verifications_mx_status", "mx_status"),
        Index("ix_email_verifications_risk_status", "risk_status"),
    )


EmailValidationResult = EmailVerification


class EmailDiscoveryJob(TimestampMixin, Base):
    __tablename__ = "email_discovery_jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int | None] = mapped_column(
        ForeignKey("organizations.id", ondelete="SET NULL"), index=True
    )
    status: Mapped[str] = mapped_column(String(32), default="queued", nullable=False)
    requested_businesses: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    businesses_processed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    websites_accessed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    emails_discovered: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    businesses_without_email: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_website_requests: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cached_lookups: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    request_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    error_message: Mapped[str | None] = mapped_column(Text)

    attempts: Mapped[list["EmailDiscoveryAttempt"]] = relationship(
        back_populates="job", cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index("ix_email_discovery_jobs_org_created", "organization_id", "created_at"),
        Index("ix_email_discovery_jobs_status_created", "status", "created_at"),
        CheckConstraint(
            "requested_businesses >= 0 AND businesses_processed >= 0 AND websites_accessed >= 0 "
            "AND emails_discovered >= 0 AND businesses_without_email >= 0 "
            "AND failed_website_requests >= 0 AND cached_lookups >= 0",
            name="ck_email_discovery_job_counts_nonnegative",
        ),
        CheckConstraint(
            "status IN ('queued','running','completed','completed_with_errors','failed')",
            name="ck_email_discovery_job_status",
        ),
    )


class EmailDiscoveryAttempt(Base):
    __tablename__ = "email_discovery_attempts"

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(
        ForeignKey("email_discovery_jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    lead_id: Mapped[int] = mapped_column(
        ForeignKey("leads.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    website_url: Mapped[str | None] = mapped_column(Text)
    pages_checked: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    emails_found: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    was_cached: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    error_reason: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())

    job: Mapped["EmailDiscoveryJob"] = relationship(back_populates="attempts")

    __table_args__ = (
        Index("ix_email_discovery_attempts_job_status", "job_id", "status"),
        CheckConstraint("pages_checked >= 0 AND emails_found >= 0", name="ck_email_discovery_attempt_counts"),
        CheckConstraint(
            "status IN ('found','no_email','failed','blocked')",
            name="ck_email_discovery_attempt_status",
        ),
    )


class PublicBusinessEmail(TimestampMixin, Base):
    __tablename__ = "public_business_emails"

    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int] = mapped_column(
        ForeignKey("leads.id", ondelete="CASCADE"), nullable=False, index=True
    )
    email_address: Mapped[str] = mapped_column(String(320), nullable=False)
    normalized_email: Mapped[str] = mapped_column(String(320), nullable=False)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    discovered_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    email_type: Mapped[str | None] = mapped_column(String(40))
    extraction_method: Mapped[str] = mapped_column(String(60), nullable=False)

    lead: Mapped["Lead"] = relationship(back_populates="public_emails")

    __table_args__ = (
        UniqueConstraint("lead_id", "normalized_email", name="uq_public_business_email_lead"),
        Index("ix_public_business_emails_discovered", "discovered_at"),
        Index("ix_public_business_emails_normalized", "normalized_email"),
    )


class EmailDiscoveryCache(Base):
    __tablename__ = "email_discovery_cache"

    cache_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    canonical_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    results: Mapped[list[dict[str, str | None]]] = mapped_column(JSON, default=list, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text)
    checked_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, index=True)


class WebsiteDomainRateLimit(Base):
    __tablename__ = "website_domain_rate_limits"

    hostname: Mapped[str] = mapped_column(String(253), primary_key=True)
    last_request_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class LeadScore(Base):
    __tablename__ = "lead_scores"

    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), nullable=False, index=True)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    score_type: Mapped[str] = mapped_column(String(40), default="qualification", nullable=False)
    factors: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    lead: Mapped["Lead"] = relationship(back_populates="score_history")
    __table_args__ = (Index("ix_lead_scores_lead_created", "lead_id", "created_at"),)


from models_operations import (  # noqa: E402,F401
    AuthSession, Campaign, CampaignContact, CampaignNiche, CRMActivity, DoNotContact,
    EmailDraft, FollowUpReminder, LeadAssignment, LeadStatusHistory,
    SuppressionRecord,
)
