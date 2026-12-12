"""Editable, provider-neutral niche, country, and search configuration APIs."""
from __future__ import annotations

import re
import unicodedata
from copy import deepcopy
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from database import get_db
from lead_scoring import normalize_scoring_rules
from models import (
    CampaignNiche,
    City,
    Country,
    Lead,
    LeadNiche,
    OrganizationNiche,
    Region,
    SearchConfiguration,
    ScrapingJob,
    Niche,
)
from access_control import manager_required
from workspace import WORKSPACE_SLUG, _workspace


router = APIRouter(prefix="/api/v1", tags=["configuration"])


def _clean_list(values: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for raw in values:
        value = raw.strip()
        key = value.casefold()
        if value and key not in seen:
            result.append(value)
            seen.add(key)
    return result


def _slugify(value: str) -> str:
    ascii_value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_value.lower()).strip("-")
    if not slug:
        raise ValueError("A name must contain at least one letter or number.")
    return slug[:100]


class Schema(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class NicheCreate(Schema):
    name: str = Field(min_length=1, max_length=100)
    slug: str | None = Field(default=None, max_length=100)
    description: str | None = Field(default=None, max_length=2000)
    search_keywords: list[str] = Field(default_factory=list, max_length=100)
    alternative_terms: list[str] = Field(default_factory=list, max_length=100)
    business_categories: list[str] = Field(default_factory=list, max_length=100)
    osm_tag_filters: list[dict[str, str]] = Field(default_factory=list, max_length=30)
    qualification_criteria: dict[str, Any] = Field(default_factory=dict)
    scoring_rules: dict[str, Any] = Field(default_factory=dict)
    custom_fields: list[dict[str, Any]] = Field(default_factory=list, max_length=50)
    is_active: bool = True

    @field_validator("scoring_rules")
    @classmethod
    def validate_scoring_rules(cls, value: dict[str, Any]) -> dict[str, Any]:
        normalize_scoring_rules(value, "other-businesses", validate_total=False)
        return value

    @field_validator("search_keywords", "alternative_terms", "business_categories")
    @classmethod
    def normalize_text_lists(cls, value: list[str]) -> list[str]:
        if any(len(item) > 160 for item in value):
            raise ValueError("Each list item must be 160 characters or fewer.")
        return _clean_list(value)

    @field_validator("osm_tag_filters")
    @classmethod
    def validate_osm_tags(cls, value: list[dict[str, str]]) -> list[dict[str, str]]:
        normalized: list[dict[str, str]] = []
        seen: set[tuple[str, str]] = set()
        for item in value:
            key = item.get("key", "").strip()
            tag_value = item.get("value", "").strip()
            if not re.fullmatch(r"[A-Za-z0-9:_-]{1,64}", key) or not tag_value or len(tag_value) > 120:
                raise ValueError("Each OSM tag filter needs a valid key and a value of 1 to 120 characters.")
            pair = (key, tag_value)
            if pair not in seen:
                normalized.append({"key": key, "value": tag_value})
                seen.add(pair)
        return normalized

    @field_validator("custom_fields")
    @classmethod
    def validate_custom_fields(cls, value: list[dict[str, Any]]) -> list[dict[str, Any]]:
        for field in value:
            name = field.get("name")
            if not isinstance(name, str) or not name.strip():
                raise ValueError("Each custom lead field needs a non-empty name.")
            field["name"] = name.strip()[:100]
        return value

    def resolved_slug(self) -> str:
        return _slugify(self.slug or self.name)


class NicheUpdate(Schema):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    slug: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=2000)
    search_keywords: list[str] | None = Field(default=None, max_length=100)
    alternative_terms: list[str] | None = Field(default=None, max_length=100)
    business_categories: list[str] | None = Field(default=None, max_length=100)
    osm_tag_filters: list[dict[str, str]] | None = Field(default=None, max_length=30)
    qualification_criteria: dict[str, Any] | None = None
    scoring_rules: dict[str, Any] | None = None
    custom_fields: list[dict[str, Any]] | None = Field(default=None, max_length=50)
    is_active: bool | None = None

    @field_validator("scoring_rules")
    @classmethod
    def validate_scoring_rules(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is not None:
            normalize_scoring_rules(value, "other-businesses", validate_total=False)
        return value

    @field_validator("search_keywords", "alternative_terms", "business_categories")
    @classmethod
    def normalize_optional_text_lists(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return value
        if any(len(item) > 160 for item in value):
            raise ValueError("Each list item must be 160 characters or fewer.")
        return _clean_list(value)

    @field_validator("custom_fields")
    @classmethod
    def validate_optional_custom_fields(cls, value: list[dict[str, Any]] | None) -> list[dict[str, Any]] | None:
        if value is None:
            return value
        return NicheCreate.validate_custom_fields(value)

    @field_validator("osm_tag_filters")
    @classmethod
    def validate_optional_osm_tags(cls, value: list[dict[str, str]] | None) -> list[dict[str, str]] | None:
        if value is None:
            return None
        return NicheCreate.validate_osm_tags(value)


class CountryCreate(Schema):
    name: str = Field(min_length=1, max_length=100)
    code: str = Field(min_length=2, max_length=3)
    default_language: str = Field(default="en", min_length=2, max_length=35)
    search_configuration: dict[str, Any] = Field(default_factory=dict)
    overpass_area_id: int | None = Field(default=None, gt=0, le=9_223_372_036_854_775_807)
    overpass_area_ids: list[Annotated[int, Field(gt=0, le=9_223_372_036_854_775_807)]] = Field(default_factory=list, max_length=20)
    is_active: bool = True

    @field_validator("overpass_area_ids")
    @classmethod
    def deduplicate_area_ids(cls, values: list[int]) -> list[int]:
        return list(dict.fromkeys(values))

    @field_validator("code")
    @classmethod
    def normalize_country_code(cls, value: str) -> str:
        value = value.strip().upper()
        if not re.fullmatch(r"[A-Z]{2,3}", value):
            raise ValueError("Country code must contain two or three letters.")
        return value

    @field_validator("default_language")
    @classmethod
    def validate_language_tag(cls, value: str) -> str:
        value = value.strip()
        if not re.fullmatch(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*", value):
            raise ValueError("Enter a language tag such as en, en-IN, or pt-BR.")
        return value


class CountryUpdate(Schema):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    code: str | None = Field(default=None, min_length=2, max_length=3)
    default_language: str | None = Field(default=None, min_length=2, max_length=35)
    search_configuration: dict[str, Any] | None = None
    overpass_area_id: int | None = Field(default=None, gt=0, le=9_223_372_036_854_775_807)
    overpass_area_ids: list[Annotated[int, Field(gt=0, le=9_223_372_036_854_775_807)]] | None = Field(default=None, max_length=20)
    is_active: bool | None = None

    @field_validator("overpass_area_ids")
    @classmethod
    def deduplicate_optional_area_ids(cls, values: list[int] | None) -> list[int] | None:
        return list(dict.fromkeys(values)) if values is not None else None

    @field_validator("code")
    @classmethod
    def normalize_optional_country_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return CountryCreate.normalize_country_code(value)

    @field_validator("default_language")
    @classmethod
    def validate_optional_language_tag(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return CountryCreate.validate_language_tag(value)


class RegionCreate(Schema):
    name: str = Field(min_length=1, max_length=100)
    region_type: str = Field(default="state_or_region", min_length=1, max_length=40)
    overpass_area_id: int | None = Field(default=None, gt=0, le=9_223_372_036_854_775_807)
    overpass_area_ids: list[Annotated[int, Field(gt=0, le=9_223_372_036_854_775_807)]] = Field(default_factory=list, max_length=20)
    is_active: bool = True

    @field_validator("overpass_area_ids")
    @classmethod
    def deduplicate_area_ids(cls, values: list[int]) -> list[int]:
        return list(dict.fromkeys(values))


class RegionUpdate(Schema):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    region_type: str | None = Field(default=None, min_length=1, max_length=40)
    overpass_area_id: int | None = Field(default=None, gt=0, le=9_223_372_036_854_775_807)
    overpass_area_ids: list[Annotated[int, Field(gt=0, le=9_223_372_036_854_775_807)]] | None = Field(default=None, max_length=20)
    is_active: bool | None = None

    @field_validator("overpass_area_ids")
    @classmethod
    def deduplicate_optional_area_ids(cls, values: list[int] | None) -> list[int] | None:
        return list(dict.fromkeys(values)) if values is not None else None


class CityCreate(Schema):
    name: str = Field(min_length=1, max_length=100)
    overpass_area_id: int | None = Field(default=None, gt=0, le=9_223_372_036_854_775_807)
    overpass_area_ids: list[Annotated[int, Field(gt=0, le=9_223_372_036_854_775_807)]] = Field(default_factory=list, max_length=20)
    is_active: bool = True

    @field_validator("overpass_area_ids")
    @classmethod
    def deduplicate_area_ids(cls, values: list[int]) -> list[int]:
        return list(dict.fromkeys(values))


class CityUpdate(Schema):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    overpass_area_id: int | None = Field(default=None, gt=0, le=9_223_372_036_854_775_807)
    overpass_area_ids: list[Annotated[int, Field(gt=0, le=9_223_372_036_854_775_807)]] | None = Field(default=None, max_length=20)
    is_active: bool | None = None

    @field_validator("overpass_area_ids")
    @classmethod
    def deduplicate_optional_area_ids(cls, values: list[int] | None) -> list[int] | None:
        return list(dict.fromkeys(values)) if values is not None else None


class Selection(Schema):
    country_id: int = Field(gt=0)
    niche_id: int = Field(gt=0)
    region_id: int | None = Field(default=None, gt=0)
    city_id: int | None = Field(default=None, gt=0)
    selected_terms: list[str] = Field(default_factory=list, max_length=50)
    custom_keyword: str | None = Field(default=None, max_length=160)

    @field_validator("selected_terms")
    @classmethod
    def clean_selected_terms(cls, value: list[str]) -> list[str]:
        return _clean_list(value)

    @field_validator("custom_keyword")
    @classmethod
    def clean_custom_keyword(cls, value: str | None) -> str | None:
        value = value.strip() if value else None
        return value or None


class SearchConfigurationCreate(Selection):
    name: str = Field(min_length=1, max_length=140)
    is_active: bool = True


class SearchConfigurationUpdate(SearchConfigurationCreate):
    pass


class ActiveUpdate(Schema):
    is_active: bool


def _commit(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="That change conflicts with existing CRM data or a duplicate configuration.",
        ) from exc


def _not_found(entity: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{entity} was not found.")


def _ensure_unique(
    db: Session,
    model: type[Any],
    field: Any,
    value: str,
    *,
    scope_field: Any | None = None,
    scope_value: int | None = None,
    exclude_id: int | None = None,
    label: str,
) -> None:
    statement = select(model.id).where(func.lower(field) == value.strip().lower())
    if scope_field is not None:
        statement = statement.where(scope_field == scope_value)
    if exclude_id is not None:
        statement = statement.where(model.id != exclude_id)
    if db.scalar(statement.limit(1)) is not None:
        raise HTTPException(status_code=409, detail=f"A {label} with that name already exists.")


def _niche_data(niche: Niche) -> dict[str, Any]:
    return {
        "id": niche.id,
        "name": niche.name,
        "slug": niche.slug,
        "description": niche.description,
        "search_keywords": niche.search_keywords or [],
        "alternative_terms": niche.alternative_terms or [],
        "business_categories": niche.business_categories or [],
        "osm_tag_filters": niche.osm_tag_filters or [],
        "qualification_criteria": niche.qualification_criteria or {},
        "scoring_rules": normalize_scoring_rules(niche.scoring_rules, niche.slug),
        "custom_fields": niche.custom_fields or [],
        "is_active": niche.is_active,
    }


def _city_data(city: City) -> dict[str, Any]:
    return {"id": city.id, "name": city.name, "overpass_area_id": city.overpass_area_id, "overpass_area_ids": city.overpass_area_ids or [], "is_active": city.is_active}


def _region_data(region: Region) -> dict[str, Any]:
    return {
        "id": region.id,
        "country_id": region.country_id,
        "name": region.name,
        "region_type": region.region_type,
        "overpass_area_id": region.overpass_area_id,
        "overpass_area_ids": region.overpass_area_ids or [],
        "is_active": region.is_active,
        "cities": [_city_data(city) for city in sorted(region.cities, key=lambda item: item.name.casefold())],
    }


def _country_data(country: Country) -> dict[str, Any]:
    return {
        "id": country.id,
        "name": country.name,
        "code": country.code,
        "default_language": country.default_language,
        "search_configuration": country.search_configuration or {},
        "overpass_area_id": country.overpass_area_id,
        "overpass_area_ids": country.overpass_area_ids or [],
        "is_active": country.is_active,
        "regions": [_region_data(region) for region in sorted(country.regions, key=lambda item: item.name.casefold())],
    }


def _search_data(config: SearchConfiguration) -> dict[str, Any]:
    return {
        "id": config.id,
        "name": config.name,
        "niche_id": config.niche_id,
        "country_id": config.country_id,
        "region_id": config.region_id,
        "city_id": config.city_id,
        "query_text": config.query_text,
        "options": config.options or {},
        "is_active": config.is_active,
        "created_at": config.created_at.isoformat() if config.created_at else None,
        "updated_at": config.updated_at.isoformat() if config.updated_at else None,
    }


def _resolve_selection(db: Session, selection: Selection) -> dict[str, Any]:
    country = db.get(Country, selection.country_id)
    niche = db.get(Niche, selection.niche_id)
    if country is None:
        raise _not_found("Country")
    if niche is None:
        raise _not_found("Niche")
    if not country.is_active:
        raise HTTPException(status_code=422, detail="Choose an active country.")
    if not niche.is_active:
        raise HTTPException(status_code=422, detail="Choose an active niche.")

    region = db.get(Region, selection.region_id) if selection.region_id is not None else None
    city = db.get(City, selection.city_id) if selection.city_id is not None else None
    if selection.region_id is not None and region is None:
        raise _not_found("Region")
    if selection.city_id is not None and city is None:
        raise _not_found("City")

    if city is not None and region is None:
        region = db.get(Region, city.region_id)
    if region is not None:
        if region.country_id != country.id:
            raise HTTPException(status_code=422, detail="The selected region does not belong to this country.")
        if not region.is_active:
            raise HTTPException(status_code=422, detail="Choose an active region.")
    if city is not None:
        if region is None or city.region_id != region.id:
            raise HTTPException(status_code=422, detail="The selected city does not belong to this region.")
        if not city.is_active:
            raise HTTPException(status_code=422, detail="Choose an active city.")

    allowed_terms = {
        value.casefold(): value
        for value in (niche.search_keywords or []) + (niche.alternative_terms or [])
    }
    selected: list[str] = []
    for value in selection.selected_terms:
        canonical = allowed_terms.get(value.casefold())
        if canonical is None:
            raise HTTPException(status_code=422, detail=f"'{value}' is not a configured keyword for this niche.")
        if canonical.casefold() not in {item.casefold() for item in selected}:
            selected.append(canonical)

    custom_keyword = selection.custom_keyword
    terms = selected + ([custom_keyword] if custom_keyword else [])
    query_terms = terms + [niche.name]
    if city is not None:
        query_terms.append(city.name)
    if region is not None:
        query_terms.append(region.name)
    query_terms.append(country.name)
    query_text = " ".join('"' + value.replace('"', '\\"') + '"' for value in query_terms)

    options = {
        "configuration_version": 1,
        "niche": {
            "id": niche.id,
            "name": niche.name,
            "slug": niche.slug,
            "business_categories": deepcopy(niche.business_categories or []),
            "osm_tag_filters": deepcopy(niche.osm_tag_filters or []),
            "qualification_criteria": deepcopy(niche.qualification_criteria or {}),
            "scoring_rules": normalize_scoring_rules(niche.scoring_rules, niche.slug),
            "custom_fields": deepcopy(niche.custom_fields or []),
        },
        "country": {
            "id": country.id,
            "name": country.name,
            "code": country.code,
            "default_language": country.default_language,
            "search_configuration": deepcopy(country.search_configuration or {}),
        },
        "region": (
            {"id": region.id, "name": region.name, "region_type": region.region_type, "overpass_area_id": region.overpass_area_id, "overpass_area_ids": region.overpass_area_ids or []}
            if region is not None else None
        ),
        "city": {"id": city.id, "name": city.name, "overpass_area_id": city.overpass_area_id, "overpass_area_ids": city.overpass_area_ids or []} if city is not None else None,
        "selected_terms": selected,
        "custom_keyword": custom_keyword,
        "search_terms": terms,
    }
    return {"country": country, "niche": niche, "region": region, "city": city, "query_text": query_text, "options": options}


@router.get("/configuration/catalog")
def get_configuration_catalog(db: Session = Depends(get_db)) -> dict[str, Any]:
    organization = _workspace(db)
    niches = db.scalars(select(Niche).order_by(func.lower(Niche.name))).all()
    countries = db.scalars(
        select(Country)
        .options(selectinload(Country.regions).selectinload(Region.cities))
        .order_by(func.lower(Country.name))
    ).all()
    return {
        "workspace": {"id": organization.id, "name": organization.name},
        "niches": [_niche_data(item) for item in niches],
        "countries": [_country_data(item) for item in countries],
    }


@router.post("/configuration/preview")
def preview_configuration(selection: Selection, db: Session = Depends(get_db)) -> dict[str, Any]:
    resolved = _resolve_selection(db, selection)
    return {"query_text": resolved["query_text"], "options": resolved["options"]}


@router.post("/niches", status_code=status.HTTP_201_CREATED, dependencies=[Depends(manager_required)])
def create_niche(payload: NicheCreate, db: Session = Depends(get_db)) -> dict[str, Any]:
    slug = payload.resolved_slug()
    _ensure_unique(db, Niche, Niche.name, payload.name, label="niche")
    _ensure_unique(db, Niche, Niche.slug, slug, label="niche slug")
    values = payload.model_dump(exclude={"slug"})
    try:
        values["scoring_rules"] = normalize_scoring_rules(values.get("scoring_rules"), slug)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    niche = Niche(**values, slug=slug)
    db.add(niche)
    _commit(db)
    return _niche_data(niche)


@router.patch("/niches/{niche_id}", dependencies=[Depends(manager_required)])
def update_niche(niche_id: int, payload: NicheUpdate, db: Session = Depends(get_db)) -> dict[str, Any]:
    niche = db.get(Niche, niche_id)
    if niche is None:
        raise _not_found("Niche")
    updates = payload.model_dump(exclude_unset=True)
    if "name" in updates and updates["name"] is not None:
        _ensure_unique(db, Niche, Niche.name, updates["name"], exclude_id=niche.id, label="niche")
    if "slug" in updates and updates["slug"] is not None:
        updates["slug"] = _slugify(updates["slug"])
        _ensure_unique(db, Niche, Niche.slug, updates["slug"], exclude_id=niche.id, label="niche slug")
    if "scoring_rules" in updates:
        try:
            updates["scoring_rules"] = normalize_scoring_rules(updates["scoring_rules"], updates.get("slug", niche.slug))
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
    for key, value in updates.items():
        setattr(niche, key, value)
    _commit(db)
    return _niche_data(niche)


@router.delete("/niches/{niche_id}", dependencies=[Depends(manager_required)])
def delete_niche(niche_id: int, db: Session = Depends(get_db)) -> dict[str, bool]:
    niche = db.get(Niche, niche_id)
    if niche is None:
        raise _not_found("Niche")
    in_use = any((
        db.scalar(select(Lead.id).where(Lead.niche_id == niche.id).limit(1)) is not None,
        db.scalar(select(LeadNiche.id).where(LeadNiche.niche_id == niche.id).limit(1)) is not None,
        db.scalar(select(CampaignNiche.id).where(CampaignNiche.niche_id == niche.id).limit(1)) is not None,
        db.scalar(select(SearchConfiguration.id).where(SearchConfiguration.niche_id == niche.id).limit(1)) is not None,
        db.scalar(select(ScrapingJob.id).join(SearchConfiguration, ScrapingJob.search_configuration_id == SearchConfiguration.id).where(SearchConfiguration.niche_id == niche.id).limit(1)) is not None,
    ))
    if in_use:
        raise HTTPException(
            status_code=409,
            detail="This niche is referenced by a lead or saved configuration. Disable it to preserve historical data.",
        )
    db.query(OrganizationNiche).filter(OrganizationNiche.niche_id == niche.id).delete(synchronize_session=False)
    db.delete(niche)
    _commit(db)
    return {"deleted": True}


@router.post("/countries", status_code=status.HTTP_201_CREATED, dependencies=[Depends(manager_required)])
def create_country(payload: CountryCreate, db: Session = Depends(get_db)) -> dict[str, Any]:
    _ensure_unique(db, Country, Country.name, payload.name, label="country")
    _ensure_unique(db, Country, Country.code, payload.code, label="country code")
    country = Country(**payload.model_dump())
    db.add(country)
    _commit(db)
    country = db.scalar(select(Country).options(selectinload(Country.regions).selectinload(Region.cities)).where(Country.id == country.id))
    return _country_data(country)


@router.patch("/countries/{country_id}", dependencies=[Depends(manager_required)])
def update_country(country_id: int, payload: CountryUpdate, db: Session = Depends(get_db)) -> dict[str, Any]:
    country = db.get(Country, country_id)
    if country is None:
        raise _not_found("Country")
    updates = payload.model_dump(exclude_unset=True)
    if "name" in updates and updates["name"] is not None:
        _ensure_unique(db, Country, Country.name, updates["name"], exclude_id=country.id, label="country")
    if "code" in updates and updates["code"] is not None:
        _ensure_unique(db, Country, Country.code, updates["code"], exclude_id=country.id, label="country code")
    for key, value in updates.items():
        setattr(country, key, value)
    _commit(db)
    country = db.scalar(select(Country).options(selectinload(Country.regions).selectinload(Region.cities)).where(Country.id == country.id))
    return _country_data(country)


@router.delete("/countries/{country_id}", dependencies=[Depends(manager_required)])
def delete_country(country_id: int, db: Session = Depends(get_db)) -> dict[str, bool]:
    country = db.get(Country, country_id)
    if country is None:
        raise _not_found("Country")
    used = any((
        db.scalar(select(Lead.id).where(Lead.country_id == country.id).limit(1)) is not None,
        db.scalar(select(SearchConfiguration.id).where(SearchConfiguration.country_id == country.id).limit(1)) is not None,
        db.scalar(select(Region.id).where(Region.country_id == country.id).limit(1)) is not None,
    ))
    if used:
        raise HTTPException(status_code=409, detail="This country is referenced by CRM records. Disable it to preserve history.")
    db.delete(country)
    _commit(db)
    return {"deleted": True}


@router.post("/countries/{country_id}/regions", status_code=status.HTTP_201_CREATED, dependencies=[Depends(manager_required)])
def create_region(country_id: int, payload: RegionCreate, db: Session = Depends(get_db)) -> dict[str, Any]:
    country = db.get(Country, country_id)
    if country is None:
        raise _not_found("Country")
    _ensure_unique(db, Region, Region.name, payload.name, scope_field=Region.country_id, scope_value=country.id, label="region")
    region = Region(country_id=country.id, **payload.model_dump())
    db.add(region)
    _commit(db)
    return _region_data(region)


@router.patch("/regions/{region_id}", dependencies=[Depends(manager_required)])
def update_region(region_id: int, payload: RegionUpdate, db: Session = Depends(get_db)) -> dict[str, Any]:
    region = db.get(Region, region_id)
    if region is None:
        raise _not_found("Region")
    updates = payload.model_dump(exclude_unset=True)
    if "name" in updates and updates["name"] is not None:
        _ensure_unique(db, Region, Region.name, updates["name"], scope_field=Region.country_id, scope_value=region.country_id, exclude_id=region.id, label="region")
    for key, value in updates.items():
        setattr(region, key, value)
    _commit(db)
    return _region_data(region)


@router.delete("/regions/{region_id}", dependencies=[Depends(manager_required)])
def delete_region(region_id: int, db: Session = Depends(get_db)) -> dict[str, bool]:
    region = db.get(Region, region_id)
    if region is None:
        raise _not_found("Region")
    used = any((
        db.scalar(select(Lead.id).where(Lead.region_id == region.id).limit(1)) is not None,
        db.scalar(select(SearchConfiguration.id).where(SearchConfiguration.region_id == region.id).limit(1)) is not None,
        db.scalar(select(City.id).where(City.region_id == region.id).limit(1)) is not None,
    ))
    if used:
        raise HTTPException(status_code=409, detail="This region has locations or CRM references. Disable it to preserve history.")
    db.delete(region)
    _commit(db)
    return {"deleted": True}


@router.post("/regions/{region_id}/cities", status_code=status.HTTP_201_CREATED, dependencies=[Depends(manager_required)])
def create_city(region_id: int, payload: CityCreate, db: Session = Depends(get_db)) -> dict[str, Any]:
    region = db.get(Region, region_id)
    if region is None:
        raise _not_found("Region")
    _ensure_unique(db, City, City.name, payload.name, scope_field=City.region_id, scope_value=region.id, label="city")
    city = City(region_id=region.id, **payload.model_dump())
    db.add(city)
    _commit(db)
    return _city_data(city)


@router.patch("/cities/{city_id}", dependencies=[Depends(manager_required)])
def update_city(city_id: int, payload: CityUpdate, db: Session = Depends(get_db)) -> dict[str, Any]:
    city = db.get(City, city_id)
    if city is None:
        raise _not_found("City")
    updates = payload.model_dump(exclude_unset=True)
    if "name" in updates and updates["name"] is not None:
        _ensure_unique(db, City, City.name, updates["name"], scope_field=City.region_id, scope_value=city.region_id, exclude_id=city.id, label="city")
    for key, value in updates.items():
        setattr(city, key, value)
    _commit(db)
    return _city_data(city)


@router.delete("/cities/{city_id}", dependencies=[Depends(manager_required)])
def delete_city(city_id: int, db: Session = Depends(get_db)) -> dict[str, bool]:
    city = db.get(City, city_id)
    if city is None:
        raise _not_found("City")
    used = any((
        db.scalar(select(Lead.id).where(Lead.city_id == city.id).limit(1)) is not None,
        db.scalar(select(SearchConfiguration.id).where(SearchConfiguration.city_id == city.id).limit(1)) is not None,
    ))
    if used:
        raise HTTPException(status_code=409, detail="This city is referenced by CRM records. Disable it to preserve history.")
    db.delete(city)
    _commit(db)
    return {"deleted": True}


@router.get("/search-configurations")
def list_search_configurations(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    organization = _workspace(db)
    rows = db.scalars(
        select(SearchConfiguration)
        .where(SearchConfiguration.organization_id == organization.id)
        .order_by(SearchConfiguration.updated_at.desc(), SearchConfiguration.id.desc())
    ).all()
    return [_search_data(row) for row in rows]


@router.post("/search-configurations", status_code=status.HTTP_201_CREATED, dependencies=[Depends(manager_required)])
def create_search_configuration(payload: SearchConfigurationCreate, db: Session = Depends(get_db)) -> dict[str, Any]:
    organization = _workspace(db)
    resolved = _resolve_selection(db, payload)
    row = SearchConfiguration(
        organization_id=organization.id,
        name=payload.name.strip(),
        niche_id=resolved["niche"].id,
        country_id=resolved["country"].id,
        region_id=resolved["region"].id if resolved["region"] else None,
        city_id=resolved["city"].id if resolved["city"] else None,
        query_text=resolved["query_text"],
        options=resolved["options"],
        is_active=payload.is_active,
    )
    db.add(row)
    _commit(db)
    return _search_data(row)


@router.put("/search-configurations/{config_id}", dependencies=[Depends(manager_required)])
def replace_search_configuration(config_id: int, payload: SearchConfigurationUpdate, db: Session = Depends(get_db)) -> dict[str, Any]:
    organization = _workspace(db)
    row = db.scalar(select(SearchConfiguration).where(
        SearchConfiguration.id == config_id,
        SearchConfiguration.organization_id == organization.id,
    ))
    if row is None:
        raise _not_found("Saved search")
    resolved = _resolve_selection(db, payload)
    row.name = payload.name.strip()
    row.niche_id = resolved["niche"].id
    row.country_id = resolved["country"].id
    row.region_id = resolved["region"].id if resolved["region"] else None
    row.city_id = resolved["city"].id if resolved["city"] else None
    row.query_text = resolved["query_text"]
    row.options = resolved["options"]
    row.is_active = payload.is_active
    _commit(db)
    return _search_data(row)


@router.patch("/search-configurations/{config_id}/status", dependencies=[Depends(manager_required)])
def set_search_configuration_status(config_id: int, payload: ActiveUpdate, db: Session = Depends(get_db)) -> dict[str, Any]:
    organization = _workspace(db)
    row = db.scalar(select(SearchConfiguration).where(
        SearchConfiguration.id == config_id,
        SearchConfiguration.organization_id == organization.id,
    ))
    if row is None:
        raise _not_found("Saved search")
    row.is_active = payload.is_active
    _commit(db)
    return _search_data(row)


@router.delete("/search-configurations/{config_id}", dependencies=[Depends(manager_required)])
def delete_search_configuration(config_id: int, db: Session = Depends(get_db)) -> dict[str, bool]:
    organization = _workspace(db)
    row = db.scalar(select(SearchConfiguration).where(
        SearchConfiguration.id == config_id,
        SearchConfiguration.organization_id == organization.id,
    ))
    if row is None:
        raise _not_found("Saved search")
    if db.scalar(select(ScrapingJob.id).where(ScrapingJob.search_configuration_id == row.id).limit(1)) is not None:
        raise HTTPException(status_code=409, detail="This saved search has job history. Disable it to preserve the record.")
    db.delete(row)
    _commit(db)
    return {"deleted": True}
