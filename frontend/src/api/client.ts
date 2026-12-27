import type {
  Agent,
  AgentReviews,
  ApproveBody,
  Artifact,
  Campaign,
  CampaignCreate,
  CampaignStatusSnapshot,
  CancelResult,
  DecisionResult,
  Health,
  ReputationHistory,
  ReputationRules,
  RunAccepted,
  ScenarioEventsPage,
  ScenarioList,
  ScenarioName,
  ScenarioReport,
  ScenarioRunStatusView,
  ScenarioStarted,
  TimelinePage,
  Verification,
} from "./types";

export interface FieldError {
  loc: (string | number)[];
  msg: string;
}

/** An HTTP error from the backend, decoded from its problem+json body. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string | null;
  readonly fieldErrors: FieldError[];
  readonly detail: unknown;

  constructor(status: number, message: string, code: string | null, detail: unknown) {
    super(message);
    this.status = status;
    this.code = code;
    this.detail = detail;
    this.fieldErrors = Array.isArray(detail) ? (detail as FieldError[]) : [];
  }
}

function toApiError(status: number, body: unknown): ApiError {
  const problem = (body ?? {}) as { title?: string; detail?: unknown };
  const detail = problem.detail;
  if (Array.isArray(detail)) {
    return new ApiError(status, "Some fields need attention.", "validation_error", detail);
  }
  if (detail && typeof detail === "object") {
    const d = detail as { code?: string; message?: string };
    return new ApiError(status, d.message ?? problem.title ?? `HTTP ${status}`, d.code ?? null, d);
  }
  if (typeof detail === "string") return new ApiError(status, detail, null, detail);
  // The Vite proxy answers 502/503/504 without a JSON body when uvicorn is not running.
  if ([502, 503, 504].includes(status)) return new ApiError(status, "The local API on port 8000 is not reachable. Start uvicorn, then retry.", "network", null);
  return new ApiError(status, problem.title ?? `HTTP ${status}`, null, body);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      ...init,
      headers: { accept: "application/json", "content-type": "application/json", ...init?.headers },
    });
  } catch {
    throw new ApiError(0, "The backend is not reachable. Is uvicorn running on port 8000?", "network", null);
  }
  const text = await response.text();
  let body: unknown = null;
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = text;
    }
  }
  if (!response.ok) throw toApiError(response.status, body);
  return body as T;
}

const post = <T>(path: string, body?: unknown) =>
  request<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });

const q = (params: Record<string, string | number | boolean | undefined>) => {
  const entries = Object.entries(params).filter(([, v]) => v !== undefined);
  return entries.length ? `?${new URLSearchParams(entries.map(([k, v]) => [k, String(v)]))}` : "";
};

export const api = {
  health: () => request<Health>("/health"),

  agents: (includeTest = true) => request<Agent[]>(`/api/agents${q({ include_test: includeTest })}`),
  agent: (ref: string) => request<Agent>(`/api/agents/${encodeURIComponent(ref)}`),
  reputation: (ref: string) =>
    request<ReputationHistory>(`/api/agents/${encodeURIComponent(ref)}/reputation`),
  reviews: (ref: string) => request<AgentReviews>(`/api/agents/${encodeURIComponent(ref)}/reviews`),
  rules: () => request<ReputationRules>("/api/reputation/rules"),

  campaigns: () => request<Campaign[]>("/api/campaigns"),
  campaign: (id: string) => request<Campaign>(`/api/campaigns/${id}`),
  createCampaign: (brief: CampaignCreate) => post<Campaign>("/api/campaigns", brief),
  run: (id: string) => post<RunAccepted>(`/api/campaigns/${id}/run`),
  status: (id: string) => request<CampaignStatusSnapshot>(`/api/campaigns/${id}/status`),
  timeline: (id: string, after = 0, limit = 1000) =>
    request<TimelinePage>(`/api/campaigns/${id}/timeline${q({ after, limit })}`),
  approve: (id: string, body: ApproveBody) => post<DecisionResult>(`/api/campaigns/${id}/approve`, body),
  reject: (id: string, reason: string, artifactId: string) =>
    post<DecisionResult>(`/api/campaigns/${id}/reject`, { reason, artifact_id: artifactId }),
  cancel: (id: string, reason: string) =>
    post<CancelResult>(`/api/campaigns/${id}/cancel`, { reason }),

  artifact: (id: string) => request<Artifact>(`/api/artifacts/${id}`),
  verification: (id: string) => request<Verification>(`/api/verifications/${id}`),

  scenarios: () => request<ScenarioList>("/api/scenarios"),
  runScenario: (name: ScenarioName) => post<ScenarioStarted>(`/api/scenarios/${name}/run`),
  scenarioRun: (runId: string) => request<ScenarioRunStatusView>(`/api/scenarios/runs/${runId}`),
  cancelScenario: (runId: string) => post<unknown>(`/api/scenarios/runs/${runId}/cancel`),
  scenarioEvents: (runId: string, after = 0, limit = 500) =>
    request<ScenarioEventsPage>(`/api/scenarios/runs/${runId}/events${q({ after, limit })}`),
  scenarioReport: (runId: string) =>
    request<ScenarioReport>(`/api/scenarios/runs/${runId}/report${q({ format: "json" })}`),
};

export const urls = {
  preview: (artifactId: string) => `/api/artifacts/${artifactId}/preview`,
  release: (artifactId: string) => `/api/artifacts/${artifactId}/release`,
  stream: (campaignId: string, after: number) =>
    `/api/campaigns/${campaignId}/events/stream${q({ after, close_on_idle: true })}`,
  reportMarkdown: (runId: string) => `/api/scenarios/runs/${runId}/report?format=md`,
  reportJson: (runId: string) => `/api/scenarios/runs/${runId}/report?format=json`,
};
