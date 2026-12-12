"""Bounded OpenStreetMap Overpass discovery with a local cache and request gate."""
from __future__ import annotations

import hashlib
import ipaddress
import json
import logging
import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from sqlalchemy import select
from sqlalchemy.orm import Session

from configuration_api import Selection, _resolve_selection, _workspace
from crm_services import discover_or_merge_lead, find_existing_lead
from models import DataSource, DiscoveryProviderState, DiscoveryQueryCache, LeadSource, ScrapingJob


logger = logging.getLogger(__name__)
_provider_lock = threading.RLock()
_PROVIDER_KEY = "overpass"
_OVERPASS_ENDPOINT = os.getenv(
    "OVERPASS_API_URL", "http://127.0.0.1:12345/api/interpreter"
).strip()


def _read_int_setting(name: str, default: int, minimum: int, maximum: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        logger.warning("Invalid %s setting; using its safe default.", name)
        return default
    return min(maximum, max(minimum, value))


def _read_interval() -> float:
    try:
        value = float(os.getenv("OVERPASS_MIN_INTERVAL_SECONDS", "30"))
    except ValueError:
        logger.warning("Invalid OVERPASS_MIN_INTERVAL_SECONDS; using 30 seconds.")
        return 30.0
    # A local override may slow requests further but cannot accidentally turn
    # the public endpoint into a high-frequency bulk client.
    return max(30.0, min(86_400.0, value))


_OVERPASS_TIMEOUT_SECONDS = _read_int_setting("OVERPASS_TIMEOUT_SECONDS", 30, 5, 60)
_OVERPASS_MIN_INTERVAL_SECONDS = _read_interval()
_CACHE_TTL_SECONDS = _read_int_setting("DISCOVERY_CACHE_TTL_SECONDS", 86_400, 60, 31_536_000)
_MAX_RESULTS = 200
_MAX_TERMS = 8


class DiscoveryConfigurationError(ValueError):
    pass


class ProviderUnavailable(RuntimeError):
    pass


class ProviderRateLimited(RuntimeError):
    def __init__(self, retry_after_seconds: float):
        self.retry_after_seconds = retry_after_seconds
        super().__init__(f"Overpass is rate-limited locally. Try again in about {retry_after_seconds:.0f} seconds.")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _is_loopback_endpoint(endpoint: str) -> bool:
    try:
        parsed = urlsplit(endpoint)
        hostname = parsed.hostname or ""
        if parsed.scheme not in {"http", "https"} or not hostname:
            return False
        if hostname.lower() == "localhost":
            return True
        return ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        return False


def _ql_quote(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ").replace("\r", " ")


def build_overpass_query(area_ids: int | list[int], tag_filters: list[dict[str, str]], terms: list[str], max_results: int) -> str:
    if not 1 <= max_results <= _MAX_RESULTS:
        raise DiscoveryConfigurationError(f"Maximum results must be between 1 and {_MAX_RESULTS}.")
    if len(terms) > _MAX_TERMS:
        raise DiscoveryConfigurationError(f"Choose no more than {_MAX_TERMS} search terms for one request.")
    normalized_area_ids = list(dict.fromkeys([area_ids] if isinstance(area_ids, int) else area_ids))
    if not normalized_area_ids or len(normalized_area_ids) > 20 or any(area_id <= 0 for area_id in normalized_area_ids):
        raise DiscoveryConfigurationError("Configure between one and 20 valid Overpass area IDs for this location.")
    clauses: list[str] = []
    for area_id in normalized_area_ids:
        for item in tag_filters[:30]:
            key = str(item.get("key", "")).strip()
            value = str(item.get("value", "")).strip()
            if re.fullmatch(r"[A-Za-z0-9:_-]{1,64}", key) and value and len(value) <= 120:
                # Keep named businesses even if OSM has no phone/email tags;
                # the CRM can still store these for manual contact research.
                clauses.append(f'nwr["{key}"="{_ql_quote(value)}"]["name"](area:{area_id});')
        for term in terms:
            clean = term.strip()
            if clean:
                clauses.append(f'nwr["name"~"{_ql_quote(re.escape(clean))}",i](area:{area_id});')
    if not clauses:
        raise DiscoveryConfigurationError(
            "This niche has no OpenStreetMap tag mapping and no search keyword. Add an OSM tag filter or choose a keyword."
        )
    # Query clauses are capped and the output statement itself enforces the
    # requested count. The engine never tiles or scans a wider area.
    return f"[out:json][timeout:{_OVERPASS_TIMEOUT_SECONDS}];\n(\n  " + "\n  ".join(clauses) + f"\n);\nout center tags qt {max_results};"


def _fetch_overpass(query: str) -> list[dict[str, Any]]:
    parsed_endpoint = urlsplit(_OVERPASS_ENDPOINT)
    hostname = parsed_endpoint.hostname or ""
    local_http = parsed_endpoint.scheme == "http" and _is_loopback_endpoint(_OVERPASS_ENDPOINT)
    secure_remote = parsed_endpoint.scheme == "https" and bool(hostname)
    if not (secure_remote or local_http) or parsed_endpoint.username or parsed_endpoint.password:
        raise ProviderUnavailable(
            "Use an HTTPS Overpass endpoint, or HTTP on localhost for the local India service."
        )
    body = urlencode({"data": query}).encode("utf-8")
    request = Request(
        _OVERPASS_ENDPOINT,
        data=body,
        headers={
            "Content-Type": "application/x-www-form-urlencoded; charset=utf-8",
            "User-Agent": "BusinessAutomationLabsCRM/0.1 (local OSM discovery client)",
            "Accept": "application/json",
        },
        method="POST",
    )
    for attempt in range(2):
        try:
            with urlopen(request, timeout=_OVERPASS_TIMEOUT_SECONDS) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if payload.get("remark"):
                raise ProviderUnavailable(f"Overpass could not complete this query: {str(payload['remark'])[:300]}")
            elements = payload.get("elements")
            if not isinstance(elements, list):
                raise ProviderUnavailable("Overpass returned an unexpected response format.")
            return [item for item in elements if isinstance(item, dict)]
        except HTTPError as exc:
            try:
                response_detail = exc.read(2048).decode("utf-8", "replace").lower()
            except OSError:
                response_detail = ""
            if exc.code == 429:
                raise ProviderUnavailable("Overpass returned HTTP 429. Wait before trying again.") from exc
            if attempt == 0 and exc.code in {502, 503, 504}:
                time.sleep(_OVERPASS_MIN_INTERVAL_SECONDS)
                continue
            if exc.code in {502, 503, 504} and (
                "at capacity" in response_detail or "query workers are busy" in response_detail
            ):
                raise ProviderUnavailable(
                    "The configured Overpass server is at capacity. No leads were imported; wait before trying again."
                ) from exc
            raise ProviderUnavailable(f"Overpass returned HTTP {exc.code}.") from exc
        except (TimeoutError, URLError) as exc:
            reason = getattr(exc, "reason", None)
            if local_http and isinstance(reason, ConnectionRefusedError):
                raise ProviderUnavailable(
                    "The local India discovery service is not running. Start it with backend/overpass/start-india.ps1."
                ) from exc
            if attempt == 0:
                time.sleep(_OVERPASS_MIN_INTERVAL_SECONDS)
                continue
            raise ProviderUnavailable("Overpass did not respond before the timeout. Retry later.") from exc
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProviderUnavailable("Overpass returned data that could not be read.") from exc
    raise ProviderUnavailable("Overpass could not complete this request.")


def _check_and_mark_request(db: Session) -> None:
    # The local lock prevents simultaneous requests from this process; the
    # persisted timestamp also carries the delay across ordinary restarts.
    # The public-endpoint delay is not needed for a loopback Overpass instance.
    if _is_loopback_endpoint(_OVERPASS_ENDPOINT):
        return
    with _provider_lock:
        now = _now()
        state = db.get(DiscoveryProviderState, _PROVIDER_KEY)
        if state and state.last_request_at:
            elapsed = (now - state.last_request_at).total_seconds()
            remaining = _OVERPASS_MIN_INTERVAL_SECONDS - elapsed
            if remaining > 0:
                raise ProviderRateLimited(remaining)
        if state is None:
            state = DiscoveryProviderState(provider_key=_PROVIDER_KEY, last_request_at=now)
            db.add(state)
        else:
            state.last_request_at = now
        db.commit()


def _addr(tags: dict[str, Any]) -> str | None:
    if tags.get("addr:full"):
        return str(tags["addr:full"]).strip()[:1000]
    parts = [
        " ".join(part for part in (tags.get("addr:housenumber"), tags.get("addr:street")) if part),
        tags.get("addr:suburb") or tags.get("addr:district"),
        tags.get("addr:postcode"),
    ]
    value = ", ".join(str(part).strip() for part in parts if part and str(part).strip())
    return value[:1000] or None


def _first_tag(tags: dict[str, Any], *keys: str) -> str | None:
    for key in keys:
        value = tags.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:500]
    return None


def _element_values(element: dict[str, Any]) -> dict[str, Any]:
    kind = str(element.get("type", ""))
    osm_id = element.get("id")
    tags = element.get("tags") if isinstance(element.get("tags"), dict) else {}
    name = _first_tag(tags, "name", "official_name", "short_name")
    if not kind or not isinstance(osm_id, int) or not name:
        raise ValueError("OSM record is missing a supported object ID or business name.")
    location = element.get("center") if isinstance(element.get("center"), dict) else element
    lat = location.get("lat") if isinstance(location, dict) else None
    lon = location.get("lon") if isinstance(location, dict) else None
    lat = float(lat) if lat is not None else None
    lon = float(lon) if lon is not None else None
    return {
        "business_name": name[:255],
        "business_category": _first_tag(tags, "amenity", "shop", "office", "healthcare", "leisure", "tourism", "craft"),
        "address": _addr(tags),
        "latitude": lat,
        "longitude": lon,
        "website": _first_tag(tags, "contact:website", "website", "url"),
        "public_phone": _first_tag(tags, "contact:phone", "phone", "contact:telephone", "telephone", "contact:mobile", "mobile"),
        "public_email": _first_tag(tags, "contact:email", "email"),
        "source_url": f"https://www.openstreetmap.org/{kind}/{osm_id}",
        "source_record_id": f"{kind}/{osm_id}",
    }


def _job_payload(job: ScrapingJob, data_source: DataSource | None = None) -> dict[str, Any]:
    try:
        summary = json.loads(job.result_summary or "{}")
    except (TypeError, json.JSONDecodeError):
        summary = {}
    contactless_skipped = summary.get("contactless_skipped", 0) if isinstance(summary, dict) else 0
    contactless_found = summary.get("contactless_found") if isinstance(summary, dict) else None
    return {
        "id": job.id,
        "status": job.status,
        "source": data_source.name if data_source else (job.data_source.name if job.data_source else "Unknown"),
        "discovered_count": job.discovered_count,
        "duplicates_skipped": job.duplicates_skipped,
        "records_imported": job.records_imported,
        "failed_records": job.failed_records,
        "contactless_skipped": contactless_skipped if isinstance(contactless_skipped, int) else 0,
        "contactless_found": contactless_found if isinstance(contactless_found, int) else None,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "error_message": job.error_message,
        "was_cached": job.was_cached,
        "max_results": job.max_results,
        "result_summary": job.result_summary,
    }


def _fail_job(db: Session, job: ScrapingJob, message: str) -> dict[str, Any]:
    job.status = "failed"
    job.error_message = message[:1000]
    job.finished_at = _now()
    job.result_summary = json.dumps({"error": job.error_message}, ensure_ascii=False)
    db.commit()
    db.refresh(job)
    return _job_payload(job)


def run_osm_discovery(db: Session, payload: Any) -> dict[str, Any]:
    resolved = _resolve_selection(db, Selection(
        country_id=payload.country_id,
        niche_id=payload.niche_id,
        region_id=payload.region_id,
        city_id=payload.city_id,
        selected_terms=payload.selected_terms,
        custom_keyword=payload.custom_keyword,
    ))
    city, region, country, niche = resolved["city"], resolved["region"], resolved["country"], resolved["niche"]
    def configured_areas(location: Any | None) -> list[int]:
        if location is None:
            return []
        area_ids = list(dict.fromkeys(location.overpass_area_ids or []))
        if area_ids:
            return area_ids
        return [location.overpass_area_id] if location.overpass_area_id else []

    area_ids = configured_areas(city) or configured_areas(region) or configured_areas(country)
    if not area_ids:
        raise DiscoveryConfigurationError(
            "No OpenStreetMap area ID is configured for this selection. Add one or more of the city's, region's, or country's Overpass area IDs in Search setup → Countries & locations."
        )
    max_results_limit = 25 if city is None and region is None else _MAX_RESULTS
    if not 1 <= payload.max_results <= max_results_limit:
        raise DiscoveryConfigurationError(f"Maximum results must be between 1 and {max_results_limit} for this geographic scope.")
    search_terms = list(payload.selected_terms)
    if payload.custom_keyword:
        search_terms.append(payload.custom_keyword)
    if len(search_terms) > _MAX_TERMS:
        raise DiscoveryConfigurationError(f"Choose no more than {_MAX_TERMS} keywords for one request.")

    query_text = build_overpass_query(area_ids, niche.osm_tag_filters or [], search_terms, payload.max_results)
    query_hash = hashlib.sha256(query_text.encode("utf-8")).hexdigest()
    org = _workspace(db)
    source = db.scalar(select(DataSource).where(DataSource.name == "OpenStreetMap Overpass"))
    if source is None:
        raise DiscoveryConfigurationError("The discovery source has not been initialized. Run database migrations.")
    snapshot = {
        "country": {"id": country.id, "name": country.name, "code": country.code},
        "region": {"id": region.id, "name": region.name} if region else None,
        "city": {"id": city.id, "name": city.name} if city else None,
        "niche": {"id": niche.id, "name": niche.name, "slug": niche.slug},
        "osm_tag_filters": niche.osm_tag_filters or [],
        "selected_terms": search_terms,
        "area_ids": area_ids,
    }
    job = ScrapingJob(
        organization_id=org.id,
        data_source_id=source.id,
        status="running",
        started_at=_now(),
        query_text=query_text,
        query_hash=query_hash,
        request_snapshot=snapshot,
        max_results=payload.max_results,
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    cache = db.get(DiscoveryQueryCache, query_hash)
    now = _now()
    elements: list[dict[str, Any]]
    cached = bool(cache and cache.expires_at > now)
    if cached:
        elements = cache.results
    else:
        try:
            with _provider_lock:
                _check_and_mark_request(db)
                elements = _fetch_overpass(query_text)
        except (ProviderUnavailable, ProviderRateLimited) as exc:
            return _fail_job(db, job, str(exc))
        except Exception:
            logger.exception("Unexpected local Overpass discovery failure")
            return _fail_job(db, job, "The discovery request failed unexpectedly. Check the local API log and retry later.")
        expires_at = now + timedelta(seconds=_CACHE_TTL_SECONDS)
        if cache is None:
            cache = DiscoveryQueryCache(
                query_hash=query_hash, query_text=query_text, results=elements,
                fetched_at=now, expires_at=expires_at,
            )
            db.add(cache)
        else:
            cache.query_text = query_text
            cache.results = elements
            cache.fetched_at = now
            cache.expires_at = expires_at
        db.commit()

    job.was_cached = cached
    imported = duplicates = failed = contactless_found = discovered = 0
    for element in elements:
        try:
            values = _element_values(element)
            if values["latitude"] is not None and not -90 <= values["latitude"] <= 90:
                raise ValueError("Latitude is outside its allowed range.")
            if values["longitude"] is not None and not -180 <= values["longitude"] <= 180:
                raise ValueError("Longitude is outside its allowed range.")
        except (ValueError, TypeError, OverflowError):
            failed += 1
            continue

        discovered += 1
        if not (values["public_phone"] or values["public_email"]):
            contactless_found += 1

        repeated_osm_id = db.scalar(select(LeadSource.id).where(
            LeadSource.data_source_id == source.id,
            LeadSource.source_record_id == values["source_record_id"],
        )) is not None
        existing = find_existing_lead(
            db,
            organization_id=org.id,
            business_name=values["business_name"],
            country_id=country.id,
            region_id=region.id if region else None,
            city_id=city.id if city else None,
            website=values["website"],
            phone=values["public_phone"],
            email=values["public_email"],
        )
        try:
            with db.begin_nested():
                discover_or_merge_lead(
                    db,
                    organization_id=org.id,
                    niche_id=niche.id,
                    country_id=country.id,
                    business_name=values["business_name"],
                    region_id=region.id if region else None,
                    city_id=city.id if city else None,
                    business_category=values["business_category"] or niche.name,
                    address=values["address"],
                    latitude=values["latitude"],
                    longitude=values["longitude"],
                    website=values["website"],
                    public_phone=values["public_phone"],
                    public_email=values["public_email"],
                    source_url=values["source_url"],
                    source_name="OpenStreetMap",
                    source_record_id=values["source_record_id"],
                    data_source_id=source.id,
                )
            if repeated_osm_id or existing is not None:
                duplicates += 1
            else:
                imported += 1
        except Exception:
            logger.exception("Unable to store one OSM result in the CRM")
            failed += 1

    job.discovered_count = discovered
    job.duplicates_skipped = duplicates
    job.records_imported = imported
    job.failed_records = failed
    job.status = "completed_with_errors" if failed else "completed"
    job.finished_at = _now()
    job.result_summary = json.dumps({
        "message": "OpenStreetMap result counts vary by coverage and query; no fixed result count is guaranteed.",
        "contactless_found": contactless_found,
        "osm_attribution": "© OpenStreetMap contributors · ODbL",
    }, ensure_ascii=False)
    db.commit()
    db.refresh(job)
    return _job_payload(job)
