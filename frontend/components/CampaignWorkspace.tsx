import { FormEvent, useEffect, useMemo, useState } from "react";
import { DashboardShell } from "./DashboardShell";
import {
  addCampaignContacts,
  CampaignDetail,
  CampaignDraft,
  CampaignSummary,
  createCampaign,
  createCampaignDraft,
  CrmOptions,
  CrmSession,
  EligibleCampaignLead,
  fetchCampaign,
  fetchCampaigns,
  fetchCrmOptions,
  fetchCrmSession,
  fetchEligibleCampaignLeads,
  updateCampaignDraft,
} from "../src/lib/crm";

const panel = "rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6";
const field = "mt-1 min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-brand-primary focus:outline-none focus:ring-2 focus:ring-blue-100";
const button = "inline-flex min-h-10 items-center justify-center rounded-lg bg-brand-primary px-4 py-2 text-sm font-semibold text-white transition-colors hover:bg-blue-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-primary focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50";
const quietButton = "inline-flex min-h-10 items-center justify-center rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 transition-colors hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-primary focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50";

export function CampaignWorkspace() {
  const [session, setSession] = useState<CrmSession | null>(null);
  const [options, setOptions] = useState<CrmOptions | null>(null);
  const [campaigns, setCampaigns] = useState<CampaignSummary[]>([]);
  const [campaign, setCampaign] = useState<CampaignDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [createNiche, setCreateNiche] = useState("");
  const [countryId, setCountryId] = useState("");
  const [regionId, setRegionId] = useState("");
  const [cityId, setCityId] = useState("");
  const [nicheId, setNicheId] = useState("");
  const [search, setSearch] = useState("");
  const [eligible, setEligible] = useState<EligibleCampaignLead[]>([]);
  const [selected, setSelected] = useState<number[]>([]);

  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [draftLeadId, setDraftLeadId] = useState("");
  const [editingDraftId, setEditingDraftId] = useState<number | null>(null);

  const isManager = session?.user?.role === "administrator" || session?.user?.role === "manager";
  const regions = useMemo(() => options?.regions.filter((item) => !countryId || item.country_id === Number(countryId)) ?? [], [options, countryId]);
  const cities = useMemo(() => options?.cities.filter((item) => !regionId || item.region_id === Number(regionId)) ?? [], [options, regionId]);

  async function refreshCampaigns(selectId?: number) {
    const rows = await fetchCampaigns();
    setCampaigns(rows);
    const id = selectId ?? campaign?.id ?? rows[0]?.id;
    if (id) setCampaign(await fetchCampaign(id));
    else setCampaign(null);
  }

  useEffect(() => {
    let active = true;
    fetchCrmSession()
      .then(async (result) => {
        if (!active) return;
        setSession(result);
        if (!result.user) return;
        const [catalog, rows] = await Promise.all([fetchCrmOptions(), fetchCampaigns()]);
        if (!active) return;
        setOptions(catalog);
        setCampaigns(rows);
        if (rows.length) setCampaign(await fetchCampaign(rows[0].id));
      })
      .catch((reason: unknown) => {
        if (active) setError(reason instanceof Error ? reason.message : "Could not load campaign preparation.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, []);

  async function handleCreateCampaign(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true); setError(""); setNotice("");
    try {
      const created = await createCampaign({ name, description, niche_ids: createNiche ? [Number(createNiche)] : [] });
      setName(""); setDescription(""); setCreateNiche("");
      await refreshCampaigns(created.id);
      setNotice("Campaign created. It is in draft status and cannot send email from this CRM.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not create the campaign.");
    } finally { setBusy(false); }
  }

  async function handleSearchLeads() {
    setBusy(true); setError(""); setNotice(""); setSelected([]);
    try {
      const result = await fetchEligibleCampaignLeads({
        niche_id: nicheId ? Number(nicheId) : null,
        country_id: countryId ? Number(countryId) : null,
        region_id: regionId ? Number(regionId) : null,
        city_id: cityId ? Number(cityId) : null,
        q: search,
      }, 50);
      setEligible(result.items);
      if (!result.items.length) setNotice("No eligible public email addresses matched these filters. Suppressed and do-not-contact records are excluded.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not find campaign contacts.");
    } finally { setBusy(false); }
  }

  async function handleAddContacts() {
    if (!campaign || !selected.length) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const result = await addCampaignContacts(campaign.id, selected);
      await refreshCampaigns(campaign.id);
      setSelected([]);
      setNotice(`${result.added} contact${result.added === 1 ? "" : "s"} added; ${result.already_in_campaign} already in the campaign.`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not add those contacts.");
    } finally { setBusy(false); }
  }

  function editDraft(draft: CampaignDraft) {
    setEditingDraftId(draft.id); setSubject(draft.subject); setBody(draft.body); setDraftLeadId(draft.lead_id ? String(draft.lead_id) : "");
  }

  function startNewDraft() {
    setEditingDraftId(null); setSubject(""); setBody(""); setDraftLeadId("");
  }

  async function handleSaveDraft(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!campaign) return;
    setBusy(true); setError(""); setNotice("");
    try {
      if (editingDraftId !== null) await updateCampaignDraft(editingDraftId, { subject, body });
      else await createCampaignDraft(campaign.id, { subject, body, lead_id: draftLeadId ? Number(draftLeadId) : null });
      await refreshCampaigns(campaign.id);
      startNewDraft();
      setNotice("Draft saved. Review it manually before using it in any separate email tool.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not save this draft.");
    } finally { setBusy(false); }
  }

  if (loading) return <DashboardShell activePage="campaigns"><section className={panel} aria-live="polite">Loading email preparation…</section></DashboardShell>;
  if (!session?.user) return (
    <DashboardShell activePage="campaigns">
      <section className={panel}>
        <p className="text-xs font-semibold uppercase tracking-wide text-brand-primary">Phase 9</p>
        <h1 className="mt-2 text-3xl font-semibold tracking-tight">Email preparation</h1>
        <p className="mt-3 max-w-2xl text-sm leading-6 text-slate-600">Sign in to the CRM first. Your login is shared with the Sales CRM workspace.</p>
        <a className={`${button} mt-5`} href="/sales">Open Sales CRM sign in</a>
      </section>
    </DashboardShell>
  );

  return (
    <DashboardShell activePage="campaigns">
      <div className="space-y-6">
        <header>
          <p className="text-xs font-semibold uppercase tracking-wide text-brand-primary">Phase 9</p>
          <h1 className="mt-2 text-3xl font-semibold tracking-tight text-slate-950">Email preparation</h1>
          <p className="mt-3 max-w-3xl text-sm leading-6 text-slate-600">Organize public business email contacts and write campaign drafts. This workspace does not send email.</p>
        </header>

        {error ? <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">{error}</div> : null}
        {notice ? <div role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">{notice}</div> : null}

        {isManager ? (
          <section className={panel}>
            <h2 className="text-lg font-semibold">Create a campaign</h2>
            <p className="mt-1 text-sm text-slate-600">A campaign is a working list and draft folder. Creating one will not contact businesses.</p>
            <form className="mt-4 grid gap-4 md:grid-cols-2" onSubmit={handleCreateCampaign}>
              <label className="text-sm font-medium">Campaign name<input className={field} maxLength={150} required value={name} onChange={(event) => setName(event.target.value)} /></label>
              <label className="text-sm font-medium">Niche (optional)<select className={field} value={createNiche} onChange={(event) => setCreateNiche(event.target.value)}><option value="">Any niche</option>{options?.niches.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
              <label className="text-sm font-medium md:col-span-2">Description<textarea className={field} rows={2} maxLength={2000} value={description} onChange={(event) => setDescription(event.target.value)} /></label>
              <div><button className={button} disabled={busy || name.trim().length < 2}>Create campaign</button></div>
            </form>
          </section>
        ) : null}

        <section className={panel}>
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div><h2 className="text-lg font-semibold">Campaigns</h2><p className="mt-1 text-sm text-slate-600">Select a campaign to manage its contact list and saved drafts.</p></div>
            <button className={quietButton} type="button" onClick={() => refreshCampaigns()} disabled={busy}>Refresh</button>
          </div>
          {campaigns.length ? (
            <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              {campaigns.map((item) => (
                <button key={item.id} type="button" onClick={async () => { setBusy(true); setError(""); try { setCampaign(await fetchCampaign(item.id)); } catch (reason) { setError(reason instanceof Error ? reason.message : "Could not open campaign."); } finally { setBusy(false); } }} className={`rounded-xl border p-4 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-primary ${campaign?.id === item.id ? "border-blue-300 bg-blue-50" : "border-slate-200 hover:bg-slate-50"}`}>
                  <span className="font-semibold text-slate-900">{item.name}</span>
                  <span className="mt-2 block text-xs text-slate-500">{item.status} · {item.contact_count} contacts · {item.draft_count} drafts</span>
                </button>
              ))}
            </div>
          ) : <p className="mt-4 rounded-lg bg-slate-50 p-4 text-sm text-slate-600">No campaigns yet. An administrator or manager can create the first one.</p>}
        </section>

        {campaign ? <>
          <section className={panel}>
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div><p className="text-xs font-semibold uppercase tracking-wide text-slate-500">{campaign.status}</p><h2 className="mt-1 text-xl font-semibold">{campaign.name}</h2><p className="mt-1 text-sm text-slate-600">{campaign.description || "No description added."}</p></div>
              <div className="rounded-xl bg-slate-50 px-4 py-3 text-sm"><span className="font-semibold">{campaign.contact_count}</span> contacts <span className="mx-2 text-slate-300">·</span> <span className="font-semibold">{campaign.draft_count}</span> drafts</div>
            </div>
            <p className="mt-4 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm leading-5 text-amber-900">Only public business email addresses are eligible. Suppressed and Do Not Contact records are excluded again by the server when contacts are added. There is no send action here.</p>
            {campaign.niches.length ? <p className="mt-3 text-xs text-slate-500">Niches: {campaign.niches.map((item) => item.name).join(", ")}</p> : null}
          </section>

          {isManager ? <section className={panel}>
            <h2 className="text-lg font-semibold">Find campaign contacts</h2>
            <p className="mt-1 text-sm text-slate-600">Choose filters, review the eligible public email addresses, then add selected businesses.</p>
            <div className="mt-4 grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
              <label className="text-sm font-medium">Country<select className={field} value={countryId} onChange={(event) => { setCountryId(event.target.value); setRegionId(""); setCityId(""); }}><option value="">All countries</option>{options?.countries.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
              <label className="text-sm font-medium">Region<select className={field} value={regionId} onChange={(event) => { setRegionId(event.target.value); setCityId(""); }}><option value="">All regions</option>{regions.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
              <label className="text-sm font-medium">City<select className={field} value={cityId} onChange={(event) => setCityId(event.target.value)}><option value="">All cities</option>{cities.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
              <label className="text-sm font-medium">Niche<select className={field} value={nicheId} onChange={(event) => setNicheId(event.target.value)}><option value="">All niches</option>{options?.niches.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
              <label className="text-sm font-medium">Business search<input className={field} value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Name or category" /></label>
            </div>
            <div className="mt-4 flex flex-wrap gap-3"><button className={button} type="button" disabled={busy} onClick={handleSearchLeads}>Find eligible emails</button><button className={quietButton} type="button" disabled={busy || !selected.length} onClick={handleAddContacts}>Add selected ({selected.length})</button><span className="self-center text-xs text-slate-500">Up to 50 shown per search.</span></div>
            {eligible.length ? <div className="mt-5 overflow-x-auto rounded-xl border border-slate-200"><table className="min-w-full divide-y divide-slate-200 text-left text-sm"><thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500"><tr><th className="px-4 py-3">Select</th><th className="px-4 py-3">Business</th><th className="px-4 py-3">Public email</th><th className="px-4 py-3">Location</th><th className="px-4 py-3">Score</th></tr></thead><tbody className="divide-y divide-slate-100">{eligible.map((lead) => <tr key={lead.id}><td className="px-4 py-3"><input aria-label={`Select ${lead.business_name}`} type="checkbox" checked={selected.includes(lead.id)} onChange={(event) => setSelected((current) => event.target.checked ? [...current, lead.id] : current.filter((id) => id !== lead.id))} /></td><td className="px-4 py-3 font-medium">{lead.business_name}<span className="block text-xs text-slate-500">{lead.niche || "Niche not set"}</span></td><td className="px-4 py-3">{lead.email}</td><td className="px-4 py-3 text-slate-600">{[lead.city, lead.region, lead.country].filter(Boolean).join(", ") || "Location not set"}</td><td className="px-4 py-3">{lead.score}/10</td></tr>)}</tbody></table></div> : null}
          </section> : null}

          <section className={panel}>
            <div className="flex flex-wrap items-start justify-between gap-4"><div><h2 className="text-lg font-semibold">Saved email drafts</h2><p className="mt-1 text-sm text-slate-600">Drafts are stored for review and manual use. No delivery, tracking, or sending service is connected.</p></div><button type="button" className={quietButton} onClick={startNewDraft}>New draft</button></div>
            {campaign.drafts.length ? <div className="mt-4 grid gap-3 md:grid-cols-2">{campaign.drafts.map((draft) => <article key={draft.id} className="rounded-xl border border-slate-200 p-4"><p className="text-xs uppercase tracking-wide text-slate-500">{draft.lead_id ? campaign.contacts.find((item) => item.lead_id === draft.lead_id)?.business_name || "Personalized draft" : "Campaign template"}</p><h3 className="mt-1 font-semibold">{draft.subject}</h3><p className="mt-2 line-clamp-3 whitespace-pre-wrap text-sm text-slate-600">{draft.body}</p><button className={`${quietButton} mt-3`} type="button" onClick={() => editDraft(draft)}>Edit draft</button></article>)}</div> : <p className="mt-4 text-sm text-slate-500">No drafts saved for this campaign.</p>}
            {campaign.drafts_truncated ? <p className="mt-3 text-xs text-slate-500">Showing the latest 100 drafts.</p> : null}
            <form className="mt-6 grid gap-4 border-t border-slate-200 pt-5" onSubmit={handleSaveDraft}>
              <div className="flex items-center justify-between gap-3"><h3 className="font-semibold">{editingDraftId === null ? "Write a draft" : "Edit saved draft"}</h3>{editingDraftId !== null ? <button type="button" className={quietButton} onClick={startNewDraft}>Cancel edit</button> : null}</div>
              <label className="text-sm font-medium">Personalize for (optional)<select className={field} value={draftLeadId} disabled={editingDraftId !== null} onChange={(event) => setDraftLeadId(event.target.value)}><option value="">Campaign-wide template</option>{campaign.contacts.filter((contact) => contact.email).map((contact) => <option key={contact.lead_id} value={contact.lead_id}>{contact.business_name} — {contact.email}</option>)}</select></label>
              <label className="text-sm font-medium">Subject<input className={field} value={subject} required maxLength={500} onChange={(event) => setSubject(event.target.value)} placeholder="A short, relevant subject" /></label>
              <label className="text-sm font-medium">Email body<textarea className={field} rows={8} value={body} required maxLength={10000} onChange={(event) => setBody(event.target.value)} placeholder="Write a concise, accurate message. Do not imply a prior relationship." /></label>
              <div><button className={button} disabled={busy}>Save draft</button></div>
            </form>
          </section>
        </> : null}
      </div>
    </DashboardShell>
  );
}
