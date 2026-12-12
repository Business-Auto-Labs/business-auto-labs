import { useCallback, useEffect, useState } from "react";
import {
  listEmailDiscoveryJobs,
  listPublicBusinessEmails,
  startEmailDiscovery,
  type EmailDiscoveryJob,
  type EmailDiscoverySelection,
  type PublicBusinessEmail,
} from "../src/lib/email-discovery";

type Props = { selection: EmailDiscoverySelection | null };
type Notice = { kind: "success" | "error"; text: string };

const cardClass = "rounded-2xl border border-slate-200 bg-white p-5 sm:p-6";
const buttonClass = "inline-flex min-h-11 items-center justify-center rounded-lg bg-brand-primary px-4 py-2 text-sm font-semibold text-white transition-colors hover:bg-blue-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-primary focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60";
const secondaryButtonClass = "inline-flex min-h-11 items-center justify-center rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-700 transition-colors hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-primary focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60";
const inputClass = "mt-1.5 block min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-950 shadow-sm outline-none transition focus:border-brand-primary focus:ring-2 focus:ring-blue-100 disabled:cursor-not-allowed disabled:bg-slate-100";

function messageFor(error: unknown): string {
  return error instanceof Error ? error.message : "Email discovery could not be completed.";
}

function formatDate(value: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString();
}

function statusClass(status: string): string {
  if (status === "completed") return "border-emerald-200 bg-emerald-50 text-emerald-800";
  if (status === "completed_with_errors" || status === "failed") return "border-rose-200 bg-rose-50 text-rose-800";
  if (status === "queued" || status === "running") return "border-amber-200 bg-amber-50 text-amber-800";
  return "border-slate-200 bg-slate-50 text-slate-700";
}

function Metric({ label, value }: { label: string; value: number }) {
  return <div className="rounded-lg bg-slate-50 px-3 py-3">
    <dt className="text-xs leading-5 text-slate-600">{label}</dt>
    <dd className="mt-1 text-xl font-semibold tabular-nums text-slate-950">{value}</dd>
  </div>;
}

export function EmailDiscoveryPanel({ selection }: Props) {
  const [jobs, setJobs] = useState<EmailDiscoveryJob[]>([]);
  const [emails, setEmails] = useState<PublicBusinessEmail[]>([]);
  const [maxBusinesses, setMaxBusinesses] = useState("10");
  const [confirmCompliance, setConfirmCompliance] = useState(false);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<Notice | null>(null);
  const isRunning = jobs.some((job) => job.status === "queued" || job.status === "running");

  const reload = useCallback(async () => {
    const [nextJobs, nextEmails] = await Promise.all([
      listEmailDiscoveryJobs(),
      listPublicBusinessEmails(),
    ]);
    setJobs(nextJobs);
    setEmails(nextEmails);
  }, []);

  useEffect(() => {
    let mounted = true;
    const refresh = async () => {
      try {
        const [nextJobs, nextEmails] = await Promise.all([
          listEmailDiscoveryJobs(),
          listPublicBusinessEmails(),
        ]);
        if (mounted) {
          setJobs(nextJobs);
          setEmails(nextEmails);
        }
      } catch (error) {
        if (mounted) setNotice({ kind: "error", text: messageFor(error) });
      } finally {
        if (mounted) setLoading(false);
      }
    };
    void refresh();
    return () => { mounted = false; };
  }, []);

  useEffect(() => {
    if (!isRunning) return;
    const timer = window.setInterval(() => {
      void reload().catch((error: unknown) => setNotice({ kind: "error", text: messageFor(error) }));
    }, 5_000);
    return () => window.clearInterval(timer);
  }, [isRunning, reload]);

  async function handleStart() {
    if (!selection) return;
    const limit = Number(maxBusinesses);
    if (!Number.isInteger(limit) || limit < 1 || limit > 50) {
      setNotice({ kind: "error", text: "Choose between 1 and 50 businesses for this run." });
      return;
    }
    setBusy(true);
    setNotice(null);
    try {
      const job = await startEmailDiscovery({
        ...selection,
        max_businesses: limit,
        confirm_compliance: confirmCompliance,
      });
      await reload();
      setNotice({
        kind: "success",
        text: job.requested_businesses === 0
          ? "No discovered businesses with a website match the selected area and niche."
          : "Email discovery queued for " + job.requested_businesses + " businesses. Progress will refresh automatically.",
      });
    } catch (error) {
      setNotice({ kind: "error", text: messageFor(error) });
    } finally {
      setBusy(false);
    }
  }

  return <section aria-labelledby="public-email-heading" className={cardClass}>
    <div className="flex flex-wrap items-start justify-between gap-4">
      <div className="max-w-3xl">
        <p className="text-sm font-semibold text-brand-primary">Phase 5</p>
        <h2 className="mt-1 text-xl font-semibold text-slate-950" id="public-email-heading">Public business email discovery</h2>
        <p className="mt-2 text-sm leading-6 text-slate-600">
          Check discovered businesses’ own websites for explicitly published addresses. The lookup reads the homepage and a small number of contact or about pages, and obeys each site’s robots.txt.
        </p>
      </div>
      <div className="w-full sm:w-48">
        <label className="block text-sm font-medium text-slate-800" htmlFor="email-discovery-limit">Businesses per run</label>
        <input className={inputClass} disabled={busy || isRunning} id="email-discovery-limit" max={50} min={1} onChange={(event) => setMaxBusinesses(event.target.value)} type="number" value={maxBusinesses} />
      </div>
    </div>
    <label className="mt-4 flex max-w-3xl items-start gap-3 text-sm leading-6 text-slate-700">
      <input
        checked={confirmCompliance}
        className="mt-1 h-4 w-4 shrink-0 rounded border-slate-300 text-brand-primary focus:ring-brand-primary"
        disabled={busy || isRunning}
        onChange={(event) => setConfirmCompliance(event.target.checked)}
        type="checkbox"
      />
      I’ve checked that this lookup is permitted by the websites’ terms and applicable law. This confirmation does not send email or mark a contact as opted in.
    </label>
    <div className="mt-4 flex flex-wrap items-center gap-3">
      <button className={buttonClass} disabled={!selection || !confirmCompliance || busy || isRunning} onClick={() => void handleStart()} type="button">
        {busy ? "Starting…" : isRunning ? "Email discovery running…" : "Find public emails"}
      </button>
      <button className={secondaryButtonClass} disabled={loading || busy} onClick={() => {
        void reload().catch((error: unknown) => setNotice({ kind: "error", text: messageFor(error) }));
      }} type="button">Refresh email results</button>
      {!selection ? <span className="text-sm text-amber-800">Choose a country and niche above first.</span> : null}
    </div>
    {notice ? <p className={"mt-4 rounded-lg border px-4 py-3 text-sm " + (notice.kind === "error" ? "border-rose-200 bg-rose-50 text-rose-800" : "border-emerald-200 bg-emerald-50 text-emerald-800")} role={notice.kind === "error" ? "alert" : "status"}>{notice.text}</p> : null}

    <div className="mt-6">
      <h3 className="font-semibold text-slate-900">Recent email discovery jobs</h3>
      {loading ? <p className="mt-3 text-sm text-slate-600">Loading email discovery history…</p> : jobs.length ? <div className="mt-3 space-y-3">
        {jobs.slice(0, 5).map((job) => <article className="rounded-xl border border-slate-200 p-4" key={job.id}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h4 className="font-medium text-slate-900">Email discovery job #{job.id}</h4>
            <span className={"rounded-full border px-2.5 py-1 text-xs font-semibold " + statusClass(job.status)}>{job.status.replaceAll("_", " ")}</span>
          </div>
          <dl className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5">
            <Metric label="Businesses processed" value={job.businesses_processed} />
            <Metric label="Websites accessed" value={job.websites_accessed} />
            <Metric label="Public emails discovered" value={job.emails_discovered} />
            <Metric label="No published email" value={job.businesses_without_email} />
            <Metric label="Failed website requests" value={job.failed_website_requests} />
          </dl>
          <p className="mt-3 text-xs text-slate-500">Requested {job.requested_businesses} · Started {formatDate(job.started_at)} · Finished {formatDate(job.finished_at)}{job.cached_lookups ? " · " + job.cached_lookups + " cached results" : ""}</p>
          {job.error_message ? <p className="mt-2 text-sm text-rose-700">{job.error_message}</p> : null}
        </article>)}
      </div> : <p className="mt-3 rounded-lg bg-slate-50 px-4 py-3 text-sm text-slate-600">No email discovery jobs yet.</p>}
    </div>

    <div className="mt-6 border-t border-slate-100 pt-5">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h3 className="font-semibold text-slate-900">Public emails found</h3>
          <p className="mt-1 text-sm text-slate-600">Each address includes the page where it was published. Verification is not implied.</p>
        </div>
        <span className="text-xs text-slate-500">Latest {emails.length} records</span>
      </div>
      {emails.length ? <ul className="mt-3 divide-y divide-slate-200 rounded-xl border border-slate-200">
        {emails.map((email) => <li className="flex flex-col gap-2 p-4 sm:flex-row sm:items-center sm:justify-between" key={email.id}>
          <div className="min-w-0">
            <p className="font-medium text-slate-950">{email.business_name}</p>
            <a className="mt-1 inline-block text-sm text-blue-800 underline" href={"mailto:" + email.email_address}>{email.email_address}</a>
            <p className="mt-1 text-xs text-slate-500">{email.email_type ? email.email_type + " · " : ""}{email.extraction_method.replaceAll("_", " ")} · {formatDate(email.discovered_at)}</p>
          </div>
          <a className="inline-flex min-h-11 shrink-0 items-center text-sm font-medium text-blue-800 underline" href={email.source_url} rel="noreferrer noopener" target="_blank">View source page</a>
        </li>)}
      </ul> : <p className="mt-3 rounded-lg bg-slate-50 px-4 py-3 text-sm text-slate-600">No public business emails have been recorded yet.</p>}
    </div>
    <p className="mt-5 border-t border-slate-100 pt-4 text-xs leading-5 text-slate-500">
      Only explicitly published addresses are stored. The extractor does not guess addresses, bypass login or access restrictions, or follow links to unrelated sites. A terms check is not automatic; run this only where you are permitted to do so.
    </p>
  </section>;
}
