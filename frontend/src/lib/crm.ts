import { API_BASE_URL } from "./api";

export const LEAD_STATUSES = [
  { value: "new", label: "New" },
  { value: "discovered", label: "Discovered" },
  { value: "email_found", label: "Email found" },
  { value: "verified", label: "Verified" },
  { value: "contact_attempted", label: "Contact attempted" },
  { value: "interested", label: "Interested" },
  { value: "demo_scheduled", label: "Demo scheduled" },
  { value: "proposal_sent", label: "Proposal sent" },
  { value: "won", label: "Won" },
  { value: "lost", label: "Lost" },
  { value: "do_not_contact", label: "Do not contact" },
] as const;

export type LeadStatus = (typeof LEAD_STATUSES)[number]["value"];
export type UserRole = "administrator" | "manager" | "team_member";

export interface CrmUser {
  id: number;
  display_name: string;
  email: string;
  role: UserRole;
  is_active: boolean;
}

export interface CrmSession {
  setup_required: boolean;
  user: CrmUser | null;
}

export interface DashboardMetrics {
  total_leads: number;
  new_leads: number;
  leads_with_public_emails: number;
  leads_with_valid_syntax_and_domain: number;
  contacted_leads: number;
  interested_leads: number;
  meetings_scheduled: number;
  proposals_sent: number;
  won_clients: number;
  lost_leads: number;
  status_counts: Record<LeadStatus, number>;
}

export interface FilterOption {
  id: number;
  name: string;
  country_id?: number;
  region_id?: number;
}

export interface CrmOptions {
  countries: FilterOption[];
  regions: FilterOption[];
  cities: FilterOption[];
  niches: FilterOption[];
  sources: FilterOption[];
}

export interface CrmFilters {
  q: string;
  country_id: number | null;
  region_id: number | null;
  city_id: number | null;
  niche_id: number | null;
  score_min: number | null;
  score_max: number | null;
  contact_filter: "all" | "any" | "phone" | "email" | "email_only" | "both" | "none";
  status: LeadStatus | "";
  source_id: number | null;
  sort: "business_name" | "score" | "status" | "created_at" | "discovered_at";
  direction: "asc" | "desc";
}

export interface CrmLead {
  id: number;
  business_name: string;
  business_category: string | null;
  niche_id: number;
  niche: string | null;
  country_id: number;
  country: string | null;
  region_id: number | null;
  region: string | null;
  city_id: number | null;
  city: string | null;
  address: string | null;
  website: string | null;
  public_phone: string | null;
  public_email: string | null;
  email_validation_status: string;
  syntax_status: string;
  domain_status: string;
  mx_status: string;
  source: string | null;
  source_id: number | null;
  source_url: string | null;
  discovered_at: string | null;
  created_at: string;
  updated_at: string;
  score: number;
  status: LeadStatus;
  status_label: string;
  assigned_user_id: number | null;
  assigned_user: string | null;
}

export interface CrmLeadPage {
  items: CrmLead[];
  total: number;
  limit: number;
  offset: number;
}

export interface CrmReminder {
  id: number;
  due_at: string;
  notes: string | null;
  is_completed: boolean;
  user_id: number;
  user: string;
}

export interface CampaignSummary {
  id: number;
  name: string;
  description: string | null;
  status: "draft" | "preparing" | "archived";
  created_at: string;
  updated_at: string;
  contact_count: number;
  draft_count: number;
}

export interface CampaignContact {
  id: number;
  lead_id: number;
  business_name: string;
  email: string | null;
  status: string;
  created_at: string;
}

export interface CampaignDraft {
  id: number;
  lead_id: number | null;
  subject: string;
  body: string;
  status: string;
  updated_at: string;
}

export interface CampaignDetail extends CampaignSummary {
  niches: FilterOption[];
  contacts: CampaignContact[];
  drafts: CampaignDraft[];
  contacts_truncated: boolean;
  drafts_truncated: boolean;
}

export interface EligibleCampaignLead {
  id: number;
  business_name: string;
  email: string;
  niche: string | null;
  country: string | null;
  region: string | null;
  city: string | null;
  score: number;
}

export interface CrmLeadDetail extends CrmLead {
  notes: string | null;
  latitude: number | null;
  longitude: number | null;
  email: {
    email_address: string | null;
    status: string;
    syntax_status: string;
    domain_status: string;
    mx_status: string;
    mailbox_status: string;
    checked_at: string | null;
  };
  contacts: { id: number; type: string; value: string; is_primary: boolean }[];
  sources: { source: string | null; url: string; is_original: boolean; discovered_at: string | null }[];
  assignment: { user_id: number; user: string; team_id: number | null } | null;
  activity_history: { id: number; type: string; details: string | null; at: string; actor: string }[];
  reminders: CrmReminder[];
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
    if (body && typeof body === "object" && "detail" in body && typeof body.detail === "string") {
      message = body.detail;
    }
    throw new Error(message);
  }
  return body as T;
}

function filterParams(filters: Partial<CrmFilters>): URLSearchParams {
  const params = new URLSearchParams();
  const fields: (keyof CrmFilters)[] = [
    "q", "country_id", "region_id", "city_id", "niche_id", "score_min",
    "score_max", "contact_filter", "status", "source_id", "sort", "direction",
  ];
  for (const field of fields) {
    const value = filters[field];
    if (value !== null && value !== undefined && value !== "") params.set(field, String(value));
  }
  return params;
}

export function fetchCrmSession(): Promise<CrmSession> {
  return request("/api/v1/crm/session");
}

export function setupCrmAdministrator(value: { display_name: string; email: string; password: string }): Promise<{ user: CrmUser }> {
  return request("/api/v1/crm/setup", { method: "POST", body: JSON.stringify(value) });
}

export function loginToCrm(value: { email: string; password: string }): Promise<{ user: CrmUser }> {
  return request("/api/v1/crm/login", { method: "POST", body: JSON.stringify(value) });
}

export function logoutFromCrm(): Promise<{ logged_out: boolean }> {
  return request("/api/v1/crm/logout", { method: "POST" });
}

export function fetchCrmDashboard(): Promise<DashboardMetrics> {
  return request("/api/v1/crm/dashboard");
}

export function fetchCrmOptions(): Promise<CrmOptions> {
  return request("/api/v1/crm/filters");
}

export function fetchCrmTeam(): Promise<CrmUser[]> {
  return request("/api/v1/crm/team");
}

export function createCrmTeamMember(value: {
  display_name: string;
  email: string;
  role: UserRole;
  temporary_password: string;
}): Promise<CrmUser> {
  return request("/api/v1/crm/team", { method: "POST", body: JSON.stringify(value) });
}

export function updateCrmTeamMember(userId: number, value: { role: UserRole; is_active: boolean }): Promise<CrmUser> {
  return request("/api/v1/crm/team/" + userId, { method: "PATCH", body: JSON.stringify(value) });
}

export function fetchCrmLeads(filters: Partial<CrmFilters>, limit = 50, offset = 0): Promise<CrmLeadPage> {
  const params = filterParams(filters);
  params.set("limit", String(limit));
  params.set("offset", String(offset));
  return request("/api/v1/crm/leads?" + params.toString());
}

export function fetchCrmLead(leadId: number): Promise<CrmLeadDetail> {
  return request("/api/v1/crm/leads/" + leadId);
}

export function updateCrmLeadStatus(leadId: number, status: LeadStatus, note?: string): Promise<{ id: number; status: LeadStatus; status_label: string }> {
  return request("/api/v1/crm/leads/" + leadId + "/status", {
    method: "POST",
    body: JSON.stringify({ status, note: note || null }),
  });
}

export function bulkUpdateCrmLeadStatus(leadIds: number[], status: LeadStatus): Promise<{ updated: number; status: LeadStatus; status_label: string }> {
  return request("/api/v1/crm/leads/bulk-status", {
    method: "POST",
    body: JSON.stringify({ lead_ids: leadIds, status }),
  });
}

export function addCrmLeadNote(leadId: number, note: string): Promise<unknown> {
  return request("/api/v1/crm/leads/" + leadId + "/notes", {
    method: "POST",
    body: JSON.stringify({ note }),
  });
}

export function assignCrmLead(leadId: number, userId: number): Promise<unknown> {
  return request("/api/v1/crm/leads/" + leadId + "/assign", {
    method: "POST",
    body: JSON.stringify({ user_id: userId }),
  });
}

export function scheduleCrmFollowUp(leadId: number, value: { due_at: string; notes: string }): Promise<CrmReminder> {
  return request("/api/v1/crm/leads/" + leadId + "/reminders", {
    method: "POST",
    body: JSON.stringify({ due_at: value.due_at, notes: value.notes || null }),
  });
}

export function completeCrmReminder(reminderId: number): Promise<{ id: number; is_completed: boolean }> {
  return request("/api/v1/crm/reminders/" + reminderId + "/complete", { method: "POST" });
}

export async function exportCrmLeads(filters: Partial<CrmFilters>): Promise<Blob> {
  const params = filterParams(filters);
  const response = await fetch(API_BASE_URL + "/api/v1/crm/leads/export?" + params.toString(), {
    credentials: "include",
    headers: { Accept: "text/csv" },
    cache: "no-store",
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const message = body && typeof body === "object" && "detail" in body && typeof body.detail === "string"
      ? body.detail
      : "CSV export failed with HTTP " + response.status + ".";
    throw new Error(message);
  }
  return response.blob();
}

export function fetchCampaigns(): Promise<CampaignSummary[]> {
  return request("/api/v1/crm/campaigns");
}

export function fetchCampaign(campaignId: number): Promise<CampaignDetail> {
  return request("/api/v1/crm/campaigns/" + campaignId);
}

export function createCampaign(value: { name: string; description: string; niche_ids: number[] }): Promise<CampaignDetail> {
  return request("/api/v1/crm/campaigns", { method: "POST", body: JSON.stringify(value) });
}

export function fetchEligibleCampaignLeads(filters: {
  niche_id: number | null;
  country_id: number | null;
  region_id: number | null;
  city_id: number | null;
  q: string;
}, limit = 50): Promise<{ items: EligibleCampaignLead[]; showing: number; candidates_checked: number; limit: number }> {
  const params = new URLSearchParams({ limit: String(limit) });
  for (const [key, value] of Object.entries(filters)) {
    if (value !== null && value !== "") params.set(key, String(value));
  }
  return request("/api/v1/crm/campaigns/leads/eligible?" + params.toString());
}

export function addCampaignContacts(campaignId: number, leadIds: number[]): Promise<{ added: number; already_in_campaign: number }> {
  return request("/api/v1/crm/campaigns/" + campaignId + "/contacts", {
    method: "POST",
    body: JSON.stringify({ lead_ids: leadIds }),
  });
}

export function createCampaignDraft(campaignId: number, value: { subject: string; body: string; lead_id: number | null }): Promise<CampaignDraft> {
  return request("/api/v1/crm/campaigns/" + campaignId + "/drafts", { method: "POST", body: JSON.stringify(value) });
}

export function updateCampaignDraft(draftId: number, value: { subject: string; body: string }): Promise<CampaignDraft> {
  return request("/api/v1/crm/campaigns/drafts/" + draftId, { method: "PATCH", body: JSON.stringify(value) });
}
