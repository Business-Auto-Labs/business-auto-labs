import { useCallback, useEffect, useState } from "react";
import {
  listEmailValidationContacts,
  recheckEmailContact,
  type EmailValidationContact,
  type EmailValidationFilter,
} from "../src/lib/email-validation";

const cardClass = "rounded-2xl border border-slate-200 bg-white p-5 sm:p-6";
const buttonClass = "inline-flex min-h-10 items-center justify-center rounded-lg bg-brand-primary px-4 py-2 text-sm font-semibold text-white transition-colors hover:bg-blue-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-primary focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60";
const secondaryButtonClass = "inline-flex min-h-10 items-center justify-center rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-700 transition-colors hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-primary focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60";
const inputClass = "mt-1.5 block min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-950 shadow-sm outline-none focus:border-brand-primary focus:ring-2 focus:ring-blue-100";

const filters: Array<[EmailValidationFilter, string]> = [
  ["all", "All public emails"],
  ["syntax_valid", "Syntax valid"],
  ["domain_valid", "Domain valid"],
  ["mx_present", "MX present"],
  ["invalid", "Invalid"],
  ["risky", "Risky"],
  ["unknown", "Unknown"],
  ["not_checked", "Not checked"],
];

function humanize(value: string): string {
  const labels: Record<string, string> = {
    valid_syntax: "Valid syntax",
    invalid_syntax: "Invalid syntax",
    domain_valid: "Domain valid",
    domain_invalid: "Domain invalid",
    mx_present: "MX present",
    mx_missing: "MX missing",
    not_risky: "No DNS risk flag",
    not_checked: "Not checked",
  };
  return labels[value] || value.replaceAll("_", " ").replace(/^./, (letter) => letter.toUpperCase());
}

function formatDate(value: string | null): string {
  if (!value) return "Not checked yet";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? "Not checked yet" : parsed.toLocaleString();
}

export function EmailValidationPanel() {
  const [filter, setFilter] = useState<EmailValidationFilter>("all");
  const [contacts, setContacts] = useState<EmailValidationContact[]>([]);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(async (nextFilter = filter) => {
    setError(null);
    setContacts(await listEmailValidationContacts(nextFilter));
  }, [filter]);

  useEffect(() => {
    let mounted = true;
    listEmailValidationContacts(filter)
      .then((rows) => { if (mounted) setContacts(rows); })
      .catch((reason: unknown) => {
        if (mounted) setError(reason instanceof Error ? reason.message : "Email validation results could not be loaded.");
      })
      .finally(() => { if (mounted) setLoading(false); });
    return () => { mounted = false; };
  }, [filter]);

  async function handleRecheck(contactId: number) {
    setBusyId(contactId);
    setError(null);
    try {
      await recheckEmailContact(contactId);
      await reload();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "This email could not be checked.");
    } finally {
      setBusyId(null);
    }
  }

  return <section className={cardClass} aria-labelledby="email-validation-title">
    <div className="flex flex-wrap items-start justify-between gap-4">
      <div className="max-w-3xl">
        <p className="text-sm font-semibold text-brand-primary">Phase 6</p>
        <h2 className="mt-1 text-xl font-semibold text-slate-950" id="email-validation-title">Free email validation</h2>
        <p className="mt-2 text-sm leading-6 text-slate-600">
          Checks syntax and public DNS records (MX, A, and AAAA). It does not connect to mail servers or confirm that a specific mailbox exists.
        </p>
      </div>
      <button className={secondaryButtonClass} disabled={loading || busyId !== null} onClick={() => void reload().catch((reason: unknown) => setError(reason instanceof Error ? reason.message : "Email validation results could not be loaded."))} type="button">Refresh results</button>
    </div>

    <div className="mt-5 max-w-sm">
      <label className="block text-sm font-medium text-slate-800" htmlFor="email-validation-filter">Filter emails</label>
      <select className={inputClass} id="email-validation-filter" onChange={(event) => setFilter(event.target.value as EmailValidationFilter)} value={filter}>
        {filters.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select>
    </div>

    {error ? <p className="mt-4 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800" role="alert">{error}</p> : null}
    {loading ? <p className="mt-4 text-sm text-slate-600" role="status">Loading email validation results…</p>
      : contacts.length ? <div className="mt-5 space-y-3">
        {contacts.map((contact) => <article className="rounded-xl border border-slate-200 p-4" key={contact.lead_contact_id}>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0">
              <h3 className="font-semibold text-slate-950">{contact.business_name}</h3>
              <p className="mt-1 break-all text-sm text-slate-700">{contact.email_address}</p>
              <p className="mt-1 text-xs text-slate-500">Last checked: {formatDate(contact.checked_at)}</p>
            </div>
            <button className={buttonClass} disabled={busyId !== null} onClick={() => void handleRecheck(contact.lead_contact_id)} type="button">
              {busyId === contact.lead_contact_id ? "Checking DNS…" : "Recheck"}
            </button>
          </div>
          <dl className="mt-4 grid gap-3 text-sm sm:grid-cols-2 lg:grid-cols-5">
            {([["Overall", contact.status], ["Syntax", contact.syntax_status], ["Domain", contact.domain_status], ["MX", contact.mx_status], ["Mailbox", contact.mailbox_status]] as const).map(([label, value]) => <div className="rounded-lg bg-slate-50 px-3 py-2" key={label}>
              <dt className="text-xs text-slate-500">{label}</dt>
              <dd className="mt-1 font-medium text-slate-900">{label === "Overall" && contact.syntax_status === "not_checked" && contact.status !== "not_checked" ? `Legacy result: ${humanize(value)}` : humanize(value)}</dd>
            </div>)}
          </dl>
          {contact.result_details ? <p className="mt-3 text-sm leading-6 text-slate-600">{contact.result_details}</p> : null}
        </article>)}
      </div> : <p className="mt-4 rounded-xl bg-slate-50 px-4 py-5 text-sm leading-6 text-slate-600">
        No public email contacts match this filter. Discover public emails first, or choose a different filter.
      </p>}
    <p className="mt-5 border-t border-slate-100 pt-4 text-xs leading-5 text-slate-500">
      An MX record only shows that a domain advertises mail handling. Catch-all servers, filtering, and delayed bounces mean DNS cannot confirm a mailbox. “Unknown” is not a promise of delivery.
    </p>
  </section>;
}
