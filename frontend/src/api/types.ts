// API types. Typed endpoints mirror the Pydantic schemas in OpenAPI; the Phase 5/6 endpoints
// return plain dicts, so their interfaces mirror responses captured from the running backend
// (docs/api/examples). Optional (`?`) and `| null` mean the backend can omit or null them.

export type CampaignStatus =
  | "submitted"
  | "planning"
  | "discovering"
  | "planned"
  | "rendering"
  | "awaiting_verification"
  | "verifying"
  | "verification_failed"
  | "reassigning"
  | "needs_review"
  | "verified"
  | "approved"
  | "released"
  | "cancelled"
  | "planning_failed"
  | "render_failed"
  | "needs_human"
  | "human_rejected";

export type ArtifactVerificationStatus =
  | "pending_verification"
  | "verified"
  | "failed"
  | "needs_review"
  | "approved"
  | "rejected_by_human";

export type Verdict = "pass" | "fail" | "needs_review";

// ---- health ---------------------------------------------------------------------------------
export interface Health {
  status: string;
  database: string;
  agents: number;
  ffmpeg: boolean;
  tesseract: boolean;
  ollama: string;
}

// ---- agents ---------------------------------------------------------------------------------
export interface Agent {
  id: string;
  handle: string;
  display_name: string;
  role: string;
  description: string;
  owner: { id: string; name: string; is_synthetic: boolean };
  capabilities: string[];
  permissions: string[];
  status: string;
  available: boolean;
  is_test_agent: boolean;
  public_key: string;
  key_fingerprint: string;
  reputation: number;
  created_at: string;
}

export interface LedgerEntry {
  id: string;
  rule_id: string;
  category: string;
  previous_score: number;
  delta: number;
  new_score: number;
  evidence_type: string;
  evidence_id: string;
  task_ref: string | null;
  campaign_id: string | null;
  explanation: string;
  created_at: string;
}

export interface ReputationHistory {
  agent_id: string;
  handle: string;
  score: number;
  status: string;
  neutral_start: number;
  ledger: LedgerEntry[];
}

export interface ReputationRule {
  delta: number;
  category: string;
  evidence_type: string;
  description: string;
}

export interface ReputationRules {
  rules: Record<string, ReputationRule>;
  no_effect: Record<string, string>;
}

export interface Review {
  id?: string;
  source?: string;
  reviewer_handle?: string | null;
  subject?: string;
  rating?: number;
  comment?: string;
  status?: string;
  reasons?: string[];
  flags?: string[];
  misconduct?: string[];
  reputation_effect?: number;
  created_at?: string;
}

export interface AgentReviews {
  agent: string;
  reputation: number;
  accepted: number;
  rejected: number;
  note: string;
  reviews: Review[];
}

// ---- campaigns ------------------------------------------------------------------------------
export interface CampaignCreate {
  business_name: string;
  location?: string | null;
  product: string;
  objective: "product_promotion" | "brand_awareness" | "seasonal_sale" | "event_promotion";
  target_audience: string;
  brand_colors: string[];
  currency?: "USD" | "EUR" | "GBP" | "ZAR" | "ZWG";
  original_price?: string | null;
  discount_percent?: string | null;
  sale_price?: string | null;
  start_date: string;
  end_date: string;
  call_to_action: string;
  website?: string | null;
  additional_claims?: string[];
  duration_seconds?: 15 | 20 | 30;
  video_format?: "9:16" | "16:9";
  creative_style?: "lifestyle" | "product_showcase" | "bold_typography";
}

export interface CampaignFacts {
  canonical: Record<string, string | string[] | null>;
  formatted: Record<string, string>;
  approved_claims: string[];
  sha256: string;
  integrity_ok: boolean;
}

export interface Campaign {
  id: string;
  version: number;
  parent_campaign_id: string | null;
  status: CampaignStatus;
  locked: boolean;
  objective: string;
  target_audience: string;
  brand_colors: string[];
  duration_seconds: number;
  video_format: string;
  creative_style: string;
  created_at: string;
  facts: CampaignFacts;
}

export interface RunAccepted {
  execution_id: string;
  campaign_id: string;
  status: string;
  acknowledge_ms: number;
  events: string;
  status_url: string;
}

export interface Partner {
  agent_id: string;
  handle: string;
  reputation: number;
  status: string;
  score: number | null;
  is_test_agent: boolean;
}

export interface ExecutionMetrics {
  acknowledge_ms?: number;
  planning_total_ms?: number;
  planning_llm_ms?: number;
  discovery_ms?: number;
  strategy_source?: string;
  render_ms?: number[];
  verification_ms?: number[];
  reassignment_ms?: number[];
  automated_total_ms?: number;
  [key: string]: unknown;
}

export interface CampaignStatusSnapshot {
  campaign_id: string;
  business: string;
  status: CampaignStatus;
  stage: string;
  resting: boolean;
  active_job_id: string | null;
  execution: {
    id: string;
    status: string;
    stage: string;
    scenario: string | null;
    error: string | null;
    started_at: string | null;
    automation_finished_at: string | null;
    human_decision_at: string | null;
    metrics: ExecutionMetrics;
  } | null;
  plan: {
    id: string;
    version: number;
    strategy_source: string;
    reassignment: unknown;
  } | null;
  partners: { producer: Partner | null; verifier: Partner | null } | null;
  artifact: {
    id: string;
    sha256: string;
    template_id: string | null;
    verification_status: ArtifactVerificationStatus;
    preview_url: string;
  } | null;
  verification: {
    id: string;
    verdict: Verdict;
    category: string;
    explanation: string;
    artifact_id: string;
    ocr_min_confidence: number | null;
  } | null;
  approval: {
    required: boolean;
    decision: string | null;
    artifact_id: string | null;
    acknowledged_uncertainty: boolean | null;
  };
  release: { eligible: boolean; released: boolean; url: string | null };
  next_actions: string[];
  last_event_id: number;
}

// ---- timeline / events ----------------------------------------------------------------------
export interface EventAgent {
  handle: string;
  agent_id: string | null;
  kind: "agent" | "system" | string;
  is_test_agent: boolean;
}

export interface EventProgress {
  done: number;
  total: number;
  unit: string;
}

export interface TimelineEvent {
  id: number;
  event_id: string;
  campaign_id: string | null;
  timestamp: string;
  type: string;
  action: string;
  outcome: string;
  agent: EventAgent;
  state: string;
  stage: string;
  explanation: string;
  evidence_refs: string[];
  duration_ms: number | null;
  progress: EventProgress | null;
  data: Record<string, unknown> | null;
  hash: string;
  // Present on scenario replay events only.
  scenario_run_id?: string;
  sandbox?: boolean;
  fixture?: boolean;
  decision?: string;
  reputation?: {
    before: number | null;
    after: number | null;
    delta: number | null;
    rule: string | null;
    reason: string | null;
  } | null;
}

export interface TimelinePage {
  campaign_id: string;
  after: number;
  count: number;
  next_after: number;
  events: TimelineEvent[];
}

export interface StreamEnd {
  last_event_id: number;
  state: string;
  reason: "idle" | "history" | string;
}

// ---- artifacts / verification ---------------------------------------------------------------
export interface Artifact {
  id: string;
  campaign_id: string;
  producer_id: string;
  created_at: string;
  sha256: string;
  size_bytes: number;
  width: number;
  height: number;
  duration_seconds: number;
  fps: number;
  codec: string;
  render_ms: number | null;
  template_id: string | null;
  verification_status: ArtifactVerificationStatus;
  manifest_sha256: string | null;
  submission_message_id: string | null;
  notice: string | null;
}

export interface Check {
  check: string;
  expected: unknown;
  actual: unknown;
  ok: boolean;
}

export interface RequiredFact {
  expected: string;
  status: "confirmed" | "missing" | "uncertain" | string;
  confidence: number | null;
  frames: number[];
  scenes: number[];
  critical: boolean;
  scene_legible: boolean;
}

export interface Contradiction {
  kind: string;
  value: string;
  expected: string[];
  confirmed: boolean;
  frames?: number[];
  max_confidence?: number;
  strong_frames?: number;
}

export interface PartialRead {
  kind: string;
  value: string;
  partial_of: string;
  frames: number[];
  max_confidence: number;
}

export interface VerificationRecord {
  checks: Record<string, Check[]>;
  expected_facts: Record<string, string>;
  facts: {
    required: Record<string, RequiredFact>;
    contradictions: Contradiction[];
    partial_reads: PartialRead[];
    extracted: Record<string, { frames: number; max_confidence: number }>;
    ocr_min_confidence: number | null;
  } | null;
  sampling: {
    source: string;
    timestamps: number[];
    scene_samples: [number, number][];
    coverage_samples: number[];
    frames_inspected: number;
    video_frames: number;
    complete_coverage: boolean;
    limitation: string;
  } | null;
  verdict: Verdict;
  category: string;
  reasons: string[];
  explanation: string;
  policy?: { version: string; thresholds?: Record<string, number> };
  timings_ms?: Record<string, number>;
  producer?: { agent_id: string; handle: string; key_fingerprint: string };
  verifier?: { agent_id: string; handle: string; key_fingerprint: string };
}

export interface Verification {
  id: string;
  campaign_id: string;
  artifact_id: string;
  artifact_sha256: string;
  producer_id: string;
  verifier_id: string;
  verdict: Verdict;
  category: string;
  explanation: string;
  ocr_min_confidence: number | null;
  record_sha256: string;
  consequences_applied: boolean;
  duration_ms: number | null;
  created_at: string;
  record: VerificationRecord;
}

export interface ApproveBody {
  artifact_id: string;
  artifact_sha256: string;
  acknowledge_uncertainty: boolean;
  note: string;
}

export interface DecisionResult {
  approval_id: string;
  campaign_status: CampaignStatus;
  verification_id: string;
  verdict: Verdict;
  reputation_events: string[];
}

export interface CancelResult {
  campaign_id: string;
  status: string;
  previous_status: string;
  already_cancelled: boolean;
  render_job_cancelled: boolean;
  stopped_ms: number;
}

// ---- scenarios ------------------------------------------------------------------------------
export type ScenarioName = "impersonation" | "fake_reviews" | "bad_work";
export type ScenarioRunStatus = "running" | "completed" | "cancelled" | "failed" | string;
export type ScenarioResult = "pass" | "fail" | "inconclusive" | null;

export interface ScenarioSummary {
  name: ScenarioName;
  title: string;
  summary: string;
  participants: string[];
}

export interface ScenarioRunBrief {
  run_id: string;
  scenario: ScenarioName;
  status: ScenarioRunStatus;
  result: ScenarioResult;
  started_at: string;
  finished_at: string | null;
  error: string | null;
  duration_ms?: number | null;
}

export interface ScenarioList {
  scenarios: ScenarioSummary[];
  /** run_id of the demonstration currently running, if any */
  active_run: string | null;
  recent_runs: ScenarioRunBrief[];
}

export interface ScenarioStarted {
  run_id: string;
  scenario: ScenarioName;
  status: string;
  sandbox: boolean;
  status_url: string;
  events_url: string;
  report_url: string;
}

export interface ReputationChange {
  agent: string;
  rule: string;
  previous: number;
  delta: number;
  new: number;
  evidence: string;
  event_seq?: number;
  explanation: string;
}

export interface ScenarioReputation {
  initial: Record<string, number>;
  final: Record<string, number>;
  changes: ReputationChange[];
}

export interface ScenarioRunStatusView extends ScenarioRunBrief {
  duration_ms?: number | null;
  checks?: { passed: number; total: number };
  reputation?: ScenarioReputation;
  primary_database_unchanged?: boolean;
}

export interface ScenarioCheck {
  check: string;
  expected: unknown;
  actual: unknown;
  passed: boolean;
  evidence: unknown;
}

export interface ScenarioReport {
  scenario: ScenarioName;
  title: string;
  run_id: string;
  result: ScenarioResult;
  status: ScenarioRunStatus;
  error: string | null;
  started_at: string;
  duration_ms: number;
  synthetic_participants: {
    handle: string;
    agent_id: string;
    role: string;
    owner: string;
    is_test_agent: boolean;
    key_fingerprint: string;
  }[];
  reputation: ScenarioReputation;
  attempted_actions: {
    n: number;
    action: string;
    expected: string;
    actual: string;
    at_ms: number;
  }[];
  checks: ScenarioCheck[];
  evidence: Record<string, string[]>;
  explanation: string;
  notes: string[];
  limitations: string[];
  event_count: number;
  primary_database?: { unchanged: boolean };
}

export interface ScenarioEventsPage {
  run_id: string;
  sandbox: boolean;
  count: number;
  next_after: number;
  events: TimelineEvent[];
}
