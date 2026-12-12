import { useEffect, useState, type FormEvent } from "react";
import {
  LEAD_STATUSES,
  addCrmLeadNote,
  assignCrmLead,
  bulkUpdateCrmLeadStatus,
  completeCrmReminder,
  createCrmTeamMember,
  exportCrmLeads,
  fetchCrmDashboard,
  fetchCrmLead,
  fetchCrmLeads,
  fetchCrmOptions,
  fetchCrmSession,
  fetchCrmTeam,
  loginToCrm,
  logoutFromCrm,
  scheduleCrmFollowUp,
  setupCrmAdministrator,
  updateCrmLeadStatus,
  updateCrmTeamMember,
  type CrmFilters,
  type CrmLead,
  type CrmLeadDetail,
  type CrmOptions,
  type CrmSession,
  type CrmUser,
  type DashboardMetrics,
  type LeadStatus,
  type UserRole,
} from "../src/lib/crm";

const panel = "rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6";
const field = "block min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-950 shadow-sm outline-none transition focus:border-brand-primary focus:ring-2 focus:ring-blue-100";
const label = "block text-sm font-medium text-slate-800";
const button = "inline-flex min-h-10 items-center justify-center rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-semibold text-slate-700 transition hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-primary focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60";
const primary = "inline-flex min-h-10 items-center justify-center rounded-lg bg-brand-primary px-4 py-2 text-sm font-semibold text-white transition hover:bg-blue-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-primary focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60";
const emptyFilters: CrmFilters = {
  q: "",
  country_id: null,
  region_id: null,
  city_id: null,
  niche_id: null,
  score_min: null,
  score_max: null,
  contact_filter: "all",
  status: "",
  source_id: null,
  sort: "score",
  direction: "desc",
};
const pageSize = 50;

function messageFrom(error: unknown): string {
  return error instanceof Error ? error.message : "The CRM request could not be completed.";
}

function dateLabel(value: string | null | undefined): string {
  if (!value) return "Not recorded";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "Not recorded" : date.toLocaleString();
}

function safeExternalUrl(value: string | null | undefined): string | null {
  if (!value) return null;
  const candidate = /^[a-z][a-z\d+.-]*:/i.test(value) ? value : "https://" + value;
  try {
    const parsed = new URL(candidate);
    return parsed.protocol === "http:" || parsed.protocol === "https:" ? parsed.href : null;
  } catch {
    return null;
  }
}

function roleLabel(role: UserRole): string {
  if (role === "administrator") return "Administrator";
  if (role === "manager") return "Manager";
  return "Team member";
}

function emailStatusLabel(value: string): string {
  if (value === "valid") return "Validation: valid syntax and domain";
  if (value === "invalid") return "Validation: invalid";
  if (value === "risky") return "Validation: risky";
  if (value === "not_checked") return "Not checked";
  return "Validation: " + value.replaceAll("_", " ");
}

function Metric({ label: title, value, note }: { label: string; value: number; note?: string }) {
  return (
    <div className="min-w-0 bg-white p-4 sm:p-5">
      <dt className="text-xs font-medium leading-5 text-slate-500">{title}</dt>
      <dd className="mt-1 text-2xl font-semibold tabular-nums tracking-tight text-slate-950">{value.toLocaleString()}</dd>
      {note ? <p className="mt-1 text-xs leading-5 text-slate-500">{note}</p> : null}
    </div>
  );
}

function SignInPanel({
  setupRequired,
  onSignedIn,
}: {
  setupRequired: boolean;
  onSignedIn: (user: CrmUser) => void;
}) {
  const [displayName, setDisplayName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const result = setupRequired
        ? await setupCrmAdministrator({ display_name: displayName, email, password })
        : await loginToCrm({ email, password });
      onSignedIn(result.user);
    } catch (actionError) {
      setError(messageFrom(actionError));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="mx-auto max-w-xl">
      <header className="mb-6">
        <h1 className="text-3xl font-semibold tracking-tight text-slate-950">
          {setupRequired ? "Set up your CRM administrator" : "Sign in to the sales workspace"}
        </h1>
        <p className="mt-3 max-w-prose text-sm leading-6 text-slate-600">
          {setupRequired
            ? "Create the first administrator account for this local workspace. Use a strong password of at least 12 characters."
            : "Sign in with your CRM team account to view leads and sales activity."}
        </p>
      </header>
      <form className={panel + " space-y-4"} onSubmit={submit}>
        {setupRequired ? (
          <div>
            <label className={label} htmlFor="crm-display-name">Your name</label>
            <input autoComplete="name" className={field + " mt-1.5"} id="crm-display-name" maxLength={120} minLength={2} onChange={(event) => setDisplayName(event.target.value)} required value={displayName} />
          </div>
        ) : null}
        <div>
          <label className={label} htmlFor="crm-email">Email</label>
          <input autoComplete="username" className={field + " mt-1.5"} id="crm-email" maxLength={255} onChange={(event) => setEmail(event.target.value)} required type="email" value={email} />
        </div>
        <div>
          <label className={label} htmlFor="crm-password">{setupRequired ? "Administrator password" : "Password"}</label>
          <input autoComplete={setupRequired ? "new-password" : "current-password"} className={field + " mt-1.5"} id="crm-password" maxLength={256} minLength={setupRequired ? 12 : 1} onChange={(event) => setPassword(event.target.value)} required type="password" value={password} />
          {setupRequired ? <p className="mt-1.5 text-xs leading-5 text-slate-500">At least 12 characters. This password is stored as a salted password hash.</p> : null}
        </div>
        {error ? <p className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm leading-5 text-rose-800" role="alert">{error}</p> : null}
        <button className={primary} disabled={busy} type="submit">
          {busy ? "Please wait…" : setupRequired ? "Create administrator" : "Sign in"}
        </button>
      </form>
    </section>
  );
}

export function SalesCRMWorkspace() {
  const [session, setSession] = useState<CrmSession | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    fetchCrmSession()
      .then((result) => { if (active) setSession(result); })
      .catch((loadError: unknown) => { if (active) setError(messageFrom(loadError)); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  if (loading) {
    return <section aria-live="polite" className={panel}><p className="text-sm text-slate-600">Preparing the sales workspace…</p></section>;
  }
  if (error && !session) {
    return <section className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm leading-6 text-rose-800" role="alert">{error} Make sure the Phase 8 database migration has been applied, then refresh this page.</section>;
  }
  if (!session?.user) {
    return <SignInPanel
      setupRequired={session?.setup_required ?? false}
      onSignedIn={(user) => setSession({ setup_required: false, user })}
    />;
  }
  return (
    <SalesWorkspace
      currentUser={session.user}
      onSignOut={async () => {
        try {
          await logoutFromCrm();
          setSession({ setup_required: false, user: null });
        } catch (logoutError) {
          setError(messageFrom(logoutError));
        }
      }}
    />
  );
}

function SalesWorkspace({ currentUser, onSignOut }: { currentUser: CrmUser; onSignOut: () => Promise<void> }) {
  const [metrics, setMetrics] = useState<DashboardMetrics | null>(null);
  const [options, setOptions] = useState<CrmOptions | null>(null);
  const [team, setTeam] = useState<CrmUser[]>([]);
  const [leads, setLeads] = useState<CrmLead[]>([]);
  const [total, setTotal] = useState(0);
  const [draftFilters, setDraftFilters] = useState<CrmFilters>({ ...emptyFilters });
  const [appliedFilters, setAppliedFilters] = useState<CrmFilters>({ ...emptyFilters });
  const [page, setPage] = useState(0);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [bulkStatus, setBulkStatus] = useState<LeadStatus>("contact_attempted");
  const [selectedLeadId, setSelectedLeadId] = useState<number | null>(null);
  const [detail, setDetail] = useState<CrmLeadDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [actionBusy, setActionBusy] = useState(false);
  const [busyLeadId, setBusyLeadId] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [noteDraft, setNoteDraft] = useState("");
  const [followUpDue, setFollowUpDue] = useState("");
  const [followUpNote, setFollowUpNote] = useState("");
  const [newMember, setNewMember] = useState({ display_name: "", email: "", role: "team_member" as UserRole, temporary_password: "" });
  const [teamDrafts, setTeamDrafts] = useState<Record<number, { role: UserRole; is_active: boolean }>>({});

  async function reload(query: CrmFilters, targetPage: number) {
    setLoading(true);
    setError("");
    try {
      const [dashboard, list] = await Promise.all([
        fetchCrmDashboard(),
        fetchCrmLeads(query, pageSize, targetPage * pageSize),
      ]);
      setMetrics(dashboard);
      setLeads(list.items);
      setTotal(list.total);
      setPage(targetPage);
      setSelected(new Set());
    } catch (loadError) {
      setError(messageFrom(loadError));
    } finally {
      setLoading(false);
    }
  }

  async function loadDirectory() {
    try {
      const [filterOptions, members] = await Promise.all([fetchCrmOptions(), fetchCrmTeam()]);
      setOptions(filterOptions);
      setTeam(members);
    } catch (loadError) {
      setError(messageFrom(loadError));
    }
  }

  useEffect(() => {
    void reload(emptyFilters, 0);
    void loadDirectory();
  }, []);

  async function openLead(leadId: number) {
    setSelectedLeadId(leadId);
    setDetail(null);
    setError("");
    try {
      setDetail(await fetchCrmLead(leadId));
    } catch (loadError) {
      setError(messageFrom(loadError));
    }
  }

  async function refreshDetail(leadId = selectedLeadId) {
    if (leadId === null) return;
    try {
      setDetail(await fetchCrmLead(leadId));
    } catch (loadError) {
      setError(messageFrom(loadError));
    }
  }

  async function applyFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setAppliedFilters({ ...draftFilters });
    await reload(draftFilters, 0);
  }

  async function changeStatus(leadId: number, status: LeadStatus) {
    setBusyLeadId(leadId);
    setError("");
    setNotice("");
    try {
      await updateCrmLeadStatus(leadId, status);
      setNotice("Lead status updated and recorded in activity history.");
      await Promise.all([reload(appliedFilters, page), refreshDetail(leadId)]);
    } catch (actionError) {
      setError(messageFrom(actionError));
    } finally {
      setBusyLeadId(null);
    }
  }

  async function applyBulkStatus() {
    if (selected.size === 0) return;
    setActionBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await bulkUpdateCrmLeadStatus([...selected], bulkStatus);
      setNotice(result.updated.toLocaleString() + " leads updated to " + result.status_label + ".");
      await reload(appliedFilters, page);
    } catch (actionError) {
      setError(messageFrom(actionError));
    } finally {
      setActionBusy(false);
    }
  }

  function toggleLead(leadId: number) {
    setSelected((previous) => {
      const next = new Set(previous);
      if (next.has(leadId)) next.delete(leadId);
      else next.add(leadId);
      return next;
    });
  }

  function togglePageSelection() {
    const currentPageIds = leads.map((lead) => lead.id);
    const allSelected = currentPageIds.length > 0 && currentPageIds.every((id) => selected.has(id));
    setSelected((previous) => {
      const next = new Set(previous);
      if (allSelected) currentPageIds.forEach((id) => next.delete(id));
      else currentPageIds.forEach((id) => next.add(id));
      return next;
    });
  }

  async function downloadCsv() {
    setActionBusy(true);
    setError("");
    try {
      const exportFilters = { ...appliedFilters, sort: "score" as const, direction: "desc" as const };
      const blob = await exportCrmLeads(exportFilters);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      const nicheName = options?.niches.find((item) => item.id === appliedFilters.niche_id)?.name || "all-niches";
      const nicheSlug = nicheName.normalize("NFKD").toLocaleLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "leads";
      const contactLabels = {
        all: "all businesses",
        any: "businesses with any public contact",
        phone: "businesses with a public phone number",
        email: "businesses with a public email",
        email_only: "email-only businesses",
        both: "businesses with both phone and email",
        none: "businesses without listed contact details",
      } as const;
      anchor.download = `business-automation-labs-${nicheSlug}-${appliedFilters.contact_filter}-leads.csv`;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      setNotice(`${contactLabels[appliedFilters.contact_filter]} for ${nicheName} exported to CSV, highest priority first.`);
    } catch (actionError) {
      setError(messageFrom(actionError));
    } finally {
      setActionBusy(false);
    }
  }

  async function saveNote(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!detail || !noteDraft.trim()) return;
    setActionBusy(true);
    setError("");
    try {
      await addCrmLeadNote(detail.id, noteDraft.trim());
      setNoteDraft("");
      await refreshDetail(detail.id);
      setNotice("Note saved to the lead activity history.");
    } catch (actionError) {
      setError(messageFrom(actionError));
    } finally {
      setActionBusy(false);
    }
  }

  async function saveFollowUp(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!detail || !followUpDue) return;
    setActionBusy(true);
    setError("");
    try {
      await scheduleCrmFollowUp(detail.id, {
        due_at: new Date(followUpDue).toISOString(),
        notes: followUpNote.trim(),
      });
      setFollowUpDue("");
      setFollowUpNote("");
      await refreshDetail(detail.id);
      setNotice("Follow-up reminder saved.");
    } catch (actionError) {
      setError(messageFrom(actionError));
    } finally {
      setActionBusy(false);
    }
  }

  async function saveAssignment(leadId: number, userId: number) {
    setActionBusy(true);
    setError("");
    try {
      await assignCrmLead(leadId, userId);
      await Promise.all([reload(appliedFilters, page), refreshDetail(leadId)]);
      setNotice("Lead assignment updated and recorded.");
    } catch (actionError) {
      setError(messageFrom(actionError));
    } finally {
      setActionBusy(false);
    }
  }

  async function markReminderComplete(reminderId: number) {
    setActionBusy(true);
    setError("");
    try {
      await completeCrmReminder(reminderId);
      await refreshDetail();
      setNotice("Follow-up marked complete.");
    } catch (actionError) {
      setError(messageFrom(actionError));
    } finally {
      setActionBusy(false);
    }
  }

  async function addTeamMember(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setActionBusy(true);
    setError("");
    setNotice("");
    try {
      await createCrmTeamMember(newMember);
      setNewMember({ display_name: "", email: "", role: "team_member", temporary_password: "" });
      setTeam(await fetchCrmTeam());
      setNotice("Team account created. Share its temporary password through a trusted channel.");
    } catch (actionError) {
      setError(messageFrom(actionError));
    } finally {
      setActionBusy(false);
    }
  }

  function teamDraft(user: CrmUser) {
    return teamDrafts[user.id] || { role: user.role, is_active: user.is_active };
  }

  function patchTeamDraft(user: CrmUser, patch: Partial<{ role: UserRole; is_active: boolean }>) {
    setTeamDrafts((previous) => ({ ...previous, [user.id]: { ...teamDraft(user), ...patch } }));
  }

  async function saveTeamMember(user: CrmUser) {
    setActionBusy(true);
    setError("");
    try {
      const updated = await updateCrmTeamMember(user.id, teamDraft(user));
      setTeam((previous) => previous.map((member) => member.id === updated.id ? updated : member));
      setTeamDrafts((previous) => {
        const next = { ...previous };
        delete next[user.id];
        return next;
      });
      setNotice("Team role updated.");
    } catch (actionError) {
      setError(messageFrom(actionError));
    } finally {
      setActionBusy(false);
    }
  }

  const regions = options?.regions.filter((item) => draftFilters.country_id === null || item.country_id === draftFilters.country_id) || [];
  const cities = options?.cities.filter((item) => draftFilters.region_id === null || item.region_id === draftFilters.region_id) || [];
  const allVisibleSelected = leads.length > 0 && leads.every((lead) => selected.has(lead.id));
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const canManage = currentUser.role === "administrator" || currentUser.role === "manager";
  const activeMembers = team.filter((member) => member.is_active);
  const selectedLead = detail && detail.id === selectedLeadId ? detail : null;
  const websiteHref = safeExternalUrl(selectedLead?.website);
  const sourceHref = safeExternalUrl(selectedLead?.source_url);

  return (
    <div className="space-y-6">
      <header className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div className="max-w-3xl">
          <h1 className="text-3xl font-semibold tracking-tight text-slate-950">Sales workspace</h1>
          <p className="mt-2 text-sm leading-6 text-slate-600">
            {currentUser.role === "team_member"
              ? "Track your assigned leads from discovery through outreach, proposals, and outcomes."
              : "Track business leads from discovery through outreach, proposals, and outcomes."}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span className="mr-2 text-sm text-slate-600">{currentUser.display_name} · {roleLabel(currentUser.role)}</span>
          <button className={button} disabled={actionBusy} onClick={() => void reload(appliedFilters, page)} type="button">Refresh</button>
          <button className={button} disabled={actionBusy} onClick={() => void downloadCsv()} type="button">Export filtered CSV</button>
          <button className={button} onClick={() => void onSignOut()} type="button">Sign out</button>
        </div>
      </header>

      {error ? <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm leading-6 text-rose-800" role="alert">{error}</div> : null}
      {notice ? <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm leading-6 text-emerald-800" role="status">{notice}</div> : null}

      <section aria-labelledby="pipeline-title" className={panel}>
        <div className="flex flex-wrap items-baseline justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold text-slate-950" id="pipeline-title">Pipeline overview</h2>
            <p className="mt-1 text-sm text-slate-600">Counts reflect every lead in this workspace; filters below only change the list.</p>
          </div>
          {loading ? <span className="text-xs text-slate-500" aria-live="polite">Updating…</span> : null}
        </div>
        <dl className="mt-5 grid grid-cols-2 overflow-hidden rounded-xl border border-slate-200 divide-x divide-y divide-slate-200 sm:grid-cols-3 xl:grid-cols-5">
          <Metric label="Total leads" value={metrics?.total_leads ?? 0} />
          <Metric label="New leads" value={metrics?.new_leads ?? 0} />
          <Metric label="Public business emails" value={metrics?.leads_with_public_emails ?? 0} />
          <Metric label="Syntax and domain checked" value={metrics?.leads_with_valid_syntax_and_domain ?? 0} note="Mailbox existence is not confirmed." />
          <Metric label="Contacted" value={metrics?.contacted_leads ?? 0} />
          <Metric label="Interested" value={metrics?.interested_leads ?? 0} />
          <Metric label="Meetings scheduled" value={metrics?.meetings_scheduled ?? 0} />
          <Metric label="Proposals sent" value={metrics?.proposals_sent ?? 0} />
          <Metric label="Won clients" value={metrics?.won_clients ?? 0} />
          <Metric label="Lost leads" value={metrics?.lost_leads ?? 0} />
        </dl>
      </section>

      <section aria-labelledby="leads-title" className={panel}>
        <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <h2 className="text-lg font-semibold text-slate-950" id="leads-title">Leads</h2>
            <p className="mt-1 text-sm text-slate-600">{total.toLocaleString()} matching records · CSV export includes all records matching the applied filters, sorted highest priority first.</p>
          </div>
          <p className="text-xs leading-5 text-slate-500">Changing search filters never deletes or moves leads.</p>
        </div>

        <form className="mt-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-5" onSubmit={applyFilters}>
          <div className="sm:col-span-2 xl:col-span-2">
            <label className={label} htmlFor="crm-search">Search leads</label>
            <input className={field + " mt-1.5"} id="crm-search" maxLength={180} onChange={(event) => setDraftFilters((old) => ({ ...old, q: event.target.value }))} placeholder="Business, email, phone, category, or source" value={draftFilters.q} />
          </div>
          <div>
            <label className={label} htmlFor="crm-country">Country</label>
            <select className={field + " mt-1.5"} id="crm-country" onChange={(event) => setDraftFilters((old) => ({ ...old, country_id: event.target.value ? Number(event.target.value) : null, region_id: null, city_id: null }))} value={draftFilters.country_id ?? ""}>
              <option value="">All countries</option>
              {(options?.countries || []).map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
            </select>
          </div>
          <div>
            <label className={label} htmlFor="crm-region">State or region</label>
            <select className={field + " mt-1.5"} id="crm-region" onChange={(event) => setDraftFilters((old) => ({ ...old, region_id: event.target.value ? Number(event.target.value) : null, city_id: null }))} value={draftFilters.region_id ?? ""}>
              <option value="">All regions</option>
              {regions.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
            </select>
          </div>
          <div>
            <label className={label} htmlFor="crm-city">City</label>
            <select className={field + " mt-1.5"} id="crm-city" onChange={(event) => setDraftFilters((old) => ({ ...old, city_id: event.target.value ? Number(event.target.value) : null }))} value={draftFilters.city_id ?? ""}>
              <option value="">All cities</option>
              {cities.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
            </select>
          </div>
          <div>
            <label className={label} htmlFor="crm-niche">Niche</label>
            <select className={field + " mt-1.5"} id="crm-niche" onChange={(event) => setDraftFilters((old) => ({ ...old, niche_id: event.target.value ? Number(event.target.value) : null }))} value={draftFilters.niche_id ?? ""}>
              <option value="">All niches</option>
              {(options?.niches || []).map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
            </select>
          </div>
          <div>
            <label className={label} htmlFor="crm-contact-filter">Contact details</label>
            <select className={field + " mt-1.5"} id="crm-contact-filter" onChange={(event) => setDraftFilters((old) => ({ ...old, contact_filter: event.target.value as CrmFilters["contact_filter"] }))} value={draftFilters.contact_filter}>
              <option value="all">All businesses</option>
              <option value="any">Any public contact listed</option>
              <option value="phone">Phone number available</option>
              <option value="email">Email address available</option>
              <option value="email_only">Email only (no phone)</option>
              <option value="both">Phone and email available</option>
              <option value="none">No contact details listed</option>
            </select>
          </div>
          <div>
            <label className={label} htmlFor="crm-status">Lead status</label>
            <select className={field + " mt-1.5"} id="crm-status" onChange={(event) => setDraftFilters((old) => ({ ...old, status: event.target.value as LeadStatus | "" }))} value={draftFilters.status}>
              <option value="">All lead statuses</option>
              {LEAD_STATUSES.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
            </select>
          </div>
          <div>
            <label className={label} htmlFor="crm-source">Discovery source</label>
            <select className={field + " mt-1.5"} id="crm-source" onChange={(event) => setDraftFilters((old) => ({ ...old, source_id: event.target.value ? Number(event.target.value) : null }))} value={draftFilters.source_id ?? ""}>
              <option value="">All sources</option>
              {(options?.sources || []).map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
            </select>
          </div>
          <div>
            <label className={label} htmlFor="crm-score-min">Score range (1–10)</label>
            <div className="mt-1.5 flex gap-2">
              <select aria-label="Minimum lead score" className={field} id="crm-score-min" onChange={(event) => setDraftFilters((old) => ({ ...old, score_min: event.target.value ? Number(event.target.value) : null }))} value={draftFilters.score_min ?? ""}>
                <option value="">Min</option>
                {Array.from({ length: 10 }, (_, index) => index + 1).map((value) => <option key={value} value={value}>{value}</option>)}
              </select>
              <select aria-label="Maximum lead score" className={field} onChange={(event) => setDraftFilters((old) => ({ ...old, score_max: event.target.value ? Number(event.target.value) : null }))} value={draftFilters.score_max ?? ""}>
                <option value="">Max</option>
                {Array.from({ length: 10 }, (_, index) => index + 1).map((value) => <option key={value} value={value}>{value}</option>)}
              </select>
            </div>
          </div>
          <div>
            <label className={label} htmlFor="crm-sort">Sort by</label>
            <div className="mt-1.5 flex gap-2">
              <select className={field} id="crm-sort" onChange={(event) => setDraftFilters((old) => ({ ...old, sort: event.target.value as CrmFilters["sort"] }))} value={draftFilters.sort}>
                <option value="created_at">Date added</option>
                <option value="discovered_at">Date discovered</option>
                <option value="business_name">Business name</option>
                <option value="score">Lead score</option>
                <option value="status">Status</option>
              </select>
              <select aria-label="Sort direction" className={field} onChange={(event) => setDraftFilters((old) => ({ ...old, direction: event.target.value as CrmFilters["direction"] }))} value={draftFilters.direction}>
                <option value="desc">Descending</option>
                <option value="asc">Ascending</option>
              </select>
            </div>
          </div>
          <div className="flex items-end gap-2 sm:col-span-2 xl:col-span-5">
            <button className={primary} disabled={loading} type="submit">Apply filters</button>
            <button className={button} disabled={loading} onClick={() => { setDraftFilters({ ...emptyFilters }); setAppliedFilters({ ...emptyFilters }); void reload(emptyFilters, 0); }} type="button">Clear filters</button>
          </div>
        </form>

        {selected.size > 0 ? (
          <div className="mt-5 flex flex-wrap items-end gap-3 rounded-xl border border-blue-200 bg-blue-50 p-3">
            <p className="mr-auto self-center text-sm font-medium text-blue-900">{selected.size.toLocaleString()} leads selected</p>
            <div>
              <label className={label} htmlFor="crm-bulk-status">Set status</label>
              <select className={field + " mt-1"} id="crm-bulk-status" onChange={(event) => setBulkStatus(event.target.value as LeadStatus)} value={bulkStatus}>
                {LEAD_STATUSES.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
              </select>
            </div>
            <button className={primary} disabled={actionBusy} onClick={() => void applyBulkStatus()} type="button">Update selected</button>
            <button className={button} onClick={() => setSelected(new Set())} type="button">Clear selection</button>
          </div>
        ) : null}

        <div className="mt-5 overflow-x-auto rounded-xl border border-slate-200">
          <table className="w-full min-w-[1050px] border-collapse text-left text-sm">
            <thead className="bg-slate-50 text-xs font-semibold uppercase tracking-wide text-slate-500">
              <tr>
                <th className="w-12 px-3 py-3"><input aria-label="Select all visible leads" checked={allVisibleSelected} onChange={togglePageSelection} type="checkbox" /></th>
                <th className="px-3 py-3">Business</th>
                <th className="px-3 py-3">Location</th>
                <th className="px-3 py-3">Score</th>
                <th className="px-3 py-3">Public email</th>
                <th className="px-3 py-3">Status</th>
                <th className="px-3 py-3">Assigned to</th>
                <th className="px-3 py-3">Added</th>
                <th className="px-3 py-3"><span className="sr-only">Lead actions</span></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {leads.map((lead) => (
                <tr className={selectedLeadId === lead.id ? "bg-blue-50/50" : "bg-white"} key={lead.id}>
                  <td className="px-3 py-3 align-top"><input aria-label={"Select " + lead.business_name} checked={selected.has(lead.id)} onChange={() => toggleLead(lead.id)} type="checkbox" /></td>
                  <td className="max-w-[260px] px-3 py-3 align-top">
                    <button className="text-left font-semibold text-slate-950 underline decoration-slate-300 underline-offset-4 hover:text-brand-primary" onClick={() => void openLead(lead.id)} type="button">{lead.business_name}</button>
                    <p className="mt-1 truncate text-xs text-slate-500">{[lead.business_category, lead.niche].filter(Boolean).join(" · ")}</p>
                  </td>
                  <td className="px-3 py-3 align-top text-slate-600">{[lead.city, lead.region, lead.country].filter(Boolean).join(", ") || "Not recorded"}</td>
                  <td className="px-3 py-3 align-top"><span className="tabular-nums font-semibold">{lead.score}/10</span></td>
                  <td className="max-w-[220px] px-3 py-3 align-top">
                    {lead.public_email ? <span className="block truncate text-slate-800">{lead.public_email}</span> : <span className="text-slate-400">No public email</span>}
                    <span className="mt-1 block text-xs text-slate-500">{emailStatusLabel(lead.email_validation_status)}</span>
                  </td>
                  <td className="px-3 py-3 align-top">
                    <select aria-label={"Change status for " + lead.business_name} className={field + " min-w-40"} disabled={busyLeadId === lead.id} onChange={(event) => void changeStatus(lead.id, event.target.value as LeadStatus)} value={lead.status}>
                      {LEAD_STATUSES.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
                    </select>
                  </td>
                  <td className="px-3 py-3 align-top text-slate-600">{lead.assigned_user || "Unassigned"}</td>
                  <td className="whitespace-nowrap px-3 py-3 align-top text-xs text-slate-500">{dateLabel(lead.created_at)}</td>
                  <td className="px-3 py-3 align-top"><button className={button} onClick={() => void openLead(lead.id)} type="button">Details</button></td>
                </tr>
              ))}
              {!loading && leads.length === 0 ? (
                <tr><td className="px-5 py-10 text-center text-sm text-slate-600" colSpan={9}>No leads match these filters. Clear the filters or import or discover businesses first.</td></tr>
              ) : null}
              {loading && leads.length === 0 ? (
                <tr><td aria-live="polite" className="px-5 py-10 text-center text-sm text-slate-600" colSpan={9}>Loading leads…</td></tr>
              ) : null}
            </tbody>
          </table>
        </div>

        <div className="mt-4 flex flex-wrap items-center justify-between gap-3 text-sm text-slate-600">
          <p>Showing {total === 0 ? 0 : page * pageSize + 1}–{Math.min((page + 1) * pageSize, total)} of {total.toLocaleString()}</p>
          <div className="flex gap-2">
            <button className={button} disabled={loading || page === 0} onClick={() => void reload(appliedFilters, page - 1)} type="button">Previous</button>
            <span className="self-center px-2">Page {page + 1} of {totalPages}</span>
            <button className={button} disabled={loading || page + 1 >= totalPages} onClick={() => void reload(appliedFilters, page + 1)} type="button">Next</button>
          </div>
        </div>
      </section>

      {selectedLead ? (
        <section aria-labelledby="lead-detail-title" className={panel} id="lead-detail">
          <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 pb-4">
            <div>
              <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Lead details</p>
              <h2 className="mt-1 text-xl font-semibold text-slate-950" id="lead-detail-title">{selectedLead.business_name}</h2>
              <p className="mt-1 text-sm text-slate-600">{[selectedLead.business_category, selectedLead.niche, selectedLead.city, selectedLead.region, selectedLead.country].filter(Boolean).join(" · ")}</p>
            </div>
            <button className={button} onClick={() => { setSelectedLeadId(null); setDetail(null); }} type="button">Close details</button>
          </div>

          <div className="mt-5 grid gap-6 lg:grid-cols-[minmax(0,1.3fr)_minmax(280px,0.7fr)]">
            <div className="space-y-6">
              <section aria-label="Business contact details">
                <h3 className="text-sm font-semibold text-slate-900">Business information</h3>
                <dl className="mt-3 grid gap-x-6 gap-y-3 sm:grid-cols-2">
                  <div><dt className="text-xs text-slate-500">Address</dt><dd className="mt-1 text-sm text-slate-800">{selectedLead.address || "Not recorded"}</dd></div>
                  <div><dt className="text-xs text-slate-500">Phone</dt><dd className="mt-1 text-sm text-slate-800">{selectedLead.public_phone || "Not recorded"}</dd></div>
                  <div><dt className="text-xs text-slate-500">Public email</dt><dd className="mt-1 break-all text-sm text-slate-800">{selectedLead.public_email || "Not recorded"}</dd></div>
                  <div><dt className="text-xs text-slate-500">Website</dt><dd className="mt-1 text-sm text-slate-800">{websiteHref ? <a className="break-all text-blue-700 underline underline-offset-2" href={websiteHref} rel="noreferrer" target="_blank">{selectedLead.website}</a> : (selectedLead.website || "Not recorded")}</dd></div>
                  <div><dt className="text-xs text-slate-500">Discovery source</dt><dd className="mt-1 text-sm text-slate-800">{selectedLead.source || "Not recorded"}</dd></div>
                  <div><dt className="text-xs text-slate-500">Source URL</dt><dd className="mt-1 break-all text-sm text-slate-800">{sourceHref ? <a className="text-blue-700 underline underline-offset-2" href={sourceHref} rel="noreferrer" target="_blank">Open source</a> : (selectedLead.source_url || "Not recorded")}</dd></div>
                  <div><dt className="text-xs text-slate-500">Email checks</dt><dd className="mt-1 text-sm text-slate-800">{selectedLead.email.syntax_status.replaceAll("_", " ")} · {selectedLead.email.domain_status.replaceAll("_", " ")} · {selectedLead.email.mx_status.replaceAll("_", " ")}</dd></div>
                  <div><dt className="text-xs text-slate-500">Lead score</dt><dd className="mt-1 text-sm text-slate-800">{selectedLead.score}/10</dd></div>
                </dl>
              </section>

              <section aria-labelledby="notes-title">
                <h3 className="text-sm font-semibold text-slate-900" id="notes-title">Add a note</h3>
                <form className="mt-3 space-y-2" onSubmit={saveNote}>
                  <label className="sr-only" htmlFor="lead-note">Note</label>
                  <textarea className={field + " min-h-24 resize-y"} id="lead-note" maxLength={5000} onChange={(event) => setNoteDraft(event.target.value)} placeholder="Record a call outcome, useful context, or next step…" value={noteDraft} />
                  <button className={primary} disabled={actionBusy || !noteDraft.trim()} type="submit">Save note</button>
                </form>
              </section>

              <section aria-labelledby="activity-title">
                <h3 className="text-sm font-semibold text-slate-900" id="activity-title">Activity history</h3>
                {selectedLead.activity_history.length > 0 ? (
                  <ol className="mt-3 divide-y divide-slate-100 border-y border-slate-100">
                    {selectedLead.activity_history.map((item) => (
                      <li className="py-3" key={item.id}>
                        <div className="flex flex-wrap justify-between gap-2">
                          <span className="text-sm font-medium text-slate-800">{item.type.replaceAll("_", " ")}</span>
                          <time className="text-xs text-slate-500">{dateLabel(item.at)}</time>
                        </div>
                        {item.details ? <p className="mt-1 whitespace-pre-wrap text-sm leading-5 text-slate-600">{item.details}</p> : null}
                        <p className="mt-1 text-xs text-slate-500">By {item.actor}</p>
                      </li>
                    ))}
                  </ol>
                ) : <p className="mt-2 text-sm text-slate-500">No activity has been recorded for this lead.</p>}
              </section>
            </div>

            <div className="space-y-6">
              <section>
                <label className={label} htmlFor="detail-status">Lead status</label>
                <select className={field + " mt-1.5"} id="detail-status" disabled={busyLeadId === selectedLead.id} onChange={(event) => void changeStatus(selectedLead.id, event.target.value as LeadStatus)} value={selectedLead.status}>
                  {LEAD_STATUSES.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
                </select>
              </section>

              <section>
                <label className={label} htmlFor="lead-assignment">Assigned team member</label>
                <select className={field + " mt-1.5"} disabled={!canManage || actionBusy} id="lead-assignment" onChange={(event) => { if (event.target.value) void saveAssignment(selectedLead.id, Number(event.target.value)); }} value={selectedLead.assigned_user_id ?? ""}>
                  <option value="">Unassigned</option>
                  {activeMembers.map((member) => <option key={member.id} value={member.id}>{member.display_name} · {roleLabel(member.role)}</option>)}
                </select>
                {!canManage ? <p className="mt-1 text-xs text-slate-500">Managers and administrators can change assignments.</p> : null}
              </section>

              <section>
                <h3 className="text-sm font-semibold text-slate-900">Schedule a follow-up</h3>
                <form className="mt-3 space-y-3" onSubmit={saveFollowUp}>
                  <div>
                    <label className={label} htmlFor="follow-up-due">Date and time</label>
                    <input className={field + " mt-1.5"} id="follow-up-due" onChange={(event) => setFollowUpDue(event.target.value)} required type="datetime-local" value={followUpDue} />
                  </div>
                  <div>
                    <label className={label} htmlFor="follow-up-note">Reminder note</label>
                    <input className={field + " mt-1.5"} id="follow-up-note" maxLength={1000} onChange={(event) => setFollowUpNote(event.target.value)} placeholder="What needs to happen?" value={followUpNote} />
                  </div>
                  <button className={button} disabled={actionBusy} type="submit">Save reminder</button>
                </form>
                {selectedLead.reminders.length > 0 ? (
                  <ul className="mt-4 divide-y divide-slate-100 border-y border-slate-100">
                    {selectedLead.reminders.map((reminder) => (
                      <li className="flex items-start justify-between gap-3 py-3" key={reminder.id}>
                        <div>
                          <p className="text-sm font-medium text-slate-800">{dateLabel(reminder.due_at)}</p>
                          <p className="mt-1 text-xs text-slate-500">{reminder.notes || "No reminder note"} · {reminder.user}</p>
                          <p className="mt-1 text-xs text-slate-500">{reminder.is_completed ? "Completed" : "Open"}</p>
                        </div>
                        {!reminder.is_completed ? <button className={button} disabled={actionBusy} onClick={() => void markReminderComplete(reminder.id)} type="button">Complete</button> : null}
                      </li>
                    ))}
                  </ul>
                ) : <p className="mt-3 text-sm text-slate-500">No follow-ups scheduled.</p>}
              </section>
            </div>
          </div>
        </section>
      ) : null}

      {canManage ? (
        <details className={panel}>
          <summary className="cursor-pointer text-lg font-semibold text-slate-950 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-primary">Team and roles</summary>
          <p className="mt-2 text-sm leading-6 text-slate-600">Administrators and managers can add accounts. Managers can add team members; only administrators can grant manager or administrator roles.</p>
          <form className="mt-4 grid gap-3 border-b border-slate-100 pb-5 sm:grid-cols-2 xl:grid-cols-5" onSubmit={addTeamMember}>
            <div><label className={label} htmlFor="new-member-name">Name</label><input className={field + " mt-1.5"} id="new-member-name" maxLength={120} minLength={2} onChange={(event) => setNewMember((old) => ({ ...old, display_name: event.target.value }))} required value={newMember.display_name} /></div>
            <div><label className={label} htmlFor="new-member-email">Email</label><input className={field + " mt-1.5"} id="new-member-email" onChange={(event) => setNewMember((old) => ({ ...old, email: event.target.value }))} required type="email" value={newMember.email} /></div>
            <div><label className={label} htmlFor="new-member-role">Role</label><select className={field + " mt-1.5"} id="new-member-role" onChange={(event) => setNewMember((old) => ({ ...old, role: event.target.value as UserRole }))} value={newMember.role}>
              <option value="team_member">Team member</option>
              {currentUser.role === "administrator" ? <><option value="manager">Manager</option><option value="administrator">Administrator</option></> : null}
            </select></div>
            <div><label className={label} htmlFor="new-member-password">Temporary password</label><input autoComplete="new-password" className={field + " mt-1.5"} id="new-member-password" minLength={12} onChange={(event) => setNewMember((old) => ({ ...old, temporary_password: event.target.value }))} required type="password" value={newMember.temporary_password} /></div>
            <div className="flex items-end"><button className={primary} disabled={actionBusy} type="submit">Add team account</button></div>
          </form>
          <ul className="mt-4 divide-y divide-slate-100">
            {team.map((member) => {
              const draft = teamDraft(member);
              return (
                <li className="flex flex-col gap-3 py-3 md:flex-row md:items-center" key={member.id}>
                  <div className="min-w-48 flex-1">
                    <p className="text-sm font-semibold text-slate-900">{member.display_name}</p>
                    <p className="text-xs text-slate-500">{member.email}</p>
                  </div>
                  {currentUser.role === "administrator" ? (
                    <>
                      <select aria-label={"Role for " + member.display_name} className={field + " md:max-w-48"} onChange={(event) => patchTeamDraft(member, { role: event.target.value as UserRole })} value={draft.role}>
                        <option value="administrator">Administrator</option><option value="manager">Manager</option><option value="team_member">Team member</option>
                      </select>
                      <label className="flex min-h-10 items-center gap-2 text-sm text-slate-700"><input checked={draft.is_active} onChange={(event) => patchTeamDraft(member, { is_active: event.target.checked })} type="checkbox" /> Active</label>
                      <button className={button} disabled={actionBusy || (draft.role === member.role && draft.is_active === member.is_active)} onClick={() => void saveTeamMember(member)} type="button">Save role</button>
                    </>
                  ) : <span className="text-sm text-slate-600">{roleLabel(member.role)} · {member.is_active ? "Active" : "Disabled"}</span>}
                </li>
              );
            })}
            {team.length === 0 ? <li className="py-4 text-sm text-slate-500">No team accounts are configured.</li> : null}
          </ul>
        </details>
      ) : null}
    </div>
  );
}
