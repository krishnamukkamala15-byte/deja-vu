import type {
  FeedbackRequest,
  FeedbackResponse,
  HealthResponse,
  TriageCompareResponse,
} from "./types";

async function handleJson<T>(resp: Response): Promise<T> {
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try {
      const body = await resp.json();
      if (body?.detail) {
        detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
      }
    } catch {
      // ignore parse failure
    }
    throw new Error(detail);
  }
  return resp.json() as Promise<T>;
}

export async function fetchHealth(): Promise<HealthResponse> {
  const resp = await fetch("/health");
  return handleJson<HealthResponse>(resp);
}

export async function fetchStoredIncidentCount(): Promise<number> {
  const resp = await fetch("/api/incidents");
  const items = await handleJson<unknown[]>(resp);
  return Array.isArray(items) ? items.length : 0;
}

export async function compareTriage(alertText: string): Promise<TriageCompareResponse> {
  const resp = await fetch("/api/triage/compare", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ alert_text: alertText }),
  });
  return handleJson<TriageCompareResponse>(resp);
}

export async function recordFeedback(payload: FeedbackRequest): Promise<FeedbackResponse> {
  const resp = await fetch("/api/feedback", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return handleJson<FeedbackResponse>(resp);
}
