import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import {
  fetchQualificationLeads,
  manuallyAdjustLeadScore,
  recalculateLeadScore,
  recalculateQualificationBatch,
  updateLeadEvidence,
  type QualificationEvidence,
  type QualificationLead,
} from "../src/lib/qualification";

const panel = "rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6";
const field = "mt-1.5 block min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-950 shadow-sm outline-none transition focus:border-brand-primary focus:ring-2 focus:ring-blue-100";
const label = "block text-sm font-medium text-slate-800";
const button = "inline-flex min-h-11 items-center justify-center rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-700 transition hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-primary focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60";
const primary = "inline-flex min-h-11 items-center justify-center rounded-lg bg-brand-primary px-4 py-2 text-sm font-semibold text-white transition hover:bg-blue-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-primary focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60";

type Draft = {
  onlineEnquiry: string;
  bookingProcess: string;
  businessSize: string;
  specificOpportunity: string;
  automationBenefit: string;
  costSavingPotential: string;
  evidenceNotes: string;
  evidenceSourceUrl: string;
  manualScore: string;
  actorName: string;
  manualReason: string;
};

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "The request could not be completed.";
}
function choice(value: boolean | null | undefined): string {
  return value === true ? "yes" : value === false ? "no" : "unknown";
}
function draftFor(lead: QualificationLead): Draft {
  const evidence = lead.qualification_evidence || {};
  return {
    onlineEnquiry: choice(evidence.online_enquiry),
    bookingProcess: choice(evidence.booking_process),
    businessSize: evidence.business_size_indicator || "",
    specificOpportunity: evidence.specific_opportunity || "",
    automationBenefit: choice(evidence.automation_benefit),
    costSavingPotential: choice(evidence.cost_saving_potential),
    evidenceNotes: evidence.evidence_notes || "",
    evidenceSourceUrl: evidence.evidence_source_url || "",
    manualScore: String(Math.round(lead.score)),
    actorName: "",
    manualReason: "",
  };
}
function evidenceValue(value: string): boolean | null {
  return value === "yes" ? true : value === "no" ? false : null;
}
function safeExternalUrl(value: string | null): string | null {
  if (!value) return null;
  try {
    const url = new URL(value);
    return url.protocol === "http:" || url.protocol === "https:" ? url.href : null;
  } catch {
    return null;
  }
}
function statusLabel(state: QualificationLead["score_state"]): string {
  if (state === "calculated") return "Calculated";
  if (state === "manual_override") return "Manual override";
  if (state === "rules_changed") return "Rules changed";
  if (state === "evidence_changed") return "Evidence changed";
  if (state === "legacy_score") return "Historical score";
  return "Preview";
}
function statusStyle(state: QualificationLead["score_state"]): string {
  if (state === "calculated") return "border-emerald-200 bg-emerald-50 text-emerald-800";
  if (state === "manual_override") return "border-violet-200 bg-violet-50 text-violet-800";
  if (state === "rules_changed" || state === "evidence_changed" || state === "legacy_score") return "border-amber-200 bg-amber-50 text-amber-800";
  return "border-slate-200 bg-slate-50 text-slate-700";
}
function dateLabel(value: string | null): string {
  if (!value) return "Date unavailable";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "Date unavailable" : date.toLocaleString();
}

export function LeadQualificationWorkspace() {
  const [leads, setLeads] = useState<QualificationLead[]>([]);
  const [total, setTotal] = useState(0);
  const [actorAttribution, setActorAttribution] = useState("");
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [recalculatingAll, setRecalculatingAll] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [filter, setFilter] = useState("");
  const [drafts, setDrafts] = useState<Record<number, Draft>>({});

  const load = useCallback(async (append = false, offset = 0) => {
    if (append) setLoadingMore(true);
    else setLoading(true);
    setError("");
    try {
      const response = await fetchQualificationLeads({ limit: 100, offset: append ? offset : 0 });
      setLeads((current) => append ? [...current, ...response.items] : response.items);
      setTotal(response.total);
      setActorAttribution(response.actor_attribution);
    } catch (loadError) {
      setError(errorMessage(loadError));
    } finally {
      setLoading(false);
      setLoadingMore(false);
    }
  }, []);

  useEffect(() => { void load(false); }, [load]);

  const visibleLeads = useMemo(() => {
    const term = filter.trim().toLocaleLowerCase();
    if (!term) return leads;
    return leads.filter((lead) => [lead.business_name, lead.business_category, lead.niche.name, lead.country, lead.region, lead.city]
      .some((value) => value?.toLocaleLowerCase().includes(term)));
  }, [filter, leads]);

  function currentDraft(lead: QualificationLead): Draft {
    return drafts[lead.id] || draftFor(lead);
  }
  function patchDraft(lead: QualificationLead, patch: Partial<Draft>) {
    setDrafts((previous) => ({ ...previous, [lead.id]: { ...currentDraft(lead), ...patch } }));
  }
  function replaceLead(updated: QualificationLead) {
    setLeads((previous) => previous.map((item) => item.id === updated.id ? updated : item));
    setDrafts((previous) => { const next = { ...previous }; delete next[updated.id]; return next; });
  }

  async function recalculateAllRuleBasedScores() {
    setRecalculatingAll(true); setError(""); setNotice("");
    let offset = 0;
    let total = 0;
    let updated = 0;
    try {
      while (true) {
        const batch = await recalculateQualificationBatch({ limit: 100, offset });
        updated += batch.updated;
        total = batch.total;
        offset = batch.next_offset;
        if (batch.done) break;
      }
      await load(false);
      setNotice(`Updated ${updated} of ${total} rule-based scores. Manual score adjustments were preserved.`);
    } catch (actionError) { setError(errorMessage(actionError)); }
    finally { setRecalculatingAll(false); }
  }

  async function recalculate(lead: QualificationLead) {
    setBusyId(lead.id); setError(""); setNotice("");
    try {
      replaceLead(await recalculateLeadScore(lead.id));
      setNotice(`Saved an explainable score for ${lead.business_name}.`);
    } catch (actionError) { setError(errorMessage(actionError)); }
    finally { setBusyId(null); }
  }

  async function saveEvidence(event: FormEvent<HTMLFormElement>, lead: QualificationLead) {
    event.preventDefault();
    const value = currentDraft(lead);
    setBusyId(lead.id); setError(""); setNotice("");
    try {
      const payload: QualificationEvidence = {
        online_enquiry: evidenceValue(value.onlineEnquiry),
        booking_process: evidenceValue(value.bookingProcess),
        business_size_indicator: value.businessSize.trim() || null,
        specific_opportunity: value.specificOpportunity.trim() || null,
        automation_benefit: evidenceValue(value.automationBenefit),
        cost_saving_potential: evidenceValue(value.costSavingPotential),
        evidence_notes: value.evidenceNotes.trim() || null,
        evidence_source_url: value.evidenceSourceUrl.trim() || null,
      };
      replaceLead(await updateLeadEvidence(lead.id, payload));
      setNotice(`Evidence saved and score recalculated for ${lead.business_name}.`);
    } catch (actionError) { setError(errorMessage(actionError)); }
    finally { setBusyId(null); }
  }

  async function saveManualScore(event: FormEvent<HTMLFormElement>, lead: QualificationLead) {
    event.preventDefault();
    const value = currentDraft(lead);
    const score = Number(value.manualScore);
    if (!Number.isInteger(score) || score < 1 || score > 10) {
      setError("Enter a whole-number score from 1 to 10."); return;
    }
    setBusyId(lead.id); setError(""); setNotice("");
    try {
      replaceLead(await manuallyAdjustLeadScore(lead.id, {
        score,
        actor_name: value.actorName.trim(),
        reason: value.manualReason.trim(),
      }));
      setNotice(`Manual score adjustment saved for ${lead.business_name}.`);
    } catch (actionError) { setError(errorMessage(actionError)); }
    finally { setBusyId(null); }
  }

  return <div className="space-y-7">
    <header className="max-w-4xl">
      <p className="text-sm font-semibold text-brand-primary">Phase 7</p>
      <h1 className="mt-2 text-3xl font-semibold tracking-tight text-slate-950 sm:text-4xl">Lead qualification</h1>
      <p className="mt-3 text-base leading-7 text-slate-600">Public phone availability is the strongest single contact signal. The highest priority comes from evidence of both an automation benefit and potential cost savings. Established-business signals require a public source; savings are estimates to investigate, not verified results.</p>
    </header>

    <section className={panel} aria-label="Qualification controls">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h2 className="text-lg font-semibold text-slate-950">Scoring approach</h2>
          <p className="mt-1 max-w-3xl text-sm leading-6 text-slate-600">Missing or unrecorded fields add no points and never subtract points. Phone has the highest single weight; automation benefit plus potential cost savings create the largest combined priority signal. Update weights in Search setup → Niche catalog.</p>
        </div>
        <div className="flex flex-wrap gap-2"><button className={button} disabled={loading || recalculatingAll} onClick={() => void load(false)} type="button">Refresh leads</button><button className={primary} disabled={loading || recalculatingAll} onClick={() => void recalculateAllRuleBasedScores()} type="button">{recalculatingAll ? "Refreshing scores…" : "Refresh all rankings"}</button></div>
      </div>
      <div className="mt-5 grid gap-3 sm:grid-cols-3">
        <div className="rounded-xl bg-slate-50 p-4"><p className="text-sm text-slate-600">Leads in workspace</p><p className="mt-1 text-2xl font-semibold text-slate-950">{total}</p></div>
        <div className="rounded-xl bg-slate-50 p-4"><p className="text-sm text-slate-600">Showing</p><p className="mt-1 text-2xl font-semibold text-slate-950">{leads.length}</p></div>
        <div className="rounded-xl bg-slate-50 p-4"><label className={label} htmlFor="qualification-filter">Filter visible leads</label><input className={field} id="qualification-filter" onChange={(event) => setFilter(event.target.value)} placeholder="Business, niche, or location" value={filter} /></div>
      </div>
      {actorAttribution ? <p className="mt-4 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm leading-5 text-amber-900">{actorAttribution}</p> : null}
    </section>

    {error ? <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm leading-6 text-rose-800" role="alert">{error}</div> : null}
    {notice ? <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-sm leading-6 text-emerald-800" role="status">{notice}</div> : null}
    {loading ? <section className={panel} aria-live="polite"><p className="text-sm text-slate-600">Loading leads and score explanations…</p></section> : null}
    {!loading && leads.length === 0 && !error ? <section className={panel}><h2 className="text-lg font-semibold text-slate-950">No leads to qualify yet</h2><p className="mt-2 text-sm leading-6 text-slate-600">Run a small discovery search or import a business list. Leads will appear here without being removed when your search target changes.</p></section> : null}
    {!loading && visibleLeads.length === 0 && leads.length > 0 ? <section className={panel}><p className="text-sm text-slate-600">No leads match this filter.</p></section> : null}

    <div className="space-y-5">
      {visibleLeads.map((lead) => {
        const draft = currentDraft(lead);
        const isBusy = busyId === lead.id;
        const websiteUrl = safeExternalUrl(lead.website);
        const sourceUrl = safeExternalUrl(lead.source_url);
        return <article className={panel} key={lead.id}>
          <div className="flex flex-col gap-5 xl:flex-row xl:items-start xl:justify-between">
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-xl font-semibold text-slate-950">{lead.business_name}</h2>
                <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-700">{lead.niche.name}</span>
                <span className={`rounded-full border px-2.5 py-1 text-xs font-semibold ${statusStyle(lead.score_state)}`}>{statusLabel(lead.score_state)}</span>
              </div>
              <p className="mt-1 text-sm text-slate-600">{[lead.business_category, lead.city, lead.region, lead.country].filter(Boolean).join(" · ") || "Location or category not recorded"}</p>
              <div className="mt-3 flex flex-wrap gap-x-5 gap-y-2 text-sm text-slate-600">
                {websiteUrl ? <a className="break-all text-blue-700 underline decoration-blue-200 underline-offset-2 hover:text-blue-900" href={websiteUrl} rel="noreferrer" target="_blank">Website</a> : null}
                {lead.public_email ? <span className="break-all">{lead.public_email}</span> : null}
                {lead.public_phone ? <span>{lead.public_phone}</span> : null}
                {sourceUrl ? <a className="break-all text-blue-700 underline decoration-blue-200 underline-offset-2 hover:text-blue-900" href={sourceUrl} rel="noreferrer" target="_blank">Original source</a> : null}
              </div>
              {lead.score_state === "preview" ? <p className="mt-3 text-sm text-slate-600">This is a live preview. Recalculate to save the score and its explanation to history.</p> : null}
              {lead.score_state === "rules_changed" ? <p className="mt-3 text-sm text-amber-800">The niche rules changed. This preview uses the current rules; recalculate to save the updated score.</p> : null}
              {lead.score_state === "evidence_changed" ? <p className="mt-3 text-sm text-amber-800">Lead details or qualification evidence changed after the last saved score. This preview uses current information; recalculate to save it.</p> : null}
            </div>
            <div className="flex items-center gap-4 rounded-xl border border-slate-200 bg-slate-50 p-4 xl:min-w-56">
              <div className="flex h-16 w-16 shrink-0 items-center justify-center rounded-full border-4 border-blue-200 bg-white text-2xl font-bold tabular-nums text-slate-950">{Math.round(lead.score)}</div>
              <div><p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Priority score</p><p className="mt-1 font-semibold text-slate-900">{lead.qualification_level}</p><p className="mt-1 text-xs text-slate-500">out of 10</p></div>
            </div>
          </div>

          <p className="mt-5 rounded-lg bg-blue-50 px-4 py-3 text-sm leading-6 text-blue-900">{lead.score_note}</p>
          <div className="mt-5 grid gap-5 xl:grid-cols-2">
            <section aria-label={`Score explanation for ${lead.business_name}`}>
              <h3 className="font-semibold text-slate-900">Why this score</h3>
              <p className="mt-1 text-xs leading-5 text-slate-500">Each factor shows points earned / available on the same 1–10 scale.</p>
              <ul className="mt-3 space-y-2">
                {lead.factors.map((factor) => <li className="flex flex-col gap-1 rounded-lg border border-slate-200 px-3 py-2 sm:flex-row sm:items-start sm:justify-between" key={factor.key}>
                  <div><p className="text-sm font-medium text-slate-800">{factor.label}</p><p className="text-xs leading-5 text-slate-500">{factor.status === "observed" ? factor.explanation : factor.status === "not_matched" ? "The recorded business category does not match the configured niche categories. No points were deducted." : factor.status === "not_observed" ? "Reviewed; this signal was not observed. No points were deducted." : "Not recorded. No points were deducted."}</p>{factor.evidence ? <p className="mt-1 text-xs text-slate-600">Evidence: {factor.evidence}</p> : null}</div>
                  <span className="shrink-0 text-sm font-semibold tabular-nums text-slate-700">{`${factor.points_awarded.toFixed(1)} / ${factor.points_available.toFixed(1)}`}</span>
                </li>)}
              </ul>
              <div className="mt-3 rounded-lg bg-slate-50 p-3"><h4 className="text-sm font-semibold text-slate-800">Score reasons</h4><ul className="mt-2 list-inside list-disc space-y-1 text-sm leading-5 text-slate-600">{lead.reasons.map((reason, index) => <li key={`${index}-${reason}`}>{reason}</li>)}</ul></div>
            </section>

            <section aria-label={`Potential opportunities for ${lead.business_name}`}>
              <h3 className="font-semibold text-slate-900">Potential automation opportunities</h3>
              <p className="mt-1 text-xs leading-5 text-slate-500">Niche-based ideas to investigate; these are not confirmed needs for this business.</p>
              {lead.potential_opportunities.length ? <ul className="mt-3 space-y-2">{lead.potential_opportunities.map((item) => <li className="rounded-lg border border-slate-200 px-3 py-2 text-sm text-slate-700" key={item}>{item}</li>)}</ul> : <p className="mt-3 rounded-lg bg-slate-50 p-3 text-sm text-slate-600">No opportunity suggestions are configured for this niche.</p>}
            </section>
          </div>

          <div className="mt-6 grid gap-5 border-t border-slate-200 pt-6 xl:grid-cols-2">
            <form className="space-y-4" onSubmit={(event) => void saveEvidence(event, lead)}>
              <div><h3 className="font-semibold text-slate-900">Record qualification evidence</h3><p className="mt-1 text-sm leading-5 text-slate-600">Record only what you observed from public or verified business information.</p></div>
              <div className="grid gap-4 sm:grid-cols-2">
                <div><label className={label} htmlFor={`online-enquiry-${lead.id}`}>Online enquiry process</label><select className={field} id={`online-enquiry-${lead.id}`} onChange={(event) => patchDraft(lead, { onlineEnquiry: event.target.value })} value={draft.onlineEnquiry}><option value="unknown">Not reviewed</option><option value="yes">Observed</option><option value="no">Reviewed, not observed</option></select></div>
                <div><label className={label} htmlFor={`booking-process-${lead.id}`}>Booking or scheduling process</label><select className={field} id={`booking-process-${lead.id}`} onChange={(event) => patchDraft(lead, { bookingProcess: event.target.value })} value={draft.bookingProcess}><option value="unknown">Not reviewed</option><option value="yes">Observed</option><option value="no">Reviewed, not observed</option></select></div>
                <div><label className={label} htmlFor={`business-size-${lead.id}`}>Established/popular business evidence</label><input className={field} id={`business-size-${lead.id}`} maxLength={240} onChange={(event) => patchDraft(lead, { businessSize: event.target.value })} placeholder="e.g. multiple branches or public years in business" value={draft.businessSize} /><p className="mt-1 text-xs text-slate-500">Record a public source; never infer this from missing data.</p></div>
                <div><label className={label} htmlFor={`specific-opportunity-${lead.id}`}>Specific opportunity observed</label><input className={field} id={`specific-opportunity-${lead.id}`} maxLength={400} onChange={(event) => patchDraft(lead, { specificOpportunity: event.target.value })} placeholder="Describe the public workflow" value={draft.specificOpportunity} /></div>
                <div><label className={label} htmlFor={`automation-benefit-${lead.id}`}>Automation benefit supported by evidence</label><select className={field} id={`automation-benefit-${lead.id}`} onChange={(event) => patchDraft(lead, { automationBenefit: event.target.value })} value={draft.automationBenefit}><option value="unknown">Not reviewed</option><option value="yes">Potential benefit identified</option><option value="no">Reviewed; none identified</option></select></div>
                <div><label className={label} htmlFor={`cost-saving-${lead.id}`}>Potential cost saving supported by evidence</label><select className={field} id={`cost-saving-${lead.id}`} onChange={(event) => patchDraft(lead, { costSavingPotential: event.target.value })} value={draft.costSavingPotential}><option value="unknown">Not reviewed</option><option value="yes">Potential savings identified</option><option value="no">Reviewed; none identified</option></select></div>
              </div>
              <div><label className={label} htmlFor={`evidence-source-${lead.id}`}>Evidence page URL <span className="font-normal text-slate-500">(optional)</span></label><input className={field} id={`evidence-source-${lead.id}`} maxLength={512} onChange={(event) => patchDraft(lead, { evidenceSourceUrl: event.target.value })} placeholder="https://business.example/contact" type="url" value={draft.evidenceSourceUrl} /></div>
              <div><label className={label} htmlFor={`evidence-notes-${lead.id}`}>Evidence notes <span className="font-normal text-slate-500">(optional)</span></label><textarea className={field + " min-h-20"} id={`evidence-notes-${lead.id}`} maxLength={1000} onChange={(event) => patchDraft(lead, { evidenceNotes: event.target.value })} value={draft.evidenceNotes} /></div>
              <button className={primary} disabled={isBusy} type="submit">{isBusy ? "Saving…" : "Save evidence and recalculate"}</button>
            </form>

            <div className="space-y-5">
              <section className="rounded-xl border border-slate-200 p-4">
                <h3 className="font-semibold text-slate-900">Manual score adjustment</h3>
                <p className="mt-1 text-sm leading-5 text-slate-600">Set an explicit priority from 1–10. A reason and operator label are required; the previous score remains in history.</p>
                <form className="mt-4 space-y-3" onSubmit={(event) => void saveManualScore(event, lead)}>
                  <div className="grid gap-3 sm:grid-cols-2">
                    <div><label className={label} htmlFor={`manual-score-${lead.id}`}>Score (1–10)</label><input className={field} id={`manual-score-${lead.id}`} max="10" min="1" onChange={(event) => patchDraft(lead, { manualScore: event.target.value })} required type="number" value={draft.manualScore} /></div>
                    <div><label className={label} htmlFor={`actor-name-${lead.id}`}>Operator name</label><input className={field} id={`actor-name-${lead.id}`} maxLength={120} onChange={(event) => patchDraft(lead, { actorName: event.target.value })} required value={draft.actorName} /></div>
                  </div>
                  <div><label className={label} htmlFor={`manual-reason-${lead.id}`}>Reason for adjustment</label><textarea className={field + " min-h-20"} id={`manual-reason-${lead.id}`} maxLength={500} minLength={3} onChange={(event) => patchDraft(lead, { manualReason: event.target.value })} required value={draft.manualReason} /></div>
                  <button className={button} disabled={isBusy} type="submit">{isBusy ? "Saving…" : "Save manual adjustment"}</button>
                </form>
              </section>
              <section className="rounded-xl border border-slate-200 p-4">
                <div className="flex flex-wrap items-center justify-between gap-3"><h3 className="font-semibold text-slate-900">Score history</h3><button className={button} disabled={isBusy} onClick={() => void recalculate(lead)} type="button">{isBusy ? "Recalculating…" : "Recalculate"}</button></div>
                {lead.score_history.length ? <ol className="mt-3 space-y-3">{lead.score_history.map((item) => <li className="border-l-2 border-slate-200 pl-3" key={item.id}><p className="text-sm font-medium text-slate-800">{item.score}/10 · {item.score_type.replaceAll("_", " ")}{item.actor_name ? ` · ${item.actor_name}` : ""}</p><p className="text-xs leading-5 text-slate-500">{item.notes || "No note recorded."} · {dateLabel(item.created_at)}</p></li>)}</ol> : <p className="mt-3 text-sm text-slate-600">No saved score history yet. The displayed value is a preview.</p>}
              </section>
            </div>
          </div>
        </article>;
      })}
    </div>

    {!loading && leads.length < total ? <div className="text-center"><button className={button} disabled={loadingMore} onClick={() => void load(true, leads.length)} type="button">{loadingMore ? "Loading…" : `Load more (${total - leads.length} remaining)`}</button></div> : null}
  </div>;
}