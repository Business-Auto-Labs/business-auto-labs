function resolveApiBaseUrl(): string {
  const configured = process.env.NEXT_PUBLIC_API_BASE_URL?.trim();
  if (typeof window === "undefined") {
    return configured || "http://127.0.0.1:8000";
  }

  const browserHost = window.location.hostname;
  const browserUrl = `${window.location.protocol}//${browserHost}:8000`;
  if (!configured) return browserUrl;

  try {
    const configuredUrl = new URL(configured);
    const localHosts = new Set(["localhost", "127.0.0.1", "[::1]"]);
    if (localHosts.has(configuredUrl.hostname) && localHosts.has(browserHost)) {
      configuredUrl.hostname = browserHost;
    }
    return configuredUrl.toString();
  } catch {
    return configured;
  }
}

export const API_BASE_URL = resolveApiBaseUrl().replace(/\/+$/, "");

export interface BackendHealth {
  status: "healthy";
  service: "backend";
}

export async function fetchBackendHealth(signal: AbortSignal): Promise<BackendHealth> {
  const response = await fetch(API_BASE_URL + "/health", {
    method: "GET",
    headers: { Accept: "application/json" },
    cache: "no-store",
    signal,
  });

  if (!response.ok) {
    throw new Error("Health check failed with HTTP " + response.status + ".");
  }

  const payload: unknown = await response.json();
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
    throw new Error("The backend returned an invalid health response.");
  }

  const body = payload as Record<string, unknown>;
  if (body.status !== "healthy" || body.service !== "backend") {
    throw new Error("The backend returned an unexpected health status.");
  }

  return { status: "healthy", service: "backend" };
}
