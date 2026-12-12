"""HTTP API for bounded OSM discovery and user-controlled CSV lead imports."""
from __future__ import annotations

import csv
import io
import json
import logging
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from configuration_api import Schema, Selection, _resolve_selection, _workspace
from crm_services import discover_or_merge_lead, find_existing_lead
from access_control import manager_required
from database import get_db
from discovery_engine import (
    DiscoveryConfigurationError,
    _job_payload,
    run_osm_discovery,
)
from models import City, Country, DataSource, Region, ScrapingJob
from normalization import make_dedupe_key


router = APIRouter(prefix="/api/v1/discovery", tags=["discovery"])
logger = logging.getLogger(__name__)
_CSV_MAX_BYTES = 5_000_000
_CSV_MAX_ROWS = 2_000
_MAPPING_FIELDS = {
    "business_name", "business_category", "address", "website", "phone", "email",
    "city", "region", "latitude", "longitude", "source_url",
}


class OSMDiscoveryRequest(Schema):
    country_id: int = Field(gt=0)
    niche_id: int = Field(gt=0)
    region_id: int | None = Field(default=None, gt=0)
    city_id: int | None = Field(default=None, gt=0)
    selected_terms: list[str] = Field(default_factory=list, max_length=8)
    custom_keyword: str | None = Field(default=None, max_length=120)
    max_results: int = Field(default=25, ge=1, le=200)

    @field_validator("selected_terms")
    @classmethod
    def clean_terms(cls, values: list[str]) -> list[str]:
        return list(dict.fromkeys(value.strip()[:120] for value in values if value.strip()))


class CsvBase(Schema):
    csv_text: str = Field(min_length=1, max_length=_CSV_MAX_BYTES)

    @field_validator("csv_text")
    @classmethod
    def limit_csv_size(cls, value: str) -> str:
        if len(value.encode("utf-8")) > _CSV_MAX_BYTES:
            raise ValueError("CSV files must be 5 MB or smaller.")
        return value


class CsvInspectRequest(CsvBase):
    pass


class CsvSelection(Schema):
    country_id: int = Field(gt=0)
    niche_id: int = Field(gt=0)
    region_id: int | None = Field(default=None, gt=0)
    city_id: int | None = Field(default=None, gt=0)


class CsvPreviewRequest(CsvBase, CsvSelection):
    mapping: dict[str, str] = Field(default_factory=dict)

    @field_validator("mapping")
    @classmethod
    def validate_mapping(cls, value: dict[str, str]) -> dict[str, str]:
        result: dict[str, str] = {}
        for key, column in value.items():
            if key not in _MAPPING_FIELDS:
                raise ValueError(f"Unsupported CSV field: {key}.")
            column = column.strip()
            if column:
                result[key] = column
        if len(set(result.values())) != len(result):
            raise ValueError("Map each CSV column to no more than one CRM field.")
        return result


class CsvImportRequest(CsvPreviewRequest):
    pass


def _parse_csv(csv_text: str) -> tuple[list[str], list[tuple[int, dict[str, str]]]]:
    try:
        reader = csv.DictReader(io.StringIO(csv_text, newline=""))
        if not reader.fieldnames:
            raise HTTPException(status_code=422, detail="The CSV needs a header row.")
        headers = [str(item or "").strip() for item in reader.fieldnames]
        if any(not item for item in headers):
            raise HTTPException(status_code=422, detail="Every CSV column needs a header.")
        if len({item.casefold() for item in headers}) != len(headers):
            raise HTTPException(status_code=422, detail="CSV column names must be unique, ignoring case.")
        rows: list[tuple[int, dict[str, str]]] = []
        for line_number, original in enumerate(reader, start=2):
            if len(rows) >= _CSV_MAX_ROWS:
                raise HTTPException(status_code=413, detail=f"CSV files are limited to {_CSV_MAX_ROWS} data rows per import.")
            if None in original:
                rows.append((line_number, {"__row_error__": "This row has more values than the header."}))
                continue
            row = {
                headers[index]: str(original.get(source_header) or "").strip()
                for index, source_header in enumerate(reader.fieldnames)
            }
            if any(row.values()):
                rows.append((line_number, row))
        return headers, rows
    except csv.Error as exc:
        raise HTTPException(status_code=422, detail=f"Could not parse CSV: {exc}") from exc


def _headers_row_data(headers: list[str], rows: list[tuple[int, dict[str, str]]]) -> list[dict[str, Any]]:
    return [{"row_number": line, **row} for line, row in rows[:8]]


def _resolve_csv_selection(db: Session, payload: CsvSelection) -> dict[str, Any]:
    return _resolve_selection(db, Selection(
        country_id=payload.country_id,
        niche_id=payload.niche_id,
        region_id=payload.region_id,
        city_id=payload.city_id,
        selected_terms=[],
        custom_keyword=None,
    ))


def _validate_source_url(value: str | None) -> str | None:
    if not value:
        return None
    candidate = value.strip()
    parsed = urlsplit(candidate)
    if parsed.scheme.casefold() not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Source URL must begin with http:// or https://.")
    if len(candidate) > 2000:
        raise ValueError("Source URL is longer than 2,000 characters.")
    return candidate


def _float_value(value: str, label: str, minimum: float, maximum: float) -> float | None:
    if not value:
        return None
    try:
        number = float(value)
    except ValueError as exc:
        raise ValueError(f"{label} must be a number.") from exc
    if not minimum <= number <= maximum:
        raise ValueError(f"{label} must be between {minimum:g} and {maximum:g}.")
    return number


def _resolve_row_geography(
    db: Session,
    row: dict[str, str],
    mapping: dict[str, str],
    selection: dict[str, Any],
) -> tuple[Region | None, City | None]:
    country: Country = selection["country"]
    region = selection["region"]
    city = selection["city"]
    row_region = row.get(mapping.get("region", ""), "").strip() if mapping.get("region") else ""
    row_city = row.get(mapping.get("city", ""), "").strip() if mapping.get("city") else ""
    if row_region:
        region = db.scalar(select(Region).where(
            Region.country_id == country.id,
            func.lower(Region.name) == row_region.casefold(),
            Region.is_active.is_(True),
        ))
        if region is None:
            raise ValueError(f"Region '{row_region}' is not an active location in the selected country.")
        city = None
    if row_city:
        statement = select(City).join(Region, City.region_id == Region.id).where(
            Region.country_id == country.id,
            func.lower(City.name) == row_city.casefold(),
            City.is_active.is_(True),
            Region.is_active.is_(True),
        )
        if region is not None:
            statement = statement.where(City.region_id == region.id)
        matches = db.scalars(statement.order_by(City.id).limit(2)).all()
        if len(matches) != 1:
            if not matches:
                raise ValueError(f"City '{row_city}' is not an active location in the selected country or region.")
            raise ValueError(f"City '{row_city}' appears in more than one region; map a region column.")
        city = matches[0]
        region = db.get(Region, city.region_id)
    return region, city


def _prepare_csv_rows(
    db: Session,
    payload: CsvPreviewRequest,
    headers: list[str],
    rows: list[tuple[int, dict[str, str]]],
) -> list[dict[str, Any]]:
    if not payload.mapping.get("business_name"):
        raise HTTPException(status_code=422, detail="Map a CSV column to Business name before previewing or importing.")
    known = {header.casefold(): header for header in headers}
    for field, column in payload.mapping.items():
        if column.casefold() not in known:
            raise HTTPException(status_code=422, detail=f"The selected column for {field.replace('_', ' ')} is not in this CSV.")
        payload.mapping[field] = known[column.casefold()]
    selection = _resolve_csv_selection(db, payload)
    country: Country = selection["country"]
    niche = selection["niche"]
    prepared: list[dict[str, Any]] = []
    seen: set[str] = set()
    for line, row in rows:
        if row.get("__row_error__"):
            prepared.append({"row_number": line, "values": {}, "error": row["__row_error__"], "duplicate": False})
            continue
        try:
            name = row.get(payload.mapping["business_name"], "").strip()
            if not name:
                raise ValueError("Business name is required.")
            if len(name) > 255:
                raise ValueError("Business name must be 255 characters or fewer.")
            region, city = _resolve_row_geography(db, row, payload.mapping, selection)
            values: dict[str, Any] = {
                "business_name": name,
                "business_category": row.get(payload.mapping.get("business_category", ""), "").strip() or niche.name,
                "address": row.get(payload.mapping.get("address", ""), "").strip() or None,
                "website": row.get(payload.mapping.get("website", ""), "").strip() or None,
                "public_phone": row.get(payload.mapping.get("phone", ""), "").strip() or None,
                "public_email": row.get(payload.mapping.get("email", ""), "").strip() or None,
                "source_url": _validate_source_url(row.get(payload.mapping.get("source_url", ""), "").strip() or None),
                "latitude": _float_value(row.get(payload.mapping.get("latitude", ""), "").strip(), "Latitude", -90, 90),
                "longitude": _float_value(row.get(payload.mapping.get("longitude", ""), "").strip(), "Longitude", -180, 180),
                "country_id": country.id,
                "niche_id": niche.id,
                "region_id": region.id if region else None,
                "city_id": city.id if city else None,
            }
            if values["business_category"] and len(values["business_category"]) > 160:
                raise ValueError("Business category must be 160 characters or fewer.")
            if values["website"] and len(values["website"]) > 512:
                raise ValueError("Website must be 512 characters or fewer.")
            if values["public_email"] and len(values["public_email"]) > 320:
                raise ValueError("Email must be 320 characters or fewer.")
            if values["public_phone"] and len(values["public_phone"]) > 80:
                raise ValueError("Phone must be 80 characters or fewer.")
            if values["address"] and len(values["address"]) > 4000:
                raise ValueError("Address must be 4,000 characters or fewer.")
            key = make_dedupe_key(
                name, country.id, values["region_id"], values["city_id"],
                values["website"], values["public_phone"], values["public_email"],
            )
            contactable = bool(values["public_phone"] or values["public_email"])
            duplicate = key in seen if contactable else False
            if contactable:
                seen.add(key)
            if contactable and not duplicate:
                duplicate = find_existing_lead(
                    db,
                    organization_id=_workspace(db).id,
                    business_name=name,
                    country_id=country.id,
                    region_id=values["region_id"],
                    city_id=values["city_id"],
                    website=values["website"],
                    phone=values["public_phone"],
                    email=values["public_email"],
                ) is not None
            prepared.append({"row_number": line, "values": values, "error": None, "duplicate": bool(duplicate), "contactable": contactable})
        except (ValueError, TypeError) as exc:
            prepared.append({"row_number": line, "values": {}, "error": str(exc), "duplicate": False})
    return prepared


def _csv_preview_payload(headers: list[str], rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "headers": headers,
        "total_rows": len(rows),
        "valid_rows": sum(1 for item in rows if item["error"] is None and item.get("contactable", False)),
        "contactable_rows": sum(1 for item in rows if item["error"] is None and item.get("contactable", False)),
        "non_contactable_rows": sum(1 for item in rows if item["error"] is None and not item.get("contactable", False)),
        "duplicate_rows": sum(1 for item in rows if item["error"] is None and item.get("contactable", False) and item["duplicate"]),
        "failed_rows": sum(1 for item in rows if item["error"] is not None),
        "row_errors": [
            {"row_number": item["row_number"], "error": item["error"]}
            for item in rows if item["error"] is not None
        ][:500],
        "preview_rows": [
            {
                "row_number": item["row_number"],
                "business_name": item["values"].get("business_name", ""),
                "city": item["values"].get("city_id"),
                "duplicate": item["duplicate"],
                "has_public_phone": bool(item["values"].get("public_phone")),
                "has_public_email": bool(item["values"].get("public_email")),
                "skipped_reason": "No public phone or email" if item["error"] is None and not item.get("contactable", False) else None,
                "error": item["error"],
            }
            for item in rows[:20]
        ],
    }


@router.get("/jobs")
def list_discovery_jobs(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    organization = _workspace(db)
    jobs = db.scalars(
        select(ScrapingJob)
        .where(ScrapingJob.organization_id == organization.id)
        .order_by(ScrapingJob.created_at.desc(), ScrapingJob.id.desc())
        .limit(50)
    ).all()
    return [_job_payload(job) for job in jobs]


@router.post("/osm/jobs", status_code=201, dependencies=[Depends(manager_required)])
def create_osm_job(payload: OSMDiscoveryRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        return run_osm_discovery(db, payload)
    except DiscoveryConfigurationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/csv/inspect", dependencies=[Depends(manager_required)])
def inspect_csv(payload: CsvInspectRequest) -> dict[str, Any]:
    headers, rows = _parse_csv(payload.csv_text)
    return {"headers": headers, "total_rows": len(rows), "sample_rows": _headers_row_data(headers, rows)}


@router.post("/csv/preview", dependencies=[Depends(manager_required)])
def preview_csv(payload: CsvPreviewRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    headers, rows = _parse_csv(payload.csv_text)
    prepared = _prepare_csv_rows(db, payload, headers, rows)
    return _csv_preview_payload(headers, prepared)


@router.post("/csv/import", status_code=201, dependencies=[Depends(manager_required)])
def import_csv(payload: CsvImportRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    headers, rows = _parse_csv(payload.csv_text)
    prepared = _prepare_csv_rows(db, payload, headers, rows)
    organization = _workspace(db)
    data_source = db.scalar(select(DataSource).where(DataSource.name == "CSV Import"))
    if data_source is None:
        raise HTTPException(status_code=503, detail="CSV import has not been initialized. Run database migrations.")
    job = ScrapingJob(
        organization_id=organization.id,
        data_source_id=data_source.id,
        status="running",
        started_at=datetime.now(timezone.utc),
        request_snapshot={
            "country_id": payload.country_id,
            "niche_id": payload.niche_id,
            "region_id": payload.region_id,
            "city_id": payload.city_id,
            "column_mapping": payload.mapping,
        },
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    failed = duplicates = imported = discovered = contactless_skipped = 0
    errors: list[dict[str, Any]] = []
    for item in prepared:
        if item["error"]:
            failed += 1
            errors.append({"row_number": item["row_number"], "error": item["error"]})
            continue
        values = item["values"]
        if not item.get("contactable", False):
            contactless_skipped += 1
            continue
        discovered += 1
        existing = find_existing_lead(
            db,
            organization_id=organization.id,
            business_name=values["business_name"],
            country_id=values["country_id"],
            region_id=values["region_id"],
            city_id=values["city_id"],
            website=values["website"],
            phone=values["public_phone"],
            email=values["public_email"],
        )
        try:
            with db.begin_nested():
                discover_or_merge_lead(
                    db,
                    organization_id=organization.id,
                    niche_id=values["niche_id"],
                    country_id=values["country_id"],
                    business_name=values["business_name"],
                    region_id=values["region_id"],
                    city_id=values["city_id"],
                    business_category=values["business_category"],
                    address=values["address"],
                    latitude=values["latitude"],
                    longitude=values["longitude"],
                    website=values["website"],
                    public_phone=values["public_phone"],
                    public_email=values["public_email"],
                    source_url=values["source_url"],
                    source_name="CSV Import",
                    data_source_id=data_source.id,
                )
            if existing is not None or item["duplicate"]:
                duplicates += 1
            else:
                imported += 1
        except Exception as exc:
            logger.exception("Unable to import CSV row %s", item["row_number"])
            failed += 1
            errors.append({"row_number": item["row_number"], "error": "Could not save this row. Correct its fields and retry."})

    job.discovered_count = discovered
    job.duplicates_skipped = duplicates
    job.records_imported = imported
    job.failed_records = failed
    job.status = "completed_with_errors" if failed else "completed"
    job.finished_at = datetime.now(timezone.utc)
    summary = _csv_preview_payload(headers, prepared)
    summary["contactless_skipped"] = contactless_skipped
    summary["row_errors"] = errors[:500]
    job.result_summary = json.dumps(summary, ensure_ascii=False)
    job.error_message = f"{failed} CSV row(s) failed validation or storage." if failed else None
    db.commit()
    db.refresh(job)
    return {"job": _job_payload(job, data_source), "row_errors": errors[:500]}
