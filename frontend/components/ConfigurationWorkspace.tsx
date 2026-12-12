import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import {
  ConfigurationApiError,
  createCity, createCountry, createNiche, createRegion, createSavedSearch,
  deleteCity, deleteCountry, deleteNiche, deleteRegion, deleteSavedSearch,
  fetchConfigurationCatalog, listSavedSearches, previewConfiguration,
  replaceSavedSearch, setSavedSearchActive, updateCity, updateCountry,
  updateNiche, updateRegion,
  type Catalog, type Country, type CountryWrite, type Niche, type NicheWrite,
  type SavedSearch, type SearchPreview,
} from "../src/lib/configuration";

type Tab = "search" | "niches" | "locations";
type Notice = { kind: "success" | "error"; text: string };
type Action = <T,>(task: () => Promise<T>, successText: string) => Promise<T | null>;

const primaryButton = "inline-flex min-h-10 items-center justify-center rounded-lg bg-brand-primary px-4 py-2 text-sm font-semibold text-white transition-colors hover:bg-blue-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-primary focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60";
const secondaryButton = "inline-flex min-h-10 items-center justify-center rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-700 transition-colors hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-primary focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60";
const smallButton = "inline-flex min-h-9 items-center justify-center rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 transition-colors hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-primary focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60";
const inputClass = "mt-1.5 block min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-950 shadow-sm outline-none transition focus:border-brand-primary focus:ring-2 focus:ring-blue-100 disabled:cursor-not-allowed disabled:bg-slate-100";
const labelClass = "block text-sm font-medium text-slate-800";
const sectionClass = "rounded-2xl border border-slate-200 bg-white p-5 sm:p-6";

type SearchForm = {
  name: string; countryId: string; regionId: string; cityId: string; nicheId: string;
  selectedTerms: string[]; customKeyword: string;
};
type NicheForm = {
  name: string; slug: string; description: string; searchKeywords: string;
  alternativeTerms: string; businessCategories: string; osmTagFilters: string; qualificationCriteria: string; scoringRules: string; customFields: string;
};
type CountryForm = { name: string; code: string; defaultLanguage: string; searchConfiguration: string; overpassAreaId: string };

function errorMessage(error: unknown): string {
  if (error instanceof ConfigurationApiError) return error.message;
  if (error instanceof Error) return error.message;
  return "The request could not be completed. Check the connection and try again.";
}
function StatusTag({ active }: { active: boolean }) {
  return (
    <span className={active
      ? "inline-flex min-h-7 items-center gap-2 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 text-xs font-semibold text-emerald-800"
      : "inline-flex min-h-7 items-center gap-2 rounded-full border border-slate-200 bg-slate-100 px-2.5 text-xs font-semibold text-slate-600"}>
      <span aria-hidden="true" className={"h-1.5 w-1.5 rounded-full " + (active ? "bg-emerald-600" : "bg-slate-400")} />
      {active ? "Active" : "Inactive"}
    </span>
  );
}
function NoticeBar({ notice }: { notice: Notice | null }) {
  if (!notice) return null;
  return <div className={notice.kind === "error"
    ? "rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800"
    : "rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800"}
    role={notice.kind === "error" ? "alert" : "status"}>{notice.text}</div>;
}
function parseObject(raw: string, label: string): Record<string, unknown> {
  const value = raw.trim() ? JSON.parse(raw) : {};
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error(label + " must be a JSON object.");
  return value as Record<string, unknown>;
}
function parseObjectList(raw: string, label: string): Array<Record<string, unknown>> {
  const value = raw.trim() ? JSON.parse(raw) : [];
  if (!Array.isArray(value) || value.some((item) => !item || typeof item !== "object" || Array.isArray(item))) {
    throw new Error(label + " must be a JSON array of objects.");
  }
  return value as Array<Record<string, unknown>>;
}
function parseOsmTags(raw: string): Array<{ key: string; value: string }> {
  const value = parseObjectList(raw, "OpenStreetMap tag filters");
  return value.map((item) => {
    if (typeof item.key !== "string" || typeof item.value !== "string" || !item.key.trim() || !item.value.trim()) {
      throw new Error("Each OpenStreetMap tag filter needs a string key and value.");
    }
    return { key: item.key.trim(), value: item.value.trim() };
  });
}
function parseAreaId(raw: string): number | null {
  return parseAreaIds(raw)[0] ?? null;
}
function parseAreaIds(raw: string): number[] {
  const values = raw.split(/[\s,;]+/).map((value) => value.trim()).filter(Boolean);
  if (values.length > 20) throw new Error("Enter no more than 20 Overpass area IDs for one location.");
  const ids = values.map((value) => {
    const id = Number(value);
    if (!Number.isSafeInteger(id) || id <= 0) throw new Error("Each Overpass area ID must be a positive whole number.");
    return id;
  });
  return Array.from(new Set(ids));
}
function areaIdsText(ids: number[] | undefined, legacyId: number | null | undefined): string {
  const values = ids?.length ? ids : legacyId ? [legacyId] : [];
  return values.join(", ");
}
function linesToList(raw: string): string[] {
  return Array.from(new Set(raw.split(/\r?\n/).map((item) => item.trim()).filter(Boolean)));
}
function SectionHeading({ title, description }: { title: string; description?: string }) {
  return <div><h2 className="text-lg font-semibold text-slate-950">{title}</h2>
    {description ? <p className="mt-1 max-w-2xl text-sm leading-6 text-slate-600">{description}</p> : null}</div>;
}

export function ConfigurationWorkspace() {
  const [tab, setTab] = useState<Tab>("search");
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [savedSearches, setSavedSearches] = useState<SavedSearch[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<Notice | null>(null);

  const reload = useCallback(async () => {
    const [nextCatalog, nextSearches] = await Promise.all([fetchConfigurationCatalog(), listSavedSearches()]);
    setCatalog(nextCatalog);
    setSavedSearches(nextSearches);
  }, []);
  useEffect(() => {
    let mounted = true;
    Promise.all([fetchConfigurationCatalog(), listSavedSearches()])
      .then(([nextCatalog, nextSearches]) => {
        if (!mounted) return;
        setCatalog(nextCatalog);
        setSavedSearches(nextSearches);
      })
      .catch((error: unknown) => {
        if (mounted) setNotice({ kind: "error", text: errorMessage(error) });
      })
      .finally(() => { if (mounted) setLoading(false); });
    return () => { mounted = false; };
  }, []);

  const runAction = useCallback(async <T,>(action: () => Promise<T>, successText: string): Promise<T | null> => {
    setBusy(true);
    setNotice(null);
    try {
      const result = await action();
      await reload();
      setNotice({ kind: "success", text: successText });
      return result;
    } catch (error) {
      setNotice({ kind: "error", text: errorMessage(error) });
      return null;
    } finally {
      setBusy(false);
    }
  }, [reload]);
  const onError = useCallback((error: unknown) => {
    setNotice({ kind: "error", text: errorMessage(error) });
  }, []);

  const tabs: Array<{ id: Tab; label: string; description: string }> = [
    { id: "search", label: "Search setup", description: "Build and save a target" },
    { id: "niches", label: "Niche catalog", description: "Manage industries and lead fields" },
    { id: "locations", label: "Countries & locations", description: "Maintain the geography catalog" },
  ];

  return (
    <div className="space-y-7">
      <header className="max-w-3xl">
        <h1 className="text-3xl font-semibold tracking-tight text-slate-950 sm:text-4xl">Search configuration</h1>
        <p className="mt-3 text-base leading-7 text-slate-600">Choose where and what to target, then save reusable settings for the workspace.</p>
      </header>
      <NoticeBar notice={notice} />
      <div aria-label="Configuration sections" className="grid grid-cols-1 gap-2 border-b border-slate-200 sm:grid-cols-3" role="tablist">
        {tabs.map((item) => <button key={item.id} aria-controls={"configuration-panel-" + item.id}
          aria-selected={tab === item.id}
          className={tab === item.id
            ? "rounded-lg bg-blue-50 px-4 py-3 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-primary"
            : "rounded-lg px-4 py-3 text-left text-slate-600 transition-colors hover:bg-slate-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-primary"}
          id={"configuration-tab-" + item.id} onClick={() => setTab(item.id)} role="tab" type="button">
          <span className={"block text-sm font-semibold " + (tab === item.id ? "text-blue-900" : "text-slate-800")}>{item.label}</span>
          <span className="mt-0.5 block text-xs text-slate-600">{item.description}</span>
        </button>)}
      </div>
      {loading ? <div aria-busy="true" aria-label="Loading configuration" className="space-y-4">
        <div className="h-32 animate-pulse rounded-2xl bg-slate-200" />
        <div className="h-64 animate-pulse rounded-2xl bg-slate-200" />
      </div> : catalog ? (
        <div aria-labelledby={"configuration-tab-" + tab} id={"configuration-panel-" + tab} role="tabpanel" tabIndex={0}>
          {tab === "search"
            ? <SearchPanel busy={busy} catalog={catalog} onAction={runAction} onError={onError} savedSearches={savedSearches} />
            : tab === "niches"
              ? <NichePanel busy={busy} catalog={catalog} onAction={runAction} onError={onError} />
              : <LocationPanel busy={busy} catalog={catalog} onAction={runAction} onError={onError} />}
        </div>
      ) : <div className={sectionClass}>
        <h2 className="text-lg font-semibold text-slate-950">Configuration is unavailable</h2>
        <p className="mt-2 text-sm text-slate-600">Check that the local backend is running, then retry.</p>
        <button className={secondaryButton + " mt-4"} onClick={() => {
          setLoading(true); setNotice(null); reload().catch(onError).finally(() => setLoading(false));
        }} type="button">Retry connection</button>
      </div>}
    </div>
  );
}

function SearchPanel({ busy, catalog, onAction, onError, savedSearches }: {
  busy: boolean; catalog: Catalog; onAction: Action; onError: (error: unknown) => void; savedSearches: SavedSearch[];
}) {
  const [form, setForm] = useState<SearchForm>({
    name: "", countryId: "", regionId: "", cityId: "", nicheId: "", selectedTerms: [], customKeyword: "",
  });
  const [editingId, setEditingId] = useState<number | null>(null);
  const [preview, setPreview] = useState<SearchPreview | null>(null);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [deleteId, setDeleteId] = useState<number | null>(null);
  const activeCountries = catalog.countries.filter((item) => item.is_active);
  const activeNiches = catalog.niches.filter((item) => item.is_active);
  const country = catalog.countries.find((item) => String(item.id) === form.countryId);
  const region = country?.regions.find((item) => String(item.id) === form.regionId);
  const niche = catalog.niches.find((item) => String(item.id) === form.nicheId);
  const availableTerms = useMemo(() => niche
    ? Array.from(new Set([...(niche.search_keywords || []), ...(niche.alternative_terms || [])]))
    : [], [niche]);

  useEffect(() => {
    if (form.countryId || form.nicheId) return;
    const initialCountry = activeCountries.find((item) => item.code === "US") || activeCountries[0];
    const initialNiche = activeNiches.find((item) => item.slug === "cafes") || activeNiches[0];
    setForm((current) => ({ ...current, countryId: initialCountry ? String(initialCountry.id) : "", nicheId: initialNiche ? String(initialNiche.id) : "" }));
  }, [activeCountries, activeNiches, form.countryId, form.nicheId]);

  function setValue<K extends keyof SearchForm>(key: K, value: SearchForm[K]) {
    setForm((current) => ({ ...current, [key]: value }));
    setPreview(null);
  }
  function selectionPayload() {
    if (!form.countryId || !form.nicheId) return null;
    return {
      country_id: Number(form.countryId), niche_id: Number(form.nicheId),
      region_id: form.regionId ? Number(form.regionId) : null,
      city_id: form.cityId ? Number(form.cityId) : null,
      selected_terms: form.selectedTerms, custom_keyword: form.customKeyword.trim() || undefined,
    };
  }
  async function handlePreview() {
    const payload = selectionPayload();
    if (!payload) return;
    setPreviewBusy(true);
    try { setPreview(await previewConfiguration(payload)); }
    catch (error) { setPreview(null); onError(error); }
    finally { setPreviewBusy(false); }
  }
  async function handleSave(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const selection = selectionPayload();
    if (!selection) return;
    const payload = { ...selection, name: form.name.trim(), is_active: true };
    const saved = await onAction(
      () => editingId === null ? createSavedSearch(payload) : replaceSavedSearch(editingId, payload),
      editingId === null ? "Search configuration saved." : "Search configuration updated.",
    );
    if (saved) {
      setEditingId(null);
      setPreview({ query_text: saved.query_text, options: saved.options });
    }
  }
  function loadForEdit(item: SavedSearch) {
    setEditingId(item.id);
    setForm({
      name: item.name, countryId: item.country_id ? String(item.country_id) : "",
      regionId: item.region_id ? String(item.region_id) : "", cityId: item.city_id ? String(item.city_id) : "",
      nicheId: item.niche_id ? String(item.niche_id) : "", selectedTerms: item.options.selected_terms || [],
      customKeyword: item.options.custom_keyword || "",
    });
    setPreview({ query_text: item.query_text, options: item.options });
    setDeleteId(null);
  }
  function cancelEdit() {
    setEditingId(null);
    setForm((current) => ({ ...current, name: "", selectedTerms: [], customKeyword: "" }));
    setPreview(null);
  }
  const inactiveCountry = form.countryId ? catalog.countries.find((item) => String(item.id) === form.countryId && !item.is_active) : undefined;
  const inactiveNiche = form.nicheId ? catalog.niches.find((item) => String(item.id) === form.nicheId && !item.is_active) : undefined;

  return <div className="space-y-6">
    <div className="grid gap-6 xl:grid-cols-[minmax(0,1.1fr)_minmax(19rem,0.9fr)]">
      <section className={sectionClass}>
        <SectionHeading title={editingId === null ? "Build a search configuration" : "Edit saved configuration"}
          description="This creates a reusable, provider-neutral search definition. It does not start a scrape or contact a paid service." />
        <form className="mt-6 space-y-5" onSubmit={handleSave}>
          <div><label className={labelClass} htmlFor="search-name">Configuration name</label>
            <input autoComplete="off" className={inputClass} id="search-name" maxLength={140}
              onChange={(event) => setValue("name", event.target.value)} placeholder="For example, Los Angeles cafes" required value={form.name} /></div>
          <div className="grid gap-4 sm:grid-cols-2">
            <div><label className={labelClass} htmlFor="search-country">Country</label>
              <select className={inputClass} id="search-country" onChange={(event) => {
                setForm((current) => ({ ...current, countryId: event.target.value, regionId: "", cityId: "" }));
                setPreview(null);
              }} required value={form.countryId}>
                <option value="">Choose a country</option>
                {inactiveCountry ? <option value={inactiveCountry.id}>{inactiveCountry.name} / inactive</option> : null}
                {activeCountries.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
              </select></div>
            <div><label className={labelClass} htmlFor="search-niche">Niche</label>
              <select className={inputClass} id="search-niche" onChange={(event) => {
                setForm((current) => ({ ...current, nicheId: event.target.value, selectedTerms: [] }));
                setPreview(null);
              }} required value={form.nicheId}>
                <option value="">Choose a niche</option>
                {inactiveNiche ? <option value={inactiveNiche.id}>{inactiveNiche.name} / inactive</option> : null}
                {activeNiches.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
              </select></div>
            <div><label className={labelClass} htmlFor="search-region">State or region <span className="font-normal text-slate-500">(optional)</span></label>
              <select className={inputClass} disabled={!country} id="search-region" onChange={(event) => {
                setForm((current) => ({ ...current, regionId: event.target.value, cityId: "" }));
                setPreview(null);
              }} value={form.regionId}>
                <option value="">Any region</option>
                {(country?.regions || []).filter((item) => item.is_active).map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
              </select></div>
            <div><label className={labelClass} htmlFor="search-city">City <span className="font-normal text-slate-500">(optional)</span></label>
              <select className={inputClass} disabled={!region} id="search-city" onChange={(event) => setValue("cityId", event.target.value)} value={form.cityId}>
                <option value="">Any city</option>
                {(region?.cities || []).filter((item) => item.is_active).map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
              </select></div>
          </div>
          <fieldset>
            <legend className={labelClass}>Search keywords</legend>
            <p className="mt-1 text-xs leading-5 text-slate-500">Choose configured terms, then add an optional phrase of your own.</p>
            {niche && availableTerms.length > 0 ? <div className="mt-3 grid gap-2 sm:grid-cols-2">
              {availableTerms.map((term) => <label key={term} className="flex min-h-10 items-center gap-2 rounded-lg border border-slate-200 px-3 py-2 text-sm text-slate-700 hover:bg-slate-50">
                <input checked={form.selectedTerms.some((selected) => selected.toLocaleLowerCase() === term.toLocaleLowerCase())}
                  className="h-4 w-4 rounded border-slate-300 text-brand-primary focus:ring-brand-primary"
                  onChange={(event) => {
                    const next = event.target.checked ? [...form.selectedTerms, term]
                      : form.selectedTerms.filter((selected) => selected.toLocaleLowerCase() !== term.toLocaleLowerCase());
                    setValue("selectedTerms", next);
                  }} type="checkbox" />
                <span>{term}</span>
              </label>)}
            </div> : <p className="mt-3 rounded-lg bg-slate-50 px-3 py-3 text-sm text-slate-600">
              {niche ? "This niche has no configured terms yet. Add keywords in the Niche catalog." : "Choose a niche to see its terms."}
            </p>}
            <label className="mt-4 block text-sm font-medium text-slate-800" htmlFor="search-custom-keyword">Custom keyword</label>
            <input className={inputClass} id="search-custom-keyword" maxLength={160} onChange={(event) => setValue("customKeyword", event.target.value)}
              placeholder="Add one extra business term" value={form.customKeyword} />
          </fieldset>
          {inactiveCountry || inactiveNiche ? <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">
            This saved setup uses an inactive item. Re-enable it in its catalog before previewing or saving.
          </p> : null}
          <div className="flex flex-wrap gap-3">
            <button className={primaryButton} disabled={busy || previewBusy || !form.name.trim()} type="submit">
              {busy ? "Saving..." : editingId === null ? "Save configuration" : "Save changes"}
            </button>
            <button className={secondaryButton} disabled={busy || previewBusy || !form.countryId || !form.nicheId}
              onClick={() => void handlePreview()} type="button">{previewBusy ? "Building preview..." : "Preview configuration"}</button>
            {editingId !== null ? <button className={secondaryButton} disabled={busy} onClick={cancelEdit} type="button">Cancel edit</button> : null}
          </div>
        </form>
      </section>

      <section className={sectionClass}>
        <SectionHeading title="Configuration preview" description="Review the search phrase and saved targeting details before you continue." />
        {preview ? <div className="mt-5 space-y-5">
          <div><p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Constructed query</p>
            <p className="mt-2 rounded-lg bg-slate-50 px-4 py-3 font-mono text-sm leading-6 text-slate-800">{preview.query_text}</p></div>
          <dl className="grid grid-cols-2 gap-x-4 gap-y-3 border-t border-slate-100 pt-4 text-sm">
            <div><dt className="text-slate-500">Country</dt><dd className="mt-0.5 font-medium text-slate-900">{preview.options.country.name}</dd></div>
            <div><dt className="text-slate-500">Language</dt><dd className="mt-0.5 font-medium text-slate-900">{preview.options.country.default_language}</dd></div>
            <div><dt className="text-slate-500">Niche</dt><dd className="mt-0.5 font-medium text-slate-900">{preview.options.niche.name}</dd></div>
            <div><dt className="text-slate-500">Location</dt><dd className="mt-0.5 font-medium text-slate-900">{[preview.options.city?.name, preview.options.region?.name].filter(Boolean).join(", ") || "Any region"}</dd></div>
          </dl>
          {preview.options.niche.business_categories.length > 0 ? <div className="border-t border-slate-100 pt-4">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Business categories</p>
            <p className="mt-2 text-sm text-slate-700">{preview.options.niche.business_categories.join(", ")}</p>
          </div> : null}
        </div> : <p className="mt-5 rounded-lg bg-slate-50 px-4 py-5 text-sm leading-6 text-slate-600">
          Choose a country and niche, then preview to see the provider-neutral search configuration.
        </p>}
      </section>
    </div>

    <section className={sectionClass}>
      <SectionHeading title="Saved configurations" description="Saved entries stay in this workspace when you change the current targeting selection." />
      {savedSearches.length ? <ul className="mt-4 divide-y divide-slate-100">
        {savedSearches.map((item) => <li key={item.id} className="flex flex-col gap-3 py-4 sm:flex-row sm:items-start sm:justify-between">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2"><h3 className="font-semibold text-slate-900">{item.name}</h3><StatusTag active={item.is_active} /></div>
            <p className="mt-1 break-words text-sm text-slate-600">{item.query_text}</p>
            <p className="mt-1 text-xs text-slate-500">{[item.options.niche.name, item.options.city?.name, item.options.region?.name, item.options.country.name].filter(Boolean).join(" / ")}</p>
          </div>
          <div className="flex shrink-0 flex-wrap gap-2">
            <button className={smallButton} disabled={busy} onClick={() => loadForEdit(item)} type="button">Edit</button>
            <button className={smallButton} disabled={busy} onClick={() => {
              void onAction(() => setSavedSearchActive(item.id, !item.is_active), item.is_active ? "Saved configuration paused." : "Saved configuration activated.");
            }} type="button">{item.is_active ? "Pause" : "Activate"}</button>
            {deleteId === item.id ? <>
              <span className="self-center text-xs font-medium text-slate-600">Delete?</span>
              <button className={smallButton} disabled={busy} onClick={() => {
                void onAction(() => deleteSavedSearch(item.id), "Saved configuration deleted."); setDeleteId(null);
              }} type="button">Confirm</button>
              <button className={smallButton} onClick={() => setDeleteId(null)} type="button">Cancel</button>
            </> : <button className={smallButton} disabled={busy} onClick={() => setDeleteId(item.id)} type="button">Delete</button>}
          </div>
        </li>)}
      </ul> : <p className="mt-4 rounded-lg bg-slate-50 px-4 py-4 text-sm leading-6 text-slate-600">
        No saved configurations yet. Build a target above to keep a reusable country, location, and niche selection.
      </p>}
    </section>
  </div>;
}

const emptyNicheForm: NicheForm = {
  name: "", slug: "", description: "", searchKeywords: "", alternativeTerms: "",
  businessCategories: "", osmTagFilters: "[]", qualificationCriteria: "{}", scoringRules: "{}", customFields: "[]",
};
function NichePanel({ busy, catalog, onAction, onError }: {
  busy: boolean; catalog: Catalog; onAction: Action; onError: (error: unknown) => void;
}) {
  const [editingId, setEditingId] = useState<number | null>(null);
  const [form, setForm] = useState<NicheForm>(emptyNicheForm);
  const [filter, setFilter] = useState("");
  const [deleteId, setDeleteId] = useState<number | null>(null);
  const visibleNiches = catalog.niches.filter((item) => item.name.toLocaleLowerCase().includes(filter.toLocaleLowerCase())
    || item.slug.toLocaleLowerCase().includes(filter.toLocaleLowerCase()));

  function startEdit(item: Niche) {
    setEditingId(item.id);
    setForm({
      name: item.name, slug: item.slug, description: item.description || "",
      searchKeywords: (item.search_keywords || []).join("\n"), alternativeTerms: (item.alternative_terms || []).join("\n"),
      businessCategories: (item.business_categories || []).join("\n"),
      osmTagFilters: JSON.stringify(item.osm_tag_filters || [], null, 2),
      qualificationCriteria: JSON.stringify(item.qualification_criteria || {}, null, 2),
      scoringRules: JSON.stringify(item.scoring_rules || {}, null, 2),
      customFields: JSON.stringify(item.custom_fields || [], null, 2),
    });
  }
  function reset() { setEditingId(null); setForm(emptyNicheForm); }
  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    try {
      const payload: NicheWrite = {
        name: form.name.trim(), slug: form.slug.trim() || undefined, description: form.description.trim() || null,
        search_keywords: linesToList(form.searchKeywords), alternative_terms: linesToList(form.alternativeTerms),
        business_categories: linesToList(form.businessCategories),
        osm_tag_filters: parseOsmTags(form.osmTagFilters),
        qualification_criteria: parseObject(form.qualificationCriteria, "Lead qualification criteria"),
        scoring_rules: parseObject(form.scoringRules, "Lead scoring rules"),
        custom_fields: parseObjectList(form.customFields, "Custom lead fields"),
      };
      const saved = await onAction(() => editingId === null ? createNiche(payload) : updateNiche(editingId, payload),
        editingId === null ? "Niche created." : "Niche updated.");
      if (saved) reset();
    } catch (error) { onError(error); }
  }

  return <div className="grid gap-6 xl:grid-cols-[minmax(0,1.1fr)_minmax(20rem,0.9fr)]">
    <section className={sectionClass}>
      <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <SectionHeading title="Niche catalog" description="Edit discovery terms and qualification fields without changing leads already stored under a niche." />
        <div className="sm:w-56"><label className="sr-only" htmlFor="niche-filter">Filter niches</label>
          <input className={inputClass} id="niche-filter" onChange={(event) => setFilter(event.target.value)} placeholder="Filter niches" value={filter} /></div>
      </div>
      <ul className="mt-5 divide-y divide-slate-100">
        {visibleNiches.map((item) => <li key={item.id} className="py-4">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2"><h3 className="font-semibold text-slate-900">{item.name}</h3><StatusTag active={item.is_active} /></div>
              <p className="mt-1 text-sm leading-6 text-slate-600">{item.description || "No description provided."}</p>
              <p className="mt-1 text-xs text-slate-500">{(item.search_keywords || []).length} keywords / {(item.alternative_terms || []).length} alternative terms / {(item.custom_fields || []).length} custom fields</p>
            </div>
            <div className="flex shrink-0 flex-wrap gap-2">
              <button className={smallButton} disabled={busy} onClick={() => startEdit(item)} type="button">Edit</button>
              <button className={smallButton} disabled={busy} onClick={() => {
                void onAction(() => updateNiche(item.id, { is_active: !item.is_active }), item.is_active ? "Niche deactivated." : "Niche activated.");
              }} type="button">{item.is_active ? "Deactivate" : "Activate"}</button>
              {deleteId === item.id ? <>
                <span className="self-center text-xs text-slate-600">Delete unused?</span>
                <button className={smallButton} disabled={busy} onClick={() => {
                  void onAction(() => deleteNiche(item.id), "Unused niche deleted."); setDeleteId(null);
                }} type="button">Confirm</button>
                <button className={smallButton} onClick={() => setDeleteId(null)} type="button">Cancel</button>
              </> : <button className={smallButton} disabled={busy} onClick={() => setDeleteId(item.id)} type="button">Delete</button>}
            </div>
          </div>
        </li>)}
      </ul>
      {visibleNiches.length === 0 ? <p className="py-6 text-sm text-slate-600">No niches match that filter.</p> : null}
    </section>
    <section className={sectionClass}>
      <SectionHeading title={editingId === null ? "Add a niche" : "Edit niche"} description="List one term or category per line. JSON fields retain their full structure." />
      <form className="mt-5 space-y-4" onSubmit={handleSubmit}>
        <div><label className={labelClass} htmlFor="niche-name">Name</label>
          <input className={inputClass} id="niche-name" maxLength={100} onChange={(event) => setForm({ ...form, name: event.target.value })} required value={form.name} /></div>
        <div><label className={labelClass} htmlFor="niche-slug">Configuration key <span className="font-normal text-slate-500">(optional)</span></label>
          <input className={inputClass} id="niche-slug" maxLength={100} onChange={(event) => setForm({ ...form, slug: event.target.value })} placeholder="Created from the name when blank" value={form.slug} /></div>
        <div><label className={labelClass} htmlFor="niche-description">Description</label>
          <textarea className={inputClass + " min-h-20"} id="niche-description" maxLength={2000} onChange={(event) => setForm({ ...form, description: event.target.value })} value={form.description} /></div>
        <div><label className={labelClass} htmlFor="niche-keywords">Search keywords</label>
          <textarea className={inputClass + " min-h-24"} id="niche-keywords" onChange={(event) => setForm({ ...form, searchKeywords: event.target.value })} placeholder={"cafe\ncoffee shop"} value={form.searchKeywords} /></div>
        <div><label className={labelClass} htmlFor="niche-alternatives">Alternative business terms</label>
          <textarea className={inputClass + " min-h-24"} id="niche-alternatives" onChange={(event) => setForm({ ...form, alternativeTerms: event.target.value })} placeholder={"tea house\nespresso bar"} value={form.alternativeTerms} /></div>
        <div><label className={labelClass} htmlFor="niche-categories">Business categories</label>
          <textarea className={inputClass + " min-h-20"} id="niche-categories" onChange={(event) => setForm({ ...form, businessCategories: event.target.value })} value={form.businessCategories} /></div>
        <div><label className={labelClass} htmlFor="niche-osm-tags">OpenStreetMap tag filters (JSON array)</label>
          <textarea className={inputClass + " min-h-28 font-mono text-xs"} id="niche-osm-tags" onChange={(event) => setForm({ ...form, osmTagFilters: event.target.value })} placeholder={'[{"key":"amenity","value":"cafe"}]'} spellCheck={false} value={form.osmTagFilters} />
          <p className="mt-1 text-xs leading-5 text-slate-500">OSM coverage varies by category. Use exact key/value pairs; an empty list requires a keyword for discovery.</p></div>
        <div><label className={labelClass} htmlFor="niche-criteria">Lead qualification criteria (JSON)</label>
          <textarea className={inputClass + " min-h-28 font-mono text-xs"} id="niche-criteria" onChange={(event) => setForm({ ...form, qualificationCriteria: event.target.value })} spellCheck={false} value={form.qualificationCriteria} /></div>
        <div><label className={labelClass} htmlFor="niche-scoring-rules">Lead scoring rules (JSON)</label>
          <textarea className={inputClass + " min-h-36 font-mono text-xs"} id="niche-scoring-rules" onChange={(event) => setForm({ ...form, scoringRules: event.target.value })} placeholder="{}" spellCheck={false} value={form.scoringRules} />
          <p className="mt-1 text-xs leading-5 text-slate-500">Leave the default rules to use niche-specific weights. To customize, edit factor_points (website, public_email, public_phone, category_match, location_recorded, online_enquiry, booking_process, business_size_evidence, specific_opportunity, automation_benefit, cost_saving_potential) and potential_opportunities. Phone is the strongest single contact signal; automation benefit plus potential cost savings are the largest combined signal. Weights must total 100 or less; the dashboard converts them to a 1–10 score. Missing fields add no points and are never treated as negative. Opportunity ideas are not claims about a specific business.</p></div>
        <div><label className={labelClass} htmlFor="niche-custom-fields">Custom lead fields (JSON array)</label>
          <textarea className={inputClass + " min-h-28 font-mono text-xs"} id="niche-custom-fields" onChange={(event) => setForm({ ...form, customFields: event.target.value })} spellCheck={false} value={form.customFields} />
          <p className="mt-1 text-xs leading-5 text-slate-500">Each item needs a name. A type or options field can describe the field.</p></div>
        <div className="flex flex-wrap gap-3">
          <button className={primaryButton} disabled={busy || !form.name.trim()} type="submit">{busy ? "Saving..." : editingId === null ? "Add niche" : "Save niche"}</button>
          {editingId !== null ? <button className={secondaryButton} disabled={busy} onClick={reset} type="button">Cancel edit</button> : null}
        </div>
      </form>
    </section>
  </div>;
}

const emptyCountryForm: CountryForm = { name: "", code: "", defaultLanguage: "", searchConfiguration: "{}", overpassAreaId: "" };
function LocationPanel({ busy, catalog, onAction, onError }: {
  busy: boolean; catalog: Catalog; onAction: Action; onError: (error: unknown) => void;
}) {
  const [countryForm, setCountryForm] = useState<CountryForm>(emptyCountryForm);
  const [editingCountryId, setEditingCountryId] = useState<number | null>(null);
  const [locationCountryId, setLocationCountryId] = useState("");
  const [deleteCountryId, setDeleteCountryId] = useState<number | null>(null);
  const [regionForm, setRegionForm] = useState({ id: null as number | null, name: "", region_type: "state", overpassAreaId: "" });
  const [selectedRegionId, setSelectedRegionId] = useState("");
  const [deleteRegionId, setDeleteRegionId] = useState<number | null>(null);
  const [cityName, setCityName] = useState("");
  const [cityAreaId, setCityAreaId] = useState("");
  const [cityEditingId, setCityEditingId] = useState<number | null>(null);
  const [cityEditingName, setCityEditingName] = useState("");
  const [cityEditingAreaId, setCityEditingAreaId] = useState("");
  const [deleteCityId, setDeleteCityId] = useState<number | null>(null);

  useEffect(() => {
    if (locationCountryId) return;
    const initial = catalog.countries.find((item) => item.code === "US" && item.is_active)
      || catalog.countries.find((item) => item.is_active);
    if (initial) setLocationCountryId(String(initial.id));
  }, [catalog.countries, locationCountryId]);
  const selectedCountry = catalog.countries.find((item) => String(item.id) === locationCountryId);
  const regions = selectedCountry?.regions || [];
  const selectedRegion = regions.find((item) => String(item.id) === selectedRegionId);
  useEffect(() => {
    if (selectedRegionId && regions.some((item) => String(item.id) === selectedRegionId)) return;
    const firstActive = regions.find((item) => item.is_active);
    setSelectedRegionId(firstActive ? String(firstActive.id) : "");
  }, [regions, selectedRegionId]);

  function loadCountry(item: Country) {
    setEditingCountryId(item.id);
    setCountryForm({ name: item.name, code: item.code, defaultLanguage: item.default_language, searchConfiguration: JSON.stringify(item.search_configuration || {}, null, 2), overpassAreaId: areaIdsText(item.overpass_area_ids, item.overpass_area_id) });
  }
  function resetCountryForm() { setEditingCountryId(null); setCountryForm(emptyCountryForm); }

  async function handleCountrySubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    try {
      const payload: CountryWrite = {
        name: countryForm.name.trim(), code: countryForm.code.trim().toUpperCase(),
        default_language: countryForm.defaultLanguage.trim(),
        search_configuration: parseObject(countryForm.searchConfiguration, "Search configuration"),
        overpass_area_id: parseAreaId(countryForm.overpassAreaId),
        overpass_area_ids: parseAreaIds(countryForm.overpassAreaId),
      };
      const saved = await onAction(() => editingCountryId === null ? createCountry(payload) : updateCountry(editingCountryId, payload),
        editingCountryId === null ? "Country added." : "Country updated.");
      if (saved) {
        if (editingCountryId === null) setLocationCountryId(String(saved.id));
        resetCountryForm();
      }
    } catch (error) { onError(error); }
  }
  async function handleRegionSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedCountry) return;
    const saved = await onAction(() => regionForm.id === null
      ? createRegion(selectedCountry.id, { name: regionForm.name.trim(), region_type: regionForm.region_type, overpass_area_id: parseAreaId(regionForm.overpassAreaId), overpass_area_ids: parseAreaIds(regionForm.overpassAreaId) })
      : updateRegion(regionForm.id, { name: regionForm.name.trim(), region_type: regionForm.region_type, overpass_area_id: parseAreaId(regionForm.overpassAreaId), overpass_area_ids: parseAreaIds(regionForm.overpassAreaId) }),
    regionForm.id === null ? "Region added." : "Region updated.");
    if (saved) {
      setSelectedRegionId(String(saved.id));
      setRegionForm({ id: null, name: "", region_type: "state", overpassAreaId: "" });
    }
  }
  async function handleCitySubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedRegion) return;
    const saved = await onAction(() => createCity(selectedRegion.id, { name: cityName.trim(), overpass_area_id: parseAreaId(cityAreaId), overpass_area_ids: parseAreaIds(cityAreaId) }), "City added.");
    if (saved) { setCityName(""); setCityAreaId(""); }
  }

  return <div className="grid gap-6 xl:grid-cols-[minmax(20rem,0.8fr)_minmax(0,1.2fr)]">
    <div className="space-y-6">
      <section className={sectionClass}>
        <SectionHeading title={editingCountryId === null ? "Add a country" : "Edit country"} description="Country language and search settings are stored with the configuration." />
        <form className="mt-5 space-y-4" onSubmit={handleCountrySubmit}>
          <div><label className={labelClass} htmlFor="country-name">Country name</label>
            <input className={inputClass} id="country-name" maxLength={100} onChange={(event) => setCountryForm({ ...countryForm, name: event.target.value })} required value={countryForm.name} /></div>
          <div className="grid gap-4 sm:grid-cols-2">
            <div><label className={labelClass} htmlFor="country-code">Country code</label>
              <input className={inputClass} id="country-code" maxLength={3} onChange={(event) => setCountryForm({ ...countryForm, code: event.target.value.toUpperCase() })} placeholder="e.g. NZ" required value={countryForm.code} /></div>
            <div><label className={labelClass} htmlFor="country-language">Default language</label>
              <input className={inputClass} id="country-language" maxLength={35} onChange={(event) => setCountryForm({ ...countryForm, defaultLanguage: event.target.value })} placeholder="e.g. en-NZ" required value={countryForm.defaultLanguage} /></div>
          </div>
          <div><label className={labelClass} htmlFor="country-search-configuration">Search configuration (JSON)</label>
            <textarea className={inputClass + " min-h-28 font-mono text-xs"} id="country-search-configuration" onChange={(event) => setCountryForm({ ...countryForm, searchConfiguration: event.target.value })} spellCheck={false} value={countryForm.searchConfiguration} /></div>
          <div><label className={labelClass} htmlFor="country-area-id">Overpass area IDs <span className="font-normal text-slate-500">(optional, comma-separated)</span></label>
            <input className={inputClass} id="country-area-id" inputMode="text" onChange={(event) => setCountryForm({ ...countryForm, overpassAreaId: event.target.value })} placeholder="Set when discovering at country level" value={countryForm.overpassAreaId} />
            <p className="mt-1 text-xs text-slate-500">Enter one or more verified Overpass area IDs. For OSM boundary relations, the area ID is often the relation ID + 3,600,000,000; some relations do not generate an Overpass area.</p></div>
          <div className="flex flex-wrap gap-3">
            <button className={primaryButton} disabled={busy || !countryForm.name.trim() || !countryForm.code.trim()} type="submit">{busy ? "Saving..." : editingCountryId === null ? "Add country" : "Save country"}</button>
            {editingCountryId !== null ? <button className={secondaryButton} disabled={busy} onClick={resetCountryForm} type="button">Cancel edit</button> : null}
          </div>
        </form>
      </section>
      <section className={sectionClass}>
        <SectionHeading title="Country catalog" description="Deactivation preserves leads and saved targeting that already use a country." />
        <ul className="mt-4 divide-y divide-slate-100">
          {catalog.countries.map((item) => <li key={item.id} className="py-3">
            <div className="flex flex-wrap items-center gap-2">
              <button className="text-left font-semibold text-slate-900 underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-primary"
                onClick={() => setLocationCountryId(String(item.id))} type="button">{item.name} <span className="font-normal text-slate-500">({item.code})</span></button>
              <StatusTag active={item.is_active} />
            </div>
            <p className="mt-1 text-xs text-slate-500">{item.default_language} / {item.regions.length} regions</p>
            <div className="mt-2 flex flex-wrap gap-2">
              <button className={smallButton} disabled={busy} onClick={() => loadCountry(item)} type="button">Edit</button>
              <button className={smallButton} disabled={busy} onClick={() => {
                void onAction(() => updateCountry(item.id, { is_active: !item.is_active }), item.is_active ? "Country deactivated." : "Country activated.");
              }} type="button">{item.is_active ? "Deactivate" : "Activate"}</button>
              {deleteCountryId === item.id ? <>
                <span className="self-center text-xs text-slate-600">Delete unused?</span>
                <button className={smallButton} disabled={busy} onClick={() => {
                  void onAction(() => deleteCountry(item.id), "Unused country deleted."); setDeleteCountryId(null);
                }} type="button">Confirm</button>
                <button className={smallButton} onClick={() => setDeleteCountryId(null)} type="button">Cancel</button>
              </> : <button className={smallButton} disabled={busy} onClick={() => setDeleteCountryId(item.id)} type="button">Delete</button>}
            </div>
          </li>)}
        </ul>
      </section>
    </div>

    <section className={sectionClass}>
      <SectionHeading title="Regions and cities" description="Choose a country, then maintain its state or regional and city options." />
      <div className="mt-5"><label className={labelClass} htmlFor="locations-country">Country</label>
        <select className={inputClass} id="locations-country" onChange={(event) => {
          setLocationCountryId(event.target.value); setSelectedRegionId(""); setRegionForm({ id: null, name: "", region_type: "state", overpassAreaId: "" });
        }} value={locationCountryId}>
          <option value="">Choose a country</option>
          {catalog.countries.map((item) => <option key={item.id} value={item.id}>{item.name}{item.is_active ? "" : " / inactive"}</option>)}
        </select></div>

      {selectedCountry ? <div className="mt-6 space-y-6">
        <div className="rounded-lg bg-slate-50 px-4 py-3">
          <div className="flex flex-wrap items-center gap-2"><h3 className="font-semibold text-slate-900">{selectedCountry.name}</h3><StatusTag active={selectedCountry.is_active} /></div>
          <p className="mt-1 text-sm text-slate-600">Regions and cities inherit this country code and default language.</p>
        </div>
        <div className="grid gap-6 lg:grid-cols-[minmax(13rem,0.8fr)_minmax(0,1.2fr)]">
          <div><h3 className="text-sm font-semibold text-slate-900">Regions</h3>
            <ul className="mt-2 divide-y divide-slate-100 rounded-lg border border-slate-200">
              {regions.map((item) => <li key={item.id} className="p-3">
                <div className="flex items-start justify-between gap-2">
                  <button aria-pressed={selectedRegionId === String(item.id)}
                    className={"min-w-0 flex-1 text-left text-sm font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-primary " + (selectedRegionId === String(item.id) ? "text-blue-800" : "text-slate-700")}
                    onClick={() => { setSelectedRegionId(String(item.id)); setRegionForm({ id: null, name: "", region_type: "state", overpassAreaId: "" }); }} type="button">
                    <span className="block truncate">{item.name}</span><span className="mt-0.5 block text-xs font-normal text-slate-500">{item.region_type} / {item.cities.length} cities / area {areaIdsText(item.overpass_area_ids, item.overpass_area_id) || "not set"}</span>
                  </button>
                  <StatusTag active={item.is_active} />
                </div>
                <div className="mt-2 flex flex-wrap gap-2">
                  <button className={smallButton} disabled={busy} onClick={() => {
                    setSelectedRegionId(String(item.id)); setRegionForm({ id: item.id, name: item.name, region_type: item.region_type, overpassAreaId: areaIdsText(item.overpass_area_ids, item.overpass_area_id) });
                  }} type="button">Edit</button>
                  <button className={smallButton} disabled={busy} onClick={() => {
                    void onAction(() => updateRegion(item.id, { is_active: !item.is_active }), item.is_active ? "Region deactivated." : "Region activated.");
                  }} type="button">{item.is_active ? "Deactivate" : "Activate"}</button>
                  {deleteRegionId === item.id ? <>
                    <button className={smallButton} disabled={busy} onClick={() => {
                      void onAction(() => deleteRegion(item.id), "Unused region deleted."); setDeleteRegionId(null);
                    }} type="button">Confirm</button>
                    <button className={smallButton} onClick={() => setDeleteRegionId(null)} type="button">Cancel</button>
                  </> : <button className={smallButton} disabled={busy} onClick={() => setDeleteRegionId(item.id)} type="button">Delete</button>}
                </div>
              </li>)}
              {regions.length === 0 ? <li className="p-3 text-sm leading-6 text-slate-600">No regions yet. Add a state or region to make locations available for search.</li> : null}
            </ul>
          </div>
          <div>
            <h3 className="text-sm font-semibold text-slate-900">{regionForm.id === null ? "Add a region" : "Edit region"}</h3>
            <form className="mt-2 space-y-3" onSubmit={handleRegionSubmit}>
              <div><label className="block text-sm font-medium text-slate-800" htmlFor="region-name">Region or state name</label>
                <input className={inputClass + " mt-0"} id="region-name" maxLength={100} onChange={(event) => setRegionForm({ ...regionForm, name: event.target.value })} required value={regionForm.name} /></div>
              <div><label className="block text-sm font-medium text-slate-800" htmlFor="region-type">Region type</label>
                <select className={inputClass + " mt-0"} id="region-type" onChange={(event) => setRegionForm({ ...regionForm, region_type: event.target.value })} value={regionForm.region_type}>
                  <option value="state">State</option><option value="province">Province</option><option value="territory">Territory</option><option value="region">Region</option><option value="state_or_region">Other state or region</option>
                </select></div>
              <div><label className="block text-sm font-medium text-slate-800" htmlFor="region-area-id">Overpass area IDs <span className="font-normal text-slate-500">(optional, comma-separated)</span></label>
                <input className={inputClass + " mt-0"} id="region-area-id" inputMode="text" onChange={(event) => setRegionForm({ ...regionForm, overpassAreaId: event.target.value })} placeholder="Use for region-level discovery" value={regionForm.overpassAreaId} />
                <p className="mt-1 text-xs text-slate-500">Enter one or more verified area IDs. For OSM boundary relations, add 3,600,000,000 to the relation ID; some relations have no generated area.</p></div>
              <div className="flex flex-wrap gap-2">
                <button className={primaryButton} disabled={busy || !selectedCountry.is_active || !regionForm.name.trim()} type="submit">{busy ? "Saving..." : regionForm.id === null ? "Add region" : "Save region"}</button>
                {regionForm.id !== null ? <button className={secondaryButton} disabled={busy} onClick={() => setRegionForm({ id: null, name: "", region_type: "state", overpassAreaId: "" })} type="button">Cancel</button> : null}
              </div>
              {!selectedCountry.is_active ? <p className="text-xs text-amber-800">Activate this country to add or edit locations for search.</p> : null}
            </form>

            {selectedRegion ? <div className="mt-7 border-t border-slate-200 pt-5">
              <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="text-sm font-semibold text-slate-900">Cities in {selectedRegion.name}</h3><StatusTag active={selectedRegion.is_active} /></div>
              <form className="mt-3 flex flex-col gap-2 sm:flex-row" onSubmit={handleCitySubmit}>
                <label className="sr-only" htmlFor="city-name">New city name</label>
                <input className={inputClass + " mt-0"} id="city-name" maxLength={100} onChange={(event) => setCityName(event.target.value)} placeholder="New city name" required value={cityName} />
                <label className="sr-only" htmlFor="city-area-id">Overpass area ID</label>
                <input className={inputClass + " mt-0 sm:max-w-64"} id="city-area-id" inputMode="text" onChange={(event) => setCityAreaId(event.target.value)} placeholder="OSM area IDs, comma-separated" value={cityAreaId} />
                <button className={primaryButton} disabled={busy || !selectedRegion.is_active || !selectedCountry.is_active || !cityName.trim()} type="submit">{busy ? "Saving..." : "Add city"}</button>
              </form>
              {selectedRegion.cities.length ? <ul className="mt-4 divide-y divide-slate-100 border-t border-slate-100">
                {selectedRegion.cities.map((city) => <li key={city.id} className="py-3">
                  {cityEditingId === city.id ? <form className="flex flex-col gap-2 sm:flex-row" onSubmit={async (event) => {
                    event.preventDefault();
                    const updated = await onAction(() => updateCity(city.id, { name: cityEditingName.trim(), overpass_area_id: parseAreaId(cityEditingAreaId), overpass_area_ids: parseAreaIds(cityEditingAreaId) }), "City updated.");
                    if (updated) setCityEditingId(null);
                  }}>
                    <label className="sr-only" htmlFor={"city-edit-" + city.id}>City name</label>
                    <input className={inputClass + " mt-0"} id={"city-edit-" + city.id} onChange={(event) => setCityEditingName(event.target.value)} required value={cityEditingName} />
                    <label className="sr-only" htmlFor={"city-area-edit-" + city.id}>Overpass area ID</label>
                    <input className={inputClass + " mt-0 sm:max-w-64"} id={"city-area-edit-" + city.id} inputMode="text" onChange={(event) => setCityEditingAreaId(event.target.value)} placeholder="OSM area IDs, comma-separated" value={cityEditingAreaId} />
                    <button className={smallButton} disabled={busy} type="submit">Save</button>
                    <button className={smallButton} disabled={busy} onClick={() => setCityEditingId(null)} type="button">Cancel</button>
                  </form> : <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2"><span className="text-sm font-medium text-slate-800">{city.name}</span><StatusTag active={city.is_active} /><span className="text-xs text-slate-500">Area {areaIdsText(city.overpass_area_ids, city.overpass_area_id) || "not set"}</span></div>
                    <div className="flex flex-wrap gap-2">
                      <button className={smallButton} disabled={busy} onClick={() => { setCityEditingId(city.id); setCityEditingName(city.name); setCityEditingAreaId(areaIdsText(city.overpass_area_ids, city.overpass_area_id)); }} type="button">Edit</button>
                      <button className={smallButton} disabled={busy} onClick={() => {
                        void onAction(() => updateCity(city.id, { is_active: !city.is_active }), city.is_active ? "City deactivated." : "City activated.");
                      }} type="button">{city.is_active ? "Deactivate" : "Activate"}</button>
                      {deleteCityId === city.id ? <>
                        <button className={smallButton} disabled={busy} onClick={() => {
                          void onAction(() => deleteCity(city.id), "Unused city deleted."); setDeleteCityId(null);
                        }} type="button">Confirm</button>
                        <button className={smallButton} onClick={() => setDeleteCityId(null)} type="button">Cancel</button>
                      </> : <button className={smallButton} disabled={busy} onClick={() => setDeleteCityId(city.id)} type="button">Delete</button>}
                    </div>
                  </div>}
                </li>)}
              </ul> : <p className="mt-4 rounded-lg bg-slate-50 px-3 py-3 text-sm leading-6 text-slate-600">No cities yet. Add one above to make city-level targeting available.</p>}
            </div> : <p className="mt-5 rounded-lg bg-slate-50 px-3 py-3 text-sm leading-6 text-slate-600">Add or choose a region to manage its cities.</p>}
          </div>
        </div>
      </div> : <p className="mt-5 rounded-lg bg-slate-50 px-4 py-4 text-sm leading-6 text-slate-600">Add a country, or select one in the catalog to maintain its locations.</p>}
    </section>
  </div>;
}
