import { API_BASE_URL } from "./api";

export interface Niche {
  id: number;
  name: string;
  slug: string;
  description: string | null;
  search_keywords: string[];
  alternative_terms: string[];
  business_categories: string[];
  osm_tag_filters: Array<{ key: string; value: string }>;
  qualification_criteria: Record<string, unknown>;
  scoring_rules: Record<string, unknown>;
  custom_fields: Array<Record<string, unknown>>;
  is_active: boolean;
}

export interface City {
  id: number;
  name: string;
  is_active: boolean;
  overpass_area_id: number | null;
  overpass_area_ids: number[];
}

export interface Region {
  id: number;
  country_id: number;
  name: string;
  region_type: string;
  is_active: boolean;
  overpass_area_id: number | null;
  overpass_area_ids: number[];
  cities: City[];
}

export interface Country {
  id: number;
  name: string;
  code: string;
  default_language: string;
  search_configuration: Record<string, unknown>;
  is_active: boolean;
  overpass_area_id: number | null;
  overpass_area_ids: number[];
  regions: Region[];
}

export interface Catalog {
  workspace: { id: number; name: string };
  niches: Niche[];
  countries: Country[];
}

export interface ConfigurationSelection {
  country_id: number;
  niche_id: number;
  region_id?: number | null;
  city_id?: number | null;
  selected_terms: string[];
  custom_keyword?: string;
}

export interface SearchPreview {
  query_text: string;
  options: {
    configuration_version: number;
    niche: {
      id: number;
      name: string;
      slug: string;
      business_categories: string[];
      osm_tag_filters: Array<{ key: string; value: string }>;
      qualification_criteria: Record<string, unknown>;
  scoring_rules: Record<string, unknown>;
      custom_fields: Array<Record<string, unknown>>;
    };
    country: {
      id: number;
      name: string;
      code: string;
      default_language: string;
      search_configuration: Record<string, unknown>;
      overpass_area_id?: number | null;
      overpass_area_ids?: number[];
    };
    region: { id: number; name: string; region_type: string; overpass_area_id?: number | null; overpass_area_ids?: number[] } | null;
    city: { id: number; name: string; overpass_area_id?: number | null; overpass_area_ids?: number[] } | null;
    selected_terms: string[];
    custom_keyword: string | null;
    search_terms: string[];
  };
}

export interface SavedSearch extends ConfigurationSelection {
  id: number;
  name: string;
  query_text: string;
  options: SearchPreview["options"];
  is_active: boolean;
  created_at: string | null;
  updated_at: string | null;
}

export interface NicheWrite {
  name: string;
  slug?: string;
  description?: string | null;
  search_keywords: string[];
  alternative_terms: string[];
  business_categories: string[];
  osm_tag_filters: Array<{ key: string; value: string }>;
  qualification_criteria: Record<string, unknown>;
  scoring_rules: Record<string, unknown>;
  custom_fields: Array<Record<string, unknown>>;
  is_active?: boolean;
}

export interface CountryWrite {
  name: string;
  code: string;
  default_language: string;
  search_configuration: Record<string, unknown>;
  overpass_area_id?: number | null;
  overpass_area_ids?: number[];
  is_active?: boolean;
}

export interface DiscoveryJob {
  id: number;
  status: string;
  source: string;
  discovered_count: number;
  duplicates_skipped: number;
  records_imported: number;
  failed_records: number;
  contactless_skipped: number;
  contactless_found: number | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string | null;
  error_message: string | null;
  was_cached: boolean;
  max_results: number | null;
  result_summary: string | null;
}

export interface OSMDiscoveryRequest extends ConfigurationSelection {
  max_results: number;
}

export type CsvFieldMapping = Partial<Record<
  "business_name" | "business_category" | "address" | "website" | "phone" | "email" |
  "city" | "region" | "latitude" | "longitude" | "source_url",
  string
>>;

export interface CsvImportConfiguration {
  csv_text: string;
  mapping: CsvFieldMapping;
  country_id: number;
  niche_id: number;
  region_id?: number | null;
  city_id?: number | null;
}

export interface CsvPreview {
  headers: string[];
  total_rows: number;
  valid_rows: number;
  contactable_rows: number;
  non_contactable_rows: number;
  duplicate_rows: number;
  failed_rows: number;
  row_errors: Array<{ row_number: number; error: string }>;
  preview_rows: Array<{
    row_number: number;
    business_name: string;
    city: number | null;
    duplicate: boolean;
    has_public_phone: boolean;
    has_public_email: boolean;
    skipped_reason: string | null;
    error: string | null;
  }>;
}

export class ConfigurationApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ConfigurationApiError";
    this.status = status;
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(API_BASE_URL + path, {
    ...init,
    credentials: "include",
    headers: {
      Accept: "application/json",
      ...(init.body ? { "Content-Type": "application/json" } : {}),
      ...init.headers,
    },
    cache: "no-store",
  });

  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    let message = "The request failed with HTTP " + response.status + ".";
    if (body && typeof body === "object" && "detail" in body) {
      const detail = (body as { detail?: unknown }).detail;
      if (typeof detail === "string") message = detail;
    }
    throw new ConfigurationApiError(message, response.status);
  }
  return body as T;
}

function json(method: string, value?: unknown): RequestInit {
  return {
    method,
    ...(value === undefined ? {} : { body: JSON.stringify(value) }),
  };
}

export function fetchConfigurationCatalog(): Promise<Catalog> {
  return request("/api/v1/configuration/catalog");
}

export function previewConfiguration(selection: ConfigurationSelection): Promise<SearchPreview> {
  return request("/api/v1/configuration/preview", json("POST", selection));
}

export function listSavedSearches(): Promise<SavedSearch[]> {
  return request("/api/v1/search-configurations");
}

export function createSavedSearch(value: ConfigurationSelection & { name: string; is_active: boolean }): Promise<SavedSearch> {
  return request("/api/v1/search-configurations", json("POST", value));
}

export function replaceSavedSearch(id: number, value: ConfigurationSelection & { name: string; is_active: boolean }): Promise<SavedSearch> {
  return request("/api/v1/search-configurations/" + id, json("PUT", value));
}

export function setSavedSearchActive(id: number, is_active: boolean): Promise<SavedSearch> {
  return request("/api/v1/search-configurations/" + id + "/status", json("PATCH", { is_active }));
}

export function deleteSavedSearch(id: number): Promise<{ deleted: boolean }> {
  return request("/api/v1/search-configurations/" + id, json("DELETE"));
}

export function createNiche(value: NicheWrite): Promise<Niche> {
  return request("/api/v1/niches", json("POST", value));
}

export function updateNiche(id: number, value: Partial<NicheWrite>): Promise<Niche> {
  return request("/api/v1/niches/" + id, json("PATCH", value));
}

export function deleteNiche(id: number): Promise<{ deleted: boolean }> {
  return request("/api/v1/niches/" + id, json("DELETE"));
}

export function createCountry(value: CountryWrite): Promise<Country> {
  return request("/api/v1/countries", json("POST", value));
}

export function updateCountry(id: number, value: Partial<CountryWrite>): Promise<Country> {
  return request("/api/v1/countries/" + id, json("PATCH", value));
}

export function deleteCountry(id: number): Promise<{ deleted: boolean }> {
  return request("/api/v1/countries/" + id, json("DELETE"));
}

export function createRegion(countryId: number, value: { name: string; region_type: string; overpass_area_id?: number | null; overpass_area_ids?: number[] }): Promise<Region> {
  return request("/api/v1/countries/" + countryId + "/regions", json("POST", value));
}

export function updateRegion(id: number, value: { name?: string; region_type?: string; is_active?: boolean; overpass_area_id?: number | null; overpass_area_ids?: number[] }): Promise<Region> {
  return request("/api/v1/regions/" + id, json("PATCH", value));
}

export function deleteRegion(id: number): Promise<{ deleted: boolean }> {
  return request("/api/v1/regions/" + id, json("DELETE"));
}

export function createCity(regionId: number, value: { name: string; overpass_area_id?: number | null; overpass_area_ids?: number[] }): Promise<City> {
  return request("/api/v1/regions/" + regionId + "/cities", json("POST", value));
}

export function updateCity(id: number, value: { name?: string; is_active?: boolean; overpass_area_id?: number | null; overpass_area_ids?: number[] }): Promise<City> {
  return request("/api/v1/cities/" + id, json("PATCH", value));
}

export function deleteCity(id: number): Promise<{ deleted: boolean }> {
  return request("/api/v1/cities/" + id, json("DELETE"));
}

export function listDiscoveryJobs(): Promise<DiscoveryJob[]> {
  return request("/api/v1/discovery/jobs");
}

export function runOSMDiscovery(value: OSMDiscoveryRequest): Promise<DiscoveryJob> {
  return request("/api/v1/discovery/osm/jobs", json("POST", value));
}

export function inspectCsv(csv_text: string): Promise<{ headers: string[]; total_rows: number; sample_rows: Array<Record<string, unknown>> }> {
  return request("/api/v1/discovery/csv/inspect", json("POST", { csv_text }));
}

export function previewCsv(value: CsvImportConfiguration): Promise<CsvPreview> {
  return request("/api/v1/discovery/csv/preview", json("POST", value));
}

export function importCsv(value: CsvImportConfiguration): Promise<{ job: DiscoveryJob; row_errors: Array<{ row_number: number; error: string }> }> {
  return request("/api/v1/discovery/csv/import", json("POST", value));
}
