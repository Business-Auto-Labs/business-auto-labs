import { useCallback, useEffect, useMemo, useState, type ChangeEvent, type FormEvent } from "react";
import { DashboardShell } from "./DashboardShell";
import { EmailDiscoveryPanel } from "./EmailDiscoveryPanel";
import { EmailValidationPanel } from "./EmailValidationPanel";
import {
  ConfigurationApiError,
  fetchConfigurationCatalog,
  importCsv,
  inspectCsv,
  listDiscoveryJobs,
  previewCsv,
  runOSMDiscovery,
  type Catalog,
  type CsvFieldMapping,
  type CsvImportConfiguration,
  type CsvPreview,
  type DiscoveryJob,
  type Niche,
} from "../src/lib/configuration";

const primaryButton = "inline-flex min-h-10 items-center justify-center rounded-lg bg-brand-primary px-4 py-2 text-sm font-semibold text-white transition-colors hover:bg-blue-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-primary focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60";
const secondaryButton = "inline-flex min-h-10 items-center justify-center rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-700 transition-colors hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-primary focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60";
const inputClass = "mt-1.5 block min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-950 shadow-sm outline-none transition focus:border-brand-primary focus:ring-2 focus:ring-blue-100 disabled:cursor-not-allowed disabled:bg-slate-100";
const labelClass = "block text-sm font-medium text-slate-800";
const cardClass = "rounded-2xl border border-slate-200 bg-white p-5 sm:p-6";
type Notice = { kind: "success" | "error"; text: string };

const csvFields: Array<[keyof CsvFieldMapping, string]> = [
  ["business_name", "Business name (required)"],
  ["business_category", "Business category"],
  ["address", "Address"],
  ["city", "City"],
  ["region", "State or region"],
  ["website", "Website"],
  ["phone", "Public phone"],
  ["email", "Public business email"],
  ["latitude", "Latitude"],
  ["longitude", "Longitude"],
  ["source_url", "Original source URL"],
];

function errorMessage(error: unknown): string {
  if (error instanceof ConfigurationApiError) return error.message;
  if (error instanceof Error) return error.message;
  return "The request could not be completed. Check the local API and try again.";
}

function NoticeBar({ notice }: { notice: Notice | null }) {
  if (!notice) return null;
  return <div className={notice.kind === "error"
    ? "rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800"
    : "rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800"}
    role={notice.kind === "error" ? "alert" : "status"}>{notice.text}</div>;
}

function formatDate(value: string | null): string {
  if (!value) return "—";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? "—" : parsed.toLocaleString();
}

function statusClass(status: string): string {
  if (status === "completed") return "border-emerald-200 bg-emerald-50 text-emerald-800";
  if (status === "completed_with_errors" || status === "failed") return "border-rose-200 bg-rose-50 text-rose-800";
  if (status === "running" || status === "pending") return "border-amber-200 bg-amber-50 text-amber-800";
  return "border-slate-200 bg-slate-50 text-slate-700";
}

function configuredSearchTerms(niche: Niche | undefined, limit = 8): string[] {
  if (!niche) return [];
  return Array.from(new Set([...niche.search_keywords, ...niche.alternative_terms])).slice(0, limit);
}

export function DiscoveryWorkspace() {
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [jobs, setJobs] = useState<DiscoveryJob[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [countryId, setCountryId] = useState("");
  const [regionId, setRegionId] = useState("");
  const [cityId, setCityId] = useState("");
  const [nicheId, setNicheId] = useState("");
  const [selectedTerms, setSelectedTerms] = useState<string[]>([]);
  const [customKeyword, setCustomKeyword] = useState("");
  const [maxResults, setMaxResults] = useState("25");
  const [csvText, setCsvText] = useState("");
  const [csvFileName, setCsvFileName] = useState("");
  const [csvHeaders, setCsvHeaders] = useState<string[]>([]);
  const [csvMapping, setCsvMapping] = useState<CsvFieldMapping>({});
  const [csvPreview, setCsvPreview] = useState<CsvPreview | null>(null);
  const [csvErrors, setCsvErrors] = useState<Array<{ row_number: number; error: string }>>([]);

  const reloadJobs = useCallback(async () => setJobs(await listDiscoveryJobs()), []);
  useEffect(() => {
    let mounted = true;
    Promise.all([fetchConfigurationCatalog(), listDiscoveryJobs()])
      .then(([nextCatalog, nextJobs]) => {
        if (!mounted) return;
        setCatalog(nextCatalog);
        setJobs(nextJobs);
        const country = nextCatalog.countries.find((item) => item.code === "US" && item.is_active)
          || nextCatalog.countries.find((item) => item.is_active);
        const niche = nextCatalog.niches.find((item) => item.slug === "cafes" && item.is_active)
          || nextCatalog.niches.find((item) => item.is_active);
        if (country) {
          setCountryId(String(country.id));
          const region = country.regions.find((item) => item.is_active);
          if (region) {
            setRegionId(String(region.id));
            const city = region.cities.find((item) => item.is_active);
            if (city) setCityId(String(city.id));
          }
        }
        if (niche) {
          setNicheId(String(niche.id));
          setSelectedTerms(configuredSearchTerms(niche));
        }
      })
      .catch((error: unknown) => { if (mounted) setNotice({ kind: "error", text: errorMessage(error) }); })
      .finally(() => { if (mounted) setLoading(false); });
    return () => { mounted = false; };
  }, []);

  const countries = catalog?.countries.filter((item) => item.is_active) || [];
  const niches = catalog?.niches.filter((item) => item.is_active) || [];
  const country = catalog?.countries.find((item) => String(item.id) === countryId);
  const regions = country?.regions.filter((item) => item.is_active) || [];
  const region = regions.find((item) => String(item.id) === regionId);
  const cities = region?.cities.filter((item) => item.is_active) || [];
  const city = cities.find((item) => String(item.id) === cityId);
  const niche = niches.find((item) => String(item.id) === nicheId);
  const availableTerms = useMemo(() => Array.from(new Set([
    ...(niche?.search_keywords || []), ...(niche?.alternative_terms || []),
  ])), [niche]);
  const configuredAreaIds = (location: { overpass_area_id: number | null; overpass_area_ids?: number[] } | undefined) =>
    location?.overpass_area_ids?.length ? location.overpass_area_ids : location?.overpass_area_id ? [location.overpass_area_id] : [];
  const effectiveAreaIds = configuredAreaIds(city).length ? configuredAreaIds(city)
    : configuredAreaIds(region).length ? configuredAreaIds(region) : configuredAreaIds(country);
  const effectiveAreaLabel = effectiveAreaIds.length ? effectiveAreaIds.join(", ") : "not configured";
  const resultLimit = regionId ? 200 : 25;
  const selectedTermCount = selectedTerms.length + (customKeyword.trim() ? 1 : 0);
  const hasSearchRule = Boolean(niche?.osm_tag_filters.length || selectedTermCount);

  function selectCountry(value: string) {
    setCountryId(value);
    const next = catalog?.countries.find((item) => String(item.id) === value);
    const firstRegion = next?.regions.find((item) => item.is_active);
    const firstCity = firstRegion?.cities.find((item) => item.is_active);
    setRegionId(firstRegion ? String(firstRegion.id) : "");
    setCityId(firstCity ? String(firstCity.id) : "");
    setMaxResults("25");
    setCsvPreview(null);
  }
  function selectRegion(value: string) {
    setRegionId(value);
    const next = regions.find((item) => String(item.id) === value);
    const firstCity = next?.cities.find((item) => item.is_active);
    setCityId(firstCity ? String(firstCity.id) : "");
    setMaxResults("25");
    setCsvPreview(null);
  }
  function selectNiche(value: string) {
    setNicheId(value);
    const next = niches.find((item) => String(item.id) === value);
    setSelectedTerms(configuredSearchTerms(next, customKeyword.trim() ? 7 : 8));
    setCsvPreview(null);
  }

  function selectionPayload() {
    return {
      country_id: Number(countryId),
      niche_id: Number(nicheId),
      ...(regionId ? { region_id: Number(regionId) } : {}),
      ...(cityId ? { city_id: Number(cityId) } : {}),
    };
  }

  async function handleDiscover(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setNotice(null);
    try {
      const job = await runOSMDiscovery({
        ...selectionPayload(),
        selected_terms: selectedTerms,
        custom_keyword: customKeyword.trim() || undefined,
        max_results: Number(maxResults),
      });
      await reloadJobs();
      if (job.status === "failed") setNotice({ kind: "error", text: job.error_message || "OpenStreetMap discovery failed." });
      else setNotice({ kind: "success", text: `Discovery finished: ${job.records_imported} new businesses added, ${job.duplicates_skipped} duplicates skipped, ${job.failed_records} records failed.` });
    } catch (error) {
      setNotice({ kind: "error", text: errorMessage(error) });
    } finally { setBusy(false); }
  }

  async function handleFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    setCsvPreview(null);
    setCsvErrors([]);
    setCsvText("");
    setCsvHeaders([]);
    setCsvMapping({});
    if (!file) { setCsvFileName(""); return; }
    if (file.size > 5_000_000) {
      setNotice({ kind: "error", text: "Choose a CSV file that is 5 MB or smaller." });
      event.target.value = "";
      return;
    }
    setBusy(true);
    setNotice(null);
    try {
      const text = await file.text();
      const inspected = await inspectCsv(text);
      const simplified = (value: string) => value.toLocaleLowerCase().replace(/[^a-z0-9]/g, "");
      const candidates: Record<keyof CsvFieldMapping, string[]> = {
        business_name: ["businessname", "name", "company", "business"],
        business_category: ["businesscategory", "category", "type"],
        address: ["address", "streetaddress", "fulladdress"],
        city: ["city", "town"], region: ["state", "region", "province"],
        website: ["website", "url", "web"], phone: ["phone", "telephone", "phonenumber"],
        email: ["email", "businessemail"], latitude: ["latitude", "lat"],
        longitude: ["longitude", "lon", "lng"], source_url: ["sourceurl", "originalsourceurl", "listingurl"],
      };
      const nextMapping: CsvFieldMapping = {};
      for (const [field, names] of Object.entries(candidates) as Array<[keyof CsvFieldMapping, string[]]>) {
        const found = inspected.headers.find((header) => names.includes(simplified(header)));
        if (found && !Object.values(nextMapping).includes(found)) nextMapping[field] = found;
      }
      setCsvText(text);
      setCsvFileName(file.name);
      setCsvHeaders(inspected.headers);
      setCsvMapping(nextMapping);
      setNotice({ kind: "success", text: `Read ${inspected.total_rows} CSV rows. Review the column mapping, then preview the import.` });
    } catch (error) {
      setCsvFileName("");
      setNotice({ kind: "error", text: errorMessage(error) });
    } finally { setBusy(false); }
  }

  function csvPayload(): CsvImportConfiguration {
    if (!csvText) throw new Error("Choose a CSV file first.");
    return { csv_text: csvText, mapping: csvMapping, ...selectionPayload() };
  }

  async function handlePreviewCsv() {
    setBusy(true);
    setNotice(null);
    try {
      const result = await previewCsv(csvPayload());
      setCsvPreview(result);
      setCsvErrors(result.row_errors);
      setNotice({ kind: result.failed_rows ? "error" : "success", text: `Preview: ${result.valid_rows} valid rows, ${result.duplicate_rows} duplicates, ${result.failed_rows} rows with errors.` });
    } catch (error) { setNotice({ kind: "error", text: errorMessage(error) }); }
    finally { setBusy(false); }
  }

  async function handleImportCsv() {
    if (!csvPreview) return;
    setBusy(true);
    setNotice(null);
    try {
      const result = await importCsv(csvPayload());
      setCsvErrors(result.row_errors);
      setCsvPreview(null);
      await reloadJobs();
      setNotice({
        kind: result.job.failed_records ? "error" : "success",
        text: `CSV import finished: ${result.job.records_imported} contactable businesses added, ${result.job.duplicates_skipped} duplicates skipped, ${result.job.contactless_skipped} without public phone/email skipped, ${result.job.failed_records} rows failed.`,
      });
    } catch (error) { setNotice({ kind: "error", text: errorMessage(error) }); }
    finally { setBusy(false); }
  }

  const hasSelection = Boolean(countryId && nicheId);
  const baseUrlText = countryId && nicheId
    ? [city?.name, region?.name, country?.name].filter(Boolean).join(", ")
    : "Choose a country and niche";

  return <DashboardShell activePage="discovery">
    <div className="space-y-7">
      <header className="max-w-3xl">
        <p className="text-sm font-semibold text-brand-primary">Workspace</p>
        <h1 className="mt-2 text-3xl font-semibold tracking-tight text-slate-950 sm:text-4xl">Business discovery</h1>
        <p className="mt-3 text-base leading-7 text-slate-600">Find mapped businesses through OpenStreetMap or import a business list you already have. Only businesses with a public phone or email are kept; OSM coverage and contact tagging vary, so result counts are not guaranteed.</p>
      </header>
      <NoticeBar notice={notice} />
      <EmailDiscoveryPanel selection={countryId && nicheId ? {
        country_id: Number(countryId),
        niche_id: Number(nicheId),
        ...(regionId ? { region_id: Number(regionId) } : {}),
        ...(cityId ? { city_id: Number(cityId) } : {}),
      } : null} />
      <EmailValidationPanel />

      <section className={cardClass}>
        <div>
          <h2 className="text-lg font-semibold text-slate-950">Target area and niche</h2>
          <p className="mt-1 text-sm text-slate-600">This selection is used by both discovery methods. It does not filter or remove existing leads.</p>
        </div>
        {loading ? <p className="mt-4 text-sm text-slate-600">Loading your configuration catalog…</p> : <div className="mt-5 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <div><label className={labelClass} htmlFor="discovery-country">Country</label>
            <select className={inputClass} id="discovery-country" onChange={(event) => selectCountry(event.target.value)} value={countryId}>
              <option value="">Choose a country</option>{countries.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
            </select></div>
          <div><label className={labelClass} htmlFor="discovery-region">State or region</label>
            <select className={inputClass} id="discovery-region" onChange={(event) => selectRegion(event.target.value)} value={regionId}>
              <option value="">Any region</option>{regions.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
            </select></div>
          <div><label className={labelClass} htmlFor="discovery-city">City</label>
            <select className={inputClass} id="discovery-city" onChange={(event) => { setCityId(event.target.value); setCsvPreview(null); }} value={cityId}>
              <option value="">Any city in selected region</option>{cities.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
            </select></div>
          <div><label className={labelClass} htmlFor="discovery-niche">Niche</label>
            <select className={inputClass} id="discovery-niche" onChange={(event) => selectNiche(event.target.value)} value={nicheId}>
              <option value="">Choose a niche</option>{niches.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
            </select></div>
        </div>}
        <p className="mt-4 text-xs text-slate-500">Current selection: {baseUrlText}</p>
<p className="mt-1 text-xs text-slate-500">Starter regions and major cities are provided. Add more in Search setup → Countries & locations.</p>
      </section>

      <div className="grid gap-6 xl:grid-cols-2">
        <section className={cardClass}>
          <h2 className="text-lg font-semibold text-slate-950">OpenStreetMap discovery</h2>
          <p className="mt-1 text-sm leading-6 text-slate-600">One bounded Overpass request uses configured OSM tags and selected keywords. Keywords match business names; configured terms start selected (up to eight). Matching queries are cached locally.</p>
          <form className="mt-5 space-y-5" onSubmit={handleDiscover}>
            <fieldset disabled={!niche || busy}>
              <legend className={labelClass}>Configured search keywords</legend>
              {availableTerms.length ? <div className="mt-2 grid gap-2 sm:grid-cols-2">
                {availableTerms.map((term) => <label key={term} className="flex min-h-10 items-center gap-2 rounded-lg border border-slate-200 px-3 text-sm text-slate-700">
                  <input checked={selectedTerms.includes(term)} className="h-4 w-4 accent-blue-700" disabled={busy || (!selectedTerms.includes(term) && selectedTerms.length >= (customKeyword.trim() ? 7 : 8))} onChange={(event) => {
                    setCsvPreview(null);
                    setSelectedTerms(event.target.checked ? [...selectedTerms, term] : selectedTerms.filter((value) => value !== term));
                  }} type="checkbox" />{term}
                </label>)}
              </div> : <p className="mt-2 text-sm text-amber-800">No keywords are configured for this niche.</p>}
            </fieldset>
            <div className="grid gap-4 sm:grid-cols-2">
              <div><label className={labelClass} htmlFor="discovery-keyword">Custom keyword</label>
                <input className={inputClass} disabled={busy} id="discovery-keyword" maxLength={120} onChange={(event) => setCustomKeyword(event.target.value)} placeholder="Optional business term" value={customKeyword} /></div>
              <div><label className={labelClass} htmlFor="discovery-limit">Maximum results to request</label>
                <input className={inputClass} disabled={busy} id="discovery-limit" max={resultLimit} min={1} onChange={(event) => setMaxResults(event.target.value)} required type="number" value={maxResults} />
                <p className="mt-1 text-xs text-slate-500">Choose 1–{resultLimit}. Country-wide requests are capped at 25; region and city requests at 200. No count is guaranteed.</p></div>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3 text-sm leading-6 text-slate-700">
              <p><span className="font-medium">Configured OSM tag filters:</span> {niche?.osm_tag_filters.length ? niche.osm_tag_filters.map((tag) => `${tag.key}=${tag.value}`).join(" · ") : "none"}</p>
              <p className="mt-1"><span className="font-medium">OSM area IDs:</span> {effectiveAreaLabel}</p>
              {!effectiveAreaIds.length ? <p className="mt-1 text-amber-800">Add one or more OSM area IDs for this city, region, or country in Search setup → Countries & locations.</p> : null}
              {!hasSearchRule ? <p className="mt-1 text-amber-800">This niche has no OSM tags. Select or enter a name keyword before searching.</p> : null}
              {selectedTermCount > 8 ? <p className="mt-1 text-amber-800">Choose at most eight total configured and custom keywords.</p> : null}
            </div>
            <button className={primaryButton} disabled={!hasSelection || !effectiveAreaIds.length || !hasSearchRule || busy || selectedTermCount > 8 || Number(maxResults) < 1 || Number(maxResults) > resultLimit} type="submit">
              {busy ? "Working…" : "Find businesses"}
            </button>
          </form>
          <p className="mt-5 border-t border-slate-100 pt-4 text-xs leading-5 text-slate-500">
            Data © <a className="font-medium text-blue-800 underline" href="https://www.openstreetmap.org/copyright" rel="noreferrer" target="_blank">OpenStreetMap contributors</a> · Open Database License (ODbL). Results may include gaps or tags that do not match every business.
          </p>
        </section>

        <section className={cardClass}>
          <h2 className="text-lg font-semibold text-slate-950">Import a CSV list</h2>
          <p className="mt-1 text-sm leading-6 text-slate-600">Upload a CSV, map its columns, preview validation and duplicates, then import only businesses with a public phone or public business email.</p>
          <div className="mt-5">
            <label className={labelClass} htmlFor="csv-file">CSV file <span className="font-normal text-slate-500">(maximum 5 MB and 2,000 data rows)</span></label>
            <input accept=".csv,text/csv" className={inputClass} disabled={busy} id="csv-file" onChange={(event) => void handleFile(event)} type="file" />
            {csvFileName ? <p className="mt-2 text-xs text-slate-500">Loaded: {csvFileName}</p> : null}
          </div>
          {csvHeaders.length ? <div className="mt-5 space-y-4">
            <div className="grid gap-3 sm:grid-cols-2">
              {csvFields.map(([field, label]) => <div key={field}>
                <label className={labelClass} htmlFor={`csv-map-${field}`}>{label}</label>
                <select className={inputClass} disabled={busy} id={`csv-map-${field}`} onChange={(event) => {
                  setCsvMapping({ ...csvMapping, [field]: event.target.value || undefined });
                  setCsvPreview(null);
                }} value={csvMapping[field] || ""}>
                  <option value="">Do not map</option>{csvHeaders.map((header) => <option key={header} value={header}>{header}</option>)}
                </select>
              </div>)}
            </div>
            <div className="flex flex-wrap gap-3">
              <button className={secondaryButton} disabled={busy || !hasSelection || !csvMapping.business_name} onClick={() => void handlePreviewCsv()} type="button">Preview import</button>
              <button className={primaryButton} disabled={busy || !csvPreview || csvPreview.valid_rows === 0 || !hasSelection} onClick={() => void handleImportCsv()} type="button">{busy ? "Importing…" : "Import valid rows"}</button>
            </div>
            {csvPreview ? <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
              <h3 className="font-semibold text-slate-900">Import preview</h3>
              <dl className="mt-3 grid grid-cols-2 gap-3 text-sm sm:grid-cols-5">
                <div><dt className="text-slate-500">Rows</dt><dd className="font-semibold">{csvPreview.total_rows}</dd></div>
                <div><dt className="text-slate-500">Contactable</dt><dd className="font-semibold">{csvPreview.contactable_rows}</dd></div>
                <div><dt className="text-slate-500">No public contact</dt><dd className="font-semibold">{csvPreview.non_contactable_rows}</dd></div>
                <div><dt className="text-slate-500">Duplicates</dt><dd className="font-semibold">{csvPreview.duplicate_rows}</dd></div>
                <div><dt className="text-slate-500">Errors</dt><dd className="font-semibold">{csvPreview.failed_rows}</dd></div>
              </dl>
              {csvPreview.preview_rows.length ? <ul className="mt-3 max-h-48 divide-y divide-slate-200 overflow-auto border-t border-slate-200 text-sm">
                {csvPreview.preview_rows.map((row) => <li className="flex flex-wrap justify-between gap-2 py-2" key={row.row_number}>
                  <span>Row {row.row_number}: {row.business_name || "(missing business name)"}</span>
                  <span className={row.error ? "text-rose-700" : row.duplicate || row.skipped_reason ? "text-amber-800" : "text-emerald-800"}>{row.error || row.skipped_reason || (row.duplicate ? "Duplicate" : "Ready")}</span>
                </li>)}
              </ul> : null}
            </div> : null}
            {csvErrors.length ? <div className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800" role="alert">
              <p className="font-semibold">Rows needing attention</p>
              <ul className="mt-2 max-h-32 list-inside list-disc overflow-auto">{csvErrors.slice(0, 20).map((item) => <li key={`${item.row_number}-${item.error}`}>Row {item.row_number}: {item.error}</li>)}</ul>
            </div> : null}
          </div> : null}
        </section>
      </div>

      <section className={cardClass}>
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div><h2 className="text-lg font-semibold text-slate-950">Discovery job history</h2>
            <p className="mt-1 text-sm text-slate-600">Latest 50 OSM and CSV jobs for this workspace.</p></div>
          <button className={secondaryButton} disabled={busy} onClick={() => void reloadJobs()} type="button">Refresh jobs</button>
        </div>
        {jobs.length ? <div className="mt-5 space-y-3">
          {jobs.map((job) => {
            const isOsm = job.source === "OpenStreetMap Overpass";
            const legacyOsmCounts = isOsm && job.contactless_found == null;
            const contactlessCount = isOsm
              ? (job.contactless_found ?? job.contactless_skipped)
              : job.contactless_skipped;
            const businessesFound = legacyOsmCounts
              ? job.discovered_count + contactlessCount
              : job.discovered_count;
            return <article className="rounded-xl border border-slate-200 p-4" key={job.id}>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-2"><h3 className="font-semibold text-slate-900">{job.source}</h3><span className={`rounded-full border px-2.5 py-1 text-xs font-semibold ${statusClass(job.status)}`}>{job.status.replaceAll("_", " ")}</span>{job.was_cached ? <span className="text-xs text-slate-500">Cached result</span> : null}</div>
              {job.max_results ? <span className="text-xs text-slate-500">Requested maximum {job.max_results}</span> : null}
            </div>
            <dl className="mt-4 grid grid-cols-2 gap-3 text-sm sm:grid-cols-5">
              <div><dt className="text-slate-500">{isOsm ? "Businesses found" : "Contactable businesses found"}</dt><dd className="font-semibold">{businessesFound}{legacyOsmCounts ? <span className="ml-1 font-normal text-slate-500">(older run)</span> : null}</dd></div>
              <div><dt className="text-slate-500">{isOsm ? (legacyOsmCounts ? "No contact (skipped in older run)" : "Businesses without public contact") : "No public phone/email skipped"}</dt><dd className="font-semibold">{contactlessCount}</dd></div>
              <div><dt className="text-slate-500">Duplicates skipped</dt><dd className="font-semibold">{job.duplicates_skipped}</dd></div>
              <div><dt className="text-slate-500">New records imported</dt><dd className="font-semibold">{job.records_imported}</dd></div>
              <div><dt className="text-slate-500">Failed records</dt><dd className="font-semibold">{job.failed_records}</dd></div>
            </dl>
            <p className="mt-3 text-xs leading-5 text-slate-500">Started {formatDate(job.started_at)} · Finished {formatDate(job.finished_at)}</p>
            {job.error_message ? <p className="mt-2 text-sm text-rose-700">{job.error_message}</p> : null}
            </article>;
          })}
        </div> : <p className="mt-4 rounded-xl bg-slate-50 px-4 py-5 text-sm leading-6 text-slate-600">No discovery jobs yet. A small test search or first CSV import will appear here.</p>}
      </section>
    </div>
  </DashboardShell>;
}
