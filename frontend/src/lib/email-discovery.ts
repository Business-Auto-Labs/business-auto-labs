import { API_BASE_URL } from "./api";

export interface EmailDiscoverySelection {
  country_id: number;
  niche_id: number;
  region_id?: number;
  city_id?: number;
}

export interface EmailDiscoveryJob {
  id: number;
  status: "queued" | "running" | "completed" | "completed_with_errors" | "failed" | string;
  requested_businesses: number;
  businesses_processed: number;
  websites_accessed: number;
  emails_discovered: number;
  businesses_without_email: number;
  failed_website_requests: number;
  cached_lookups: number;
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  error_message: string | null;
}

export interface PublicBusinessEmail {
  id: number;
  lead_id: number;
  business_name: string;
  email_address: string;
  source_url: string;
  discovered_at: string | null;
  email_type: string | null;
  extraction_method: string;
}

async function emailRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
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
    throw new Error(message);
  }
  return body as T;
}

export function listEmailDiscoveryJobs(): Promise<EmailDiscoveryJob[]> {
  return emailRequest("/api/v1/email-discovery/jobs");
}

export function startEmailDiscovery(
  selection: EmailDiscoverySelection & { max_businesses: number; confirm_compliance: boolean },
): Promise<EmailDiscoveryJob> {
  return emailRequest("/api/v1/email-discovery/jobs", {
    method: "POST",
    body: JSON.stringify(selection),
  });
}

export function listPublicBusinessEmails(): Promise<PublicBusinessEmail[]> {
  return emailRequest("/api/v1/email-discovery/emails?limit=50");
}
