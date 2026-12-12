"""Add editable niche scoring rules and recorded lead qualification evidence."""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect


revision = "20261201_0010"
down_revision = "20261201_0009"
branch_labels = None
depends_on = None


FACTOR_POINTS = {
    "website": 8,
    "public_email": 8,
    "public_phone": 6,
    "category_match": 8,
    "location_recorded": 5,
    "online_enquiry": 15,
    "booking_process": 15,
    "business_size_evidence": 10,
    "specific_opportunity": 25,
}
NICHE_FACTOR_POINTS = {
    "coaching-institutes": {"website": 5, "public_email": 8, "public_phone": 5, "category_match": 8, "location_recorded": 4, "online_enquiry": 20, "booking_process": 12, "business_size_evidence": 8, "specific_opportunity": 30},
    "real-estate-agencies": {"website": 8, "public_email": 6, "public_phone": 8, "category_match": 8, "location_recorded": 5, "online_enquiry": 18, "booking_process": 18, "business_size_evidence": 8, "specific_opportunity": 21},
    "dental-clinics": {"website": 5, "public_email": 5, "public_phone": 5, "category_match": 7, "location_recorded": 3, "online_enquiry": 15, "booking_process": 25, "business_size_evidence": 10, "specific_opportunity": 25},
    "clinics": {"website": 5, "public_email": 5, "public_phone": 5, "category_match": 7, "location_recorded": 3, "online_enquiry": 15, "booking_process": 25, "business_size_evidence": 10, "specific_opportunity": 25},
    "restaurants": {"website": 6, "public_email": 4, "public_phone": 6, "category_match": 8, "location_recorded": 4, "online_enquiry": 12, "booking_process": 24, "business_size_evidence": 8, "specific_opportunity": 28},
    "cafes": {"website": 6, "public_email": 4, "public_phone": 6, "category_match": 8, "location_recorded": 4, "online_enquiry": 12, "booking_process": 24, "business_size_evidence": 8, "specific_opportunity": 28},
    "gyms": {"website": 6, "public_email": 5, "public_phone": 6, "category_match": 8, "location_recorded": 5, "online_enquiry": 14, "booking_process": 20, "business_size_evidence": 10, "specific_opportunity": 26},
    "salons": {"website": 5, "public_email": 5, "public_phone": 5, "category_match": 8, "location_recorded": 4, "online_enquiry": 10, "booking_process": 25, "business_size_evidence": 8, "specific_opportunity": 30},
    "gaming-cafes": {"website": 6, "public_email": 4, "public_phone": 6, "category_match": 8, "location_recorded": 4, "online_enquiry": 12, "booking_process": 22, "business_size_evidence": 10, "specific_opportunity": 28},
    "marketing-agencies": {"website": 10, "public_email": 8, "public_phone": 5, "category_match": 10, "location_recorded": 5, "online_enquiry": 15, "booking_process": 10, "business_size_evidence": 10, "specific_opportunity": 27},
    "e-commerce-businesses": {"website": 20, "public_email": 5, "public_phone": 3, "category_match": 10, "location_recorded": 2, "online_enquiry": 15, "booking_process": 8, "business_size_evidence": 12, "specific_opportunity": 25},
    "wholesalers-and-distributors": {"website": 8, "public_email": 7, "public_phone": 9, "category_match": 8, "location_recorded": 4, "online_enquiry": 18, "booking_process": 8, "business_size_evidence": 12, "specific_opportunity": 26},
}
OPPORTUNITIES = {
    "coaching-institutes": ["Admission enquiry capture and routing", "Course enquiry follow-up", "Counselling appointment scheduling", "Student follow-up reminders"],
    "real-estate-agencies": ["Property enquiry capture and routing", "Lead response follow-up", "Viewing appointment scheduling", "Property availability updates"],
    "dental-clinics": ["Appointment enquiry handling", "Appointment reminders", "Patient communication follow-up"],
    "restaurants": ["Reservation enquiries", "Order enquiry handling", "Customer feedback follow-up"],
    "cafes": ["Reservation enquiries", "Order enquiry handling", "Customer feedback follow-up"],
    "gyms": ["Membership enquiries", "Trial session bookings", "Class and membership reminders", "Member follow-up"],
    "salons": ["Appointment enquiries and scheduling", "Appointment reminders", "Customer feedback follow-up"],
    "gaming-cafes": ["Seat and event bookings", "Membership enquiries", "Customer feedback follow-up"],
    "marketing-agencies": ["Client intake and qualification", "Consultation scheduling", "Proposal follow-up"],
    "e-commerce-businesses": ["Product and order enquiries", "Order status communication", "Customer feedback and retention follow-up"],
    "wholesalers-and-distributors": ["Quote and order enquiries", "Stock availability requests", "Account follow-up reminders"],
    "other-businesses": ["Enquiry capture and routing", "Booking or appointment follow-up", "Customer communication and feedback"],
}


def _rules(slug: str) -> dict[str, object]:
    return {
        "factor_points": dict(NICHE_FACTOR_POINTS.get(slug, FACTOR_POINTS)),
        "potential_opportunities": list(OPPORTUNITIES.get(slug, OPPORTUNITIES["other-businesses"])),
    }


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    if "niches" not in inspector.get_table_names() or "leads" not in inspector.get_table_names():
        raise RuntimeError("Phase 2 niche and lead tables must exist before Phase 7.")

    niche_columns = {column["name"] for column in inspector.get_columns("niches")}
    if "scoring_rules" not in niche_columns:
        op.add_column("niches", sa.Column("scoring_rules", sa.JSON(), nullable=False, server_default=sa.text("'{}'")))
    lead_columns = {column["name"] for column in inspector.get_columns("leads")}
    if "qualification_evidence" not in lead_columns:
        op.add_column("leads", sa.Column("qualification_evidence", sa.JSON(), nullable=False, server_default=sa.text("'{}'")))

    table = sa.table("niches", sa.column("id", sa.Integer()), sa.column("slug", sa.String()), sa.column("scoring_rules", sa.JSON()))
    for row in bind.execute(sa.select(table.c.id, table.c.slug, table.c.scoring_rules)).mappings():
        if not row["scoring_rules"]:
            bind.execute(
                sa.update(table).where(table.c.id == row["id"]).values(scoring_rules=_rules(row["slug"] or ""))
            )


def downgrade() -> None:
    raise RuntimeError(
        "Phase 7 scoring history is forward-only. Restore a verified database backup to reverse it."
    )