"""Explainable, positive-signal-only lead qualification."""
from __future__ import annotations

import re
from copy import deepcopy
from typing import Any


DEFAULT_FACTOR_POINTS: dict[str, int] = {
    "website": 5,
    "public_email": 8,
    "public_phone": 22,
    "category_match": 5,
    "location_recorded": 3,
    "online_enquiry": 8,
    "booking_process": 8,
    "business_size_evidence": 10,
    "specific_opportunity": 5,
    "automation_benefit": 13,
    "cost_saving_potential": 13,
}

# Niche presets keep the phone channel at the highest single-factor weight,
# while confirmed automation and potential savings together drive top priority.
_NICHE_FACTOR_POINTS: dict[str, dict[str, int]] = {
    "coaching-institutes": {"website": 4, "public_email": 7, "public_phone": 22, "category_match": 5, "location_recorded": 3, "online_enquiry": 10, "booking_process": 8, "business_size_evidence": 10, "specific_opportunity": 5, "automation_benefit": 13, "cost_saving_potential": 13},
    "real-estate-agencies": {"website": 5, "public_email": 7, "public_phone": 22, "category_match": 5, "location_recorded": 3, "online_enquiry": 9, "booking_process": 9, "business_size_evidence": 10, "specific_opportunity": 5, "automation_benefit": 12, "cost_saving_potential": 13},
    "dental-clinics": {"website": 3, "public_email": 7, "public_phone": 22, "category_match": 5, "location_recorded": 3, "online_enquiry": 8, "booking_process": 12, "business_size_evidence": 10, "specific_opportunity": 5, "automation_benefit": 12, "cost_saving_potential": 13},
    "clinics": {"website": 3, "public_email": 7, "public_phone": 22, "category_match": 5, "location_recorded": 3, "online_enquiry": 8, "booking_process": 12, "business_size_evidence": 10, "specific_opportunity": 5, "automation_benefit": 12, "cost_saving_potential": 13},
    "restaurants": {"website": 5, "public_email": 8, "public_phone": 22, "category_match": 5, "location_recorded": 3, "online_enquiry": 8, "booking_process": 9, "business_size_evidence": 10, "specific_opportunity": 5, "automation_benefit": 12, "cost_saving_potential": 13},
    "cafes": {"website": 5, "public_email": 8, "public_phone": 22, "category_match": 5, "location_recorded": 3, "online_enquiry": 8, "booking_process": 9, "business_size_evidence": 10, "specific_opportunity": 5, "automation_benefit": 12, "cost_saving_potential": 13},
    "gyms": {"website": 5, "public_email": 8, "public_phone": 22, "category_match": 5, "location_recorded": 3, "online_enquiry": 9, "booking_process": 10, "business_size_evidence": 10, "specific_opportunity": 5, "automation_benefit": 11, "cost_saving_potential": 12},
    "salons": {"website": 3, "public_email": 7, "public_phone": 22, "category_match": 5, "location_recorded": 3, "online_enquiry": 7, "booking_process": 12, "business_size_evidence": 10, "specific_opportunity": 7, "automation_benefit": 12, "cost_saving_potential": 12},
    "gaming-cafes": {"website": 5, "public_email": 8, "public_phone": 22, "category_match": 5, "location_recorded": 3, "online_enquiry": 8, "booking_process": 10, "business_size_evidence": 10, "specific_opportunity": 5, "automation_benefit": 12, "cost_saving_potential": 12},
    "marketing-agencies": {"website": 8, "public_email": 8, "public_phone": 22, "category_match": 8, "location_recorded": 5, "online_enquiry": 8, "booking_process": 5, "business_size_evidence": 10, "specific_opportunity": 5, "automation_benefit": 10, "cost_saving_potential": 11},
    "e-commerce-businesses": {"website": 10, "public_email": 8, "public_phone": 22, "category_match": 8, "location_recorded": 3, "online_enquiry": 10, "booking_process": 5, "business_size_evidence": 10, "specific_opportunity": 5, "automation_benefit": 9, "cost_saving_potential": 10},
    "wholesalers-and-distributors": {"website": 5, "public_email": 8, "public_phone": 22, "category_match": 5, "location_recorded": 3, "online_enquiry": 10, "booking_process": 5, "business_size_evidence": 10, "specific_opportunity": 5, "automation_benefit": 12, "cost_saving_potential": 15},
}

FACTOR_LABELS: dict[str, str] = {
    "website": "Business website is listed",
    "public_email": "Public business email is available",
    "public_phone": "Public business phone is available (highest single contact weight)",
    "category_match": "Business category matches the selected niche",
    "location_recorded": "Region or city is recorded",
    "online_enquiry": "An online enquiry process was observed",
    "booking_process": "A booking, appointment, reservation, or scheduling process was observed",
    "business_size_evidence": "Public evidence of an established or popular business was documented",
    "specific_opportunity": "A specific automation opportunity was documented",
    "automation_benefit": "A concrete automation benefit was documented",
    "cost_saving_potential": "A potential cost-saving opportunity was documented",
}

# Saved Phase 7 defaults are upgraded in memory only when their complete point
# map exactly matches these built-ins. Any administrator customization stays.
_LEGACY_DEFAULT_FACTOR_POINTS = {
    "website": 8, "public_email": 8, "public_phone": 6, "category_match": 8,
    "location_recorded": 5, "online_enquiry": 15, "booking_process": 15,
    "business_size_evidence": 10, "specific_opportunity": 25,
}
_LEGACY_NICHE_FACTOR_POINTS = {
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

NICHE_OPPORTUNITIES: dict[str, list[str]] = {
    "coaching-institutes": [
        "Admission enquiry capture and routing",
        "Course enquiry follow-up",
        "Counselling appointment scheduling",
        "Student follow-up reminders",
    ],
    "real-estate-agencies": [
        "Property enquiry capture and routing",
        "Lead response follow-up",
        "Viewing appointment scheduling",
        "Property availability updates",
    ],
    "dental-clinics": [
        "Appointment enquiry handling",
        "Appointment reminders",
        "Patient communication follow-up",
    ],
    "clinics": [
        "Appointment enquiry handling",
        "Appointment reminders",
        "Patient communication follow-up",
    ],
    "restaurants": [
        "Reservation enquiries",
        "Order enquiry handling",
        "Customer feedback follow-up",
    ],
    "cafes": [
        "Reservation enquiries",
        "Order enquiry handling",
        "Customer feedback follow-up",
    ],
    "gyms": [
        "Membership enquiries",
        "Trial session bookings",
        "Class and membership reminders",
        "Member follow-up",
    ],
    "salons": [
        "Appointment enquiries and scheduling",
        "Appointment reminders",
        "Customer feedback follow-up",
    ],
    "gaming-cafes": [
        "Seat and event bookings",
        "Membership enquiries",
        "Customer feedback follow-up",
    ],
    "marketing-agencies": [
        "Client intake and qualification",
        "Consultation scheduling",
        "Proposal follow-up",
    ],
    "e-commerce-businesses": [
        "Product and order enquiries",
        "Order status communication",
        "Customer feedback and retention follow-up",
    ],
    "wholesalers-and-distributors": [
        "Quote and order enquiries",
        "Stock availability requests",
        "Account follow-up reminders",
    ],
    "other-businesses": [
        "Enquiry capture and routing",
        "Booking or appointment follow-up",
        "Customer communication and feedback",
    ],
}

GENERIC_OPPORTUNITIES = NICHE_OPPORTUNITIES["other-businesses"]
_ALLOWED_RULE_KEYS = {"factor_points", "potential_opportunities"}


def default_scoring_rules(niche_slug: str | None) -> dict[str, Any]:
    slug = (niche_slug or "").strip().casefold()
    opportunities = NICHE_OPPORTUNITIES.get(slug, GENERIC_OPPORTUNITIES)
    return {
        "factor_points": dict(_NICHE_FACTOR_POINTS.get(slug, DEFAULT_FACTOR_POINTS)),
        "potential_opportunities": list(opportunities),
    }


def normalize_scoring_rules(value: Any, niche_slug: str | None = None, *, validate_total: bool = True) -> dict[str, Any]:
    """Validate and fill scoring rules, preserving an editable per-niche JSON shape."""
    slug = (niche_slug or "").strip().casefold()
    if value is None or value == {}:
        return default_scoring_rules(niche_slug)
    if not isinstance(value, dict):
        raise ValueError("Scoring rules must be a JSON object.")
    unknown = set(value) - _ALLOWED_RULE_KEYS
    if unknown:
        raise ValueError("Unsupported scoring rule keys: " + ", ".join(sorted(unknown)))

    result = default_scoring_rules(niche_slug)
    raw_points = value.get("factor_points", {})
    if not isinstance(raw_points, dict):
        raise ValueError("factor_points must be a JSON object.")
    unknown_factors = set(raw_points) - set(DEFAULT_FACTOR_POINTS)
    if unknown_factors:
        raise ValueError("Unsupported scoring factors: " + ", ".join(sorted(unknown_factors)))
    legacy_defaults = _LEGACY_NICHE_FACTOR_POINTS.get(slug, _LEGACY_DEFAULT_FACTOR_POINTS)
    is_legacy_builtin = bool(raw_points) and set(raw_points) == set(legacy_defaults) and all(
        raw_points.get(key) == value for key, value in legacy_defaults.items()
    )
    is_legacy_custom = bool(raw_points) and set(raw_points).issubset(legacy_defaults) and not is_legacy_builtin
    if is_legacy_custom:
        # Keep the saved old weights and leave newly introduced factors at zero
        # until an administrator explicitly assigns them points.
        result["factor_points"] = {key: 0 for key in DEFAULT_FACTOR_POINTS}
        result["factor_points"].update(legacy_defaults)
    for key, points in raw_points.items():
        if isinstance(points, bool) or not isinstance(points, int) or not 0 <= points <= 100:
            raise ValueError(f"The points for {key} must be a whole number from 0 to 100.")
        if not is_legacy_builtin:
            result["factor_points"][key] = points

    if validate_total and sum(result["factor_points"].values()) > 100:
        raise ValueError("Configured factor points must total 100 or fewer.")

    if "potential_opportunities" in value:
        opportunities = value["potential_opportunities"]
        if not isinstance(opportunities, list) or len(opportunities) > 20:
            raise ValueError("potential_opportunities must be a list of at most 20 items.")
        cleaned: list[str] = []
        seen: set[str] = set()
        for item in opportunities:
            if not isinstance(item, str) or len(item.strip()) > 160:
                raise ValueError("Each potential opportunity must be text of 160 characters or fewer.")
            label = item.strip()
            key = label.casefold()
            if label and key not in seen:
                cleaned.append(label)
                seen.add(key)
        result["potential_opportunities"] = cleaned
    return result


def _normalized_text(value: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (value or "").casefold()).strip()


def _evidence_status(observed: bool | None) -> str:
    if observed is True:
        return "observed"
    if observed is False:
        return "not_observed"
    return "not_recorded"


def calculate_qualification(lead: Any, niche: Any) -> dict[str, Any]:
    """Score only positive, recorded signals. Missing/negative facts never subtract points."""
    rules = normalize_scoring_rules(getattr(niche, "scoring_rules", None), getattr(niche, "slug", None))
    weights = rules["factor_points"]
    evidence = getattr(lead, "qualification_evidence", None) or {}
    contacts = getattr(lead, "contacts", None) or []
    public_emails = getattr(lead, "public_emails", None) or []

    has_email = bool((getattr(lead, "public_email", None) or "").strip()) or any(
        bool((getattr(item, "email_address", None) or "").strip())
        for item in public_emails
    ) or any(
        getattr(contact, "is_public", True)
        and (getattr(contact, "contact_type", None) or "").casefold() == "email"
        and bool((getattr(contact, "value", None) or "").strip())
        for contact in contacts
    )
    has_phone = bool((getattr(lead, "public_phone", None) or "").strip()) or any(
        getattr(contact, "is_public", True)
        and (getattr(contact, "contact_type", None) or "").casefold() in {"phone", "telephone", "mobile", "business_phone"}
        and bool((getattr(contact, "value", None) or "").strip())
        for contact in contacts
    )
    category = _normalized_text(getattr(lead, "business_category", None))
    categories = {_normalized_text(item) for item in (getattr(niche, "business_categories", None) or []) if item}
    category_match = bool(category and category in categories)
    location_recorded = bool(
        getattr(lead, "city_id", None)
        or getattr(lead, "region_id", None)
        or getattr(lead, "address", None)
    )
    has_category = bool(category)
    size_indicator = (evidence.get("business_size_indicator") or "").strip()
    specific_opportunity = (evidence.get("specific_opportunity") or "").strip()
    automation_benefit = evidence.get("automation_benefit") if isinstance(evidence.get("automation_benefit"), bool) else None
    cost_saving_potential = evidence.get("cost_saving_potential") if isinstance(evidence.get("cost_saving_potential"), bool) else None

    observed: dict[str, tuple[bool | None, str]] = {
        "website": (True if (getattr(lead, "website", None) or "").strip() else None, "A website URL is present on this lead."),
        "public_email": (True if has_email else None, "A public business email is present on this lead."),
        "public_phone": (True if has_phone else None, "A public business phone number is present on this lead."),
        "category_match": ((category_match if has_category else None), "The recorded business category matches a configured niche category."),
        "location_recorded": (True if location_recorded else None, "The lead has an address, region, or city recorded."),
        "online_enquiry": (evidence.get("online_enquiry"), "The operator recorded an online enquiry process."),
        "booking_process": (evidence.get("booking_process"), "The operator recorded a booking or scheduling process."),
        "business_size_evidence": (True if size_indicator else None, "Public evidence was recorded for business scale, longevity, or popularity."),
        "specific_opportunity": (True if specific_opportunity else None, "A specific automation opportunity was documented."),
        "automation_benefit": (automation_benefit, "The operator recorded a concrete potential benefit from automation."),
        "cost_saving_potential": (cost_saving_potential, "The operator recorded a plausible cost-saving opportunity; actual savings are not verified."),
    }

    factors: list[dict[str, Any]] = []
    reasons: list[str] = []
    total = 0
    for key, label in FACTOR_LABELS.items():
        signal, explanation = observed[key]
        status = _evidence_status(signal)
        if key == "category_match" and signal is False:
            status = "not_matched"
        points = weights[key] if signal is True else 0
        total += points
        factor = {
            "key": key,
            "label": label,
            "status": status,
            "points_awarded": points,
            "points_available": weights[key],
            "explanation": explanation,
        }
        if key == "business_size_evidence" and signal is True:
            factor["evidence"] = size_indicator
        if key == "specific_opportunity" and signal is True:
            factor["evidence"] = specific_opportunity
        if key in {"automation_benefit", "cost_saving_potential"} and signal is True and specific_opportunity:
            factor["evidence"] = specific_opportunity
        factors.append(factor)
        if signal is True and points > 0:
            reasons.append(f"{label} (+{points / 10:.1f} on the 1–10 scale).")

    score = min(100, total)
    if not reasons:
        level = "Insufficient evidence"
        reasons = ["No positive scoring signals are recorded yet. Missing fields do not reduce the score."]
    elif score >= 70:
        level = "High priority"
    elif score >= 40:
        level = "Potential fit"
    elif score >= 15:
        level = "Early signal"
    else:
        level = "Needs review"

    return {
        "score": score,
        "qualification_level": level,
        "reasons": reasons,
        "factors": factors,
        "potential_opportunities": list(rules["potential_opportunities"]),
        "rules_snapshot": deepcopy(rules),
        "score_note": "Priority indicator on a 1–10 scale from recorded positive evidence; business maturity is evidence-based and cost savings are potential, not verified. Missing fields never reduce the score.",
    }
