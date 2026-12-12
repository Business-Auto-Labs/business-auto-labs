import { API_BASE_URL } from "./api";

export type EmailValidationFilter =
  | "all"
  | "syntax_valid"
  | "domain_valid"
  | "mx_present"
  | "invalid"
  | "risky"
  | "unknown"
  | "not_checked";

export interface EmailValidationContact {
  lead_contact_id: number;
  lead_id: number;
  business_name: string;
  email_address: string;
  is_public: boolean;
  status: string;
  syntax_status: string;
  domain_status: string;
  mx_status: string;
  risk_status: string;
  mailbox_status: string;
  dns_records: Record<string, unknown>;
  result_details: string | null;
  checked_at: string | null;
}

async function validationRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(API_BASE_URL + path, {
    ...init,
    credentials: "include",
    headers: { Accept: "application/json", ...(init?.headers || {}) },
    cache: "no-store",
  });
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = body && typeof body === "object" && "detail" in body
      ? (body as { detail?: unknown }).detail : null;
    throw new Error(typeof detail === "string" ? detail : `Email validation failed with HTTP ${response.status}.`);
  }
  return body as T;
}

export function listEmailValidationContacts(filter: EmailValidationFilter): Promise<EmailValidationContact[]> {
  return validationRequest(`/api/v1/email-validation/contacts?filter=${filter}&limit=500`);
}

export function recheckEmailContact(contactId: number): Promise<EmailValidationContact> {
  return validationRequest(`/api/v1/email-validation/contacts/${contactId}/recheck`, { method: "POST" });
}
