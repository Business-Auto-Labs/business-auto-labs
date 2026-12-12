import { API_BASE_URL } from "./api";

export interface QualificationFactor {
  key: string;
  label: string;
  status: "observed" | "not_observed" | "not_recorded" | string;
  points_awarded: number;
  points_available: number;
  explanation: string;
  evidence?: string;
}

export interface QualificationEvidence {
  online_enquiry?: boolean | null;
  booking_process?: boolean | null;
  business_size_indicator?: string | null;
  specific_opportunity?: string | null;
  automation_benefit?: boolean | null;
  cost_saving_potential?: boolean | null;
  evidence_notes?: string | null;
  evidence_source_url?: string | null;
}

export interface ScoreHistoryItem {
  id: number;
  score: number;
  score_type: string;
  actor_name: string | null;
  notes: string | null;
  created_at: string | null;
}

export interface QualificationLead {
  id: number;
  business_name: string;
  business_category: string | null;
  niche: { id: number; name: string; slug: string };
  country: string | null;
  region: string | null;
  city: string | null;
  website: string | null;
  public_email: string | null;
  public_phone: string | null;
  source_url: string | null;
  status: string;
  score: number;
  qualification_level: string;
  score_state: "preview" | "calculated" | "manual_override" | "rules_changed" | "legacy_score" | string;
  reasons: string[];
  factors: QualificationFactor[];
  potential_opportunities: string[];
  score_note: string;
  qualification_evidence: QualificationEvidence;
  score_history: ScoreHistoryItem[];
}

export interface QualificationLeadList {
  items: QualificationLead[];
  total: number;
  limit: number;
  offset: number;
  actor_attribution: string;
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
    let message = `The request failed with HTTP ${response.status}.`;
    if (body && typeof body === "object" && "detail" in body && typeof body.detail === "string") {
      message = body.detail;
    }
    throw new Error(message);
  }
  return body as T;
}

export function fetchQualificationLeads(options: { limit?: number; offset?: number; nicheId?: number } = {}): Promise<QualificationLeadList> {
  const params = new URLSearchParams({ limit: String(options.limit ?? 100), offset: String(options.offset ?? 0) });
  if (options.nicheId) params.set("niche_id", String(options.nicheId));
  return request(`/api/v1/qualification/leads?${params.toString()}`);
}

export function recalculateQualificationBatch(options: { limit?: number; offset?: number } = {}): Promise<{ updated: number; total: number; next_offset: number; done: boolean; manual_overrides_preserved: boolean }> {
  const params = new URLSearchParams({ limit: String(options.limit ?? 100), offset: String(options.offset ?? 0) });
  return request(`/api/v1/qualification/leads/recalculate-batch?${params.toString()}`, { method: "POST" });
}

export function recalculateLeadScore(leadId: number): Promise<QualificationLead> {
  return request(`/api/v1/qualification/leads/${leadId}/recalculate`, { method: "POST" });
}

export function updateLeadEvidence(leadId: number, evidence: QualificationEvidence): Promise<QualificationLead> {
  return request(`/api/v1/qualification/leads/${leadId}/evidence`, {
    method: "PATCH",
    body: JSON.stringify(evidence),
  });
}

export function manuallyAdjustLeadScore(leadId: number, value: { score: number; actor_name: string; reason: string }): Promise<QualificationLead> {
  return request(`/api/v1/qualification/leads/${leadId}/score`, {
    method: "PATCH",
    body: JSON.stringify(value),
  });
}
