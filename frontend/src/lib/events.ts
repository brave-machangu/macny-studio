import type { Agent, TimelineEvent } from "../api/types";

/** Merge event batches: dedupe by ledger sequence id, keep ascending order. */
export function mergeEvents(existing: TimelineEvent[], incoming: TimelineEvent[]): TimelineEvent[] {
  if (!incoming.length) return existing;
  const byId = new Map<number, TimelineEvent>();
  for (const e of existing) byId.set(e.id, e);
  let changed = false;
  for (const e of incoming) {
    if (!byId.has(e.id)) {
      byId.set(e.id, e);
      changed = true;
    }
  }
  if (!changed) return existing;
  return [...byId.values()].sort((a, b) => a.id - b.id);
}

export const lastId = (events: TimelineEvent[]) => (events.length ? events[events.length - 1]!.id : 0);

export function refOf(event: TimelineEvent, kind: string): string | null {
  const ref = event.evidence_refs?.find((r) => r.startsWith(`${kind}:`));
  return ref ? ref.slice(kind.length + 1) : null;
}

// ---- workflow stages ------------------------------------------------------------------------
export interface StageStep {
  key: string;
  label: string;
}

/** The happy path, in order. Branch stages (reassigning, needs_review, failed, …) are shown
 * as a status, not as extra steps. Keys are the backend's `stage` values. */
export const STAGE_STEPS: StageStep[] = [
  { key: "created", label: "Brief locked" },
  { key: "planning", label: "Planning" },
  { key: "discovering", label: "Discovery" },
  { key: "rendering", label: "Rendering" },
  { key: "verifying", label: "Verification" },
  { key: "awaiting_human_approval", label: "Human approval" },
  { key: "approved", label: "Approved" },
  { key: "released", label: "Released" },
];

const STAGE_POSITION: Record<string, number> = {
  created: 0,
  planning: 1,
  discovering: 2,
  planned: 2,
  rendering: 3,
  awaiting_verification: 4,
  verifying: 4,
  reassigning: 3,
  needs_review: 5,
  awaiting_human_approval: 5,
  approved: 6,
  released: 7,
};

export function stagePosition(stage: string): number {
  return STAGE_POSITION[stage] ?? -1;
}

export type Tone = "neutral" | "active" | "success" | "warning" | "danger" | "info";

export function stageSummary(status: string): { label: string; tone: Tone; detail: string } {
  switch (status) {
    case "submitted":
      return { label: "Ready", tone: "neutral", detail: "Facts are locked. Start execution when ready." };
    case "planning":
      return { label: "Planning", tone: "active", detail: "ATLAS is writing the creative strategy with the local LLM." };
    case "discovering":
      return { label: "Discovering partners", tone: "active", detail: "ATLAS is ranking producers and verifiers by capability and evidence." };
    case "planned":
      return { label: "Planned", tone: "active", detail: "Plan stored; the render is being queued." };
    case "rendering":
      return { label: "Rendering", tone: "active", detail: "The selected producer is rendering the MP4 with FFmpeg." };
    case "awaiting_verification":
    case "verifying":
      return { label: "Verifying", tone: "active", detail: "SENTINEL is independently inspecting the actual video file." };
    case "verification_failed":
    case "reassigning":
      return { label: "Recovering", tone: "warning", detail: "Verification failed; ATLAS is reassigning the work to another producer." };
    case "needs_review":
      return { label: "Needs human review", tone: "warning", detail: "Verification was inconclusive. A human must decide, acknowledging the uncertainty." };
    case "verified":
      return { label: "Awaiting approval", tone: "info", detail: "SENTINEL passed the video. Nothing is released without an explicit human approval." };
    case "approved":
      return { label: "Approved", tone: "success", detail: "A human approved these exact verified bytes." };
    case "released":
      return { label: "Released", tone: "success", detail: "The approved file is available for download." };
    case "cancelled":
      return { label: "Cancelled", tone: "neutral", detail: "Stopped by an operator. Completed evidence is preserved." };
    case "human_rejected":
      return { label: "Rejected", tone: "danger", detail: "A human rejected the video with a recorded reason." };
    case "planning_failed":
      return { label: "Planning failed", tone: "danger", detail: "No valid plan could be produced." };
    case "render_failed":
      return { label: "Render failed", tone: "danger", detail: "The render did not complete." };
    case "needs_human":
      return { label: "Needs a human", tone: "danger", detail: "Automatic recovery was exhausted; a human must decide what happens next." };
    default:
      return { label: status, tone: "neutral", detail: "" };
  }
}

// ---- discovery ------------------------------------------------------------------------------
export interface CandidateRow {
  agentId: string | null;
  handle: string;
  rank: number | null;
  score: number | null;
  eligible: boolean;
  factors: Record<string, number>;
  rejectionReasons: string[];
  isTestAgent: boolean;
  reputation: number | null;
}

export interface DiscoveryRun {
  runId: string;
  role: string;
  firstEventId: number;
  candidates: CandidateRow[];
  selected: string | null;
  selectionExplanation: string | null;
  eligibleCount: number | null;
  ties: string[][];
}

function handleFromExplanation(text: string): string {
  const m = /^(\S+) for /.exec(text);
  return m?.[1] ?? "?";
}

/** Group `discovery.candidate_evaluated` / `discovery.partner_selected` events by discovery
 * run. Agent handles come from the registry (agent:<id> evidence ref), not from guessing. */
export function discoveryRuns(events: TimelineEvent[], agents: Agent[]): DiscoveryRun[] {
  const byId = new Map(agents.map((a) => [a.id, a]));
  const runs = new Map<string, DiscoveryRun>();
  for (const e of events) {
    if (e.type !== "discovery.candidate_evaluated" && e.type !== "discovery.partner_selected") continue;
    const runId = refOf(e, "discovery");
    if (!runId) continue;
    const data = (e.data ?? {}) as Record<string, unknown>;
    let run = runs.get(runId);
    if (!run) {
      run = {
        runId,
        role: String(data.role ?? "producer"),
        firstEventId: e.id,
        candidates: [],
        selected: null,
        selectionExplanation: null,
        eligibleCount: null,
        ties: [],
      };
      runs.set(runId, run);
    }
    if (e.type === "discovery.candidate_evaluated") {
      const agentId = refOf(e, "agent");
      const agent = agentId ? byId.get(agentId) : undefined;
      const reasons = Array.isArray(data.rejection_reasons) ? (data.rejection_reasons as string[]) : [];
      run.candidates.push({
        agentId,
        handle: agent?.handle ?? handleFromExplanation(e.explanation),
        rank: typeof data.rank === "number" ? data.rank : null,
        score: typeof data.score === "number" ? data.score : null,
        eligible: reasons.length === 0,
        factors: (data.factors as Record<string, number> | undefined) ?? {},
        rejectionReasons: reasons,
        isTestAgent: agent?.is_test_agent ?? false,
        reputation: agent?.reputation ?? null,
      });
    } else {
      run.selected = typeof data.selected === "string" ? data.selected : null;
      run.selectionExplanation = e.explanation;
      run.eligibleCount = typeof data.eligible === "number" ? data.eligible : null;
    }
  }
  for (const run of runs.values()) {
    run.candidates.sort((a, b) => {
      if (a.eligible !== b.eligible) return a.eligible ? -1 : 1;
      return (a.rank ?? 999) - (b.rank ?? 999) || a.handle.localeCompare(b.handle);
    });
    const byScore = new Map<string, string[]>();
    for (const c of run.candidates.filter((c) => c.eligible && c.score !== null)) {
      const key = c.score!.toFixed(4);
      byScore.set(key, [...(byScore.get(key) ?? []), c.handle]);
    }
    run.ties = [...byScore.values()].filter((h) => h.length > 1);
  }
  return [...runs.values()].sort((a, b) => a.firstEventId - b.firstEventId);
}

// ---- per-agent activity ---------------------------------------------------------------------
export type NodeState = "idle" | "active" | "done" | "failed" | "waiting" | "cancelled" | "rejected";

export interface Activity {
  state: NodeState;
  text: string | null;
  eventId: number | null;
}

const ACTIVATES: Record<string, NodeState> = {
  "atlas.planning_started": "active",
  "discovery.started": "active",
  "atlas.strategy_created": "done",
  "campaign.reassigning": "active",
  "campaign.reassigned": "done",
  "render.queued": "waiting",
  "render.started": "active",
  "producer.task_accepted": "active",
  "producer.decisions": "active",
  "render.completed": "done",
  "artifact.submitted": "done",
  "render.failed": "failed",
  "render.declined": "failed",
  "render.cancelled": "cancelled",
  "render.interrupted": "failed",
  "verification.started": "active",
  "verification.fact_checked": "active",
  "verification.verdict_signed": "active",
  "verification.error": "failed",
  "verification.cancelled": "cancelled",
  "verification.interrupted": "failed",
};

/** What each agent is doing, derived only from events the backend actually emitted. */
export function agentActivity(events: TimelineEvent[]): Record<string, Activity> {
  const out: Record<string, Activity> = {};
  const set = (handle: string, state: NodeState, e: TimelineEvent) => {
    out[handle] = { state, text: e.explanation, eventId: e.id };
  };
  let producerOfLastSubmission: string | null = null;
  for (const e of events) {
    const handle = e.agent?.kind === "agent" ? e.agent.handle : null;
    if (e.type === "artifact.submitted" && handle) producerOfLastSubmission = handle;
    if (e.type === "verification.completed" && handle) {
      set(handle, "done", e);
      const verdict = (e.data ?? {})["verdict"];
      if (producerOfLastSubmission && verdict === "fail") set(producerOfLastSubmission, "failed", e);
      continue;
    }
    if (!handle) continue;
    const next = ACTIVATES[e.type];
    if (next) set(handle, next, e);
    else if (out[handle]) out[handle] = { ...out[handle]!, text: e.explanation, eventId: e.id };
    else out[handle] = { state: "idle", text: e.explanation, eventId: e.id };
  }
  return out;
}

/** Handles that actually submitted an artifact, and whether any verdict was issued. Edges in
 * the network are drawn only once these events exist. */
export function flowFacts(events: TimelineEvent[]): { submitted: Set<string>; verdictIssued: boolean } {
  const submitted = new Set<string>();
  let verdictIssued = false;
  for (const e of events) {
    if (e.type === "artifact.submitted" && e.agent?.handle) submitted.add(e.agent.handle);
    if (e.type === "verification.completed") verdictIssued = true;
  }
  return { submitted, verdictIssued };
}

const TERMINAL = new Set(["cancelled", "approved", "released", "human_rejected", "planning_failed", "render_failed", "needs_human"]);

/** Once a campaign has ended, nothing is still "working": settle live states so the picture
 * never shows activity the backend has stopped. */
export function settleState(state: NodeState, campaignStatus: string | undefined): NodeState {
  if (!campaignStatus || !TERMINAL.has(campaignStatus)) return state;
  if (state !== "active" && state !== "waiting") return state;
  return campaignStatus === "cancelled" ? "cancelled" : "done";
}

/** Furthest happy-path step the events show was reached (used when the campaign left the path). */
export function reachedPosition(events: TimelineEvent[]): number {
  let pos = 0;
  for (const e of events) {
    const t = e.type;
    const p = t === "approval.requested" ? 5
      : t.startsWith("verification.") || t === "artifact.submitted" ? 4
      : t.startsWith("render.") || t.startsWith("producer.") ? 3
      : t.startsWith("discovery.") ? 2
      : t.startsWith("atlas.") || t === "llm.call" ? 1
      : 0;
    if (p > pos) pos = p;
  }
  return pos;
}

/** The most recent measurable progress reported by the backend, if any. */
export function latestProgress(events: TimelineEvent[]) {
  for (let i = events.length - 1; i >= 0; i--) {
    const e = events[i]!;
    if (e.progress) return { ...e.progress, eventId: e.id };
    if (e.type === "verification.completed" || e.type === "verification.started") return null;
  }
  return null;
}

// ---- replay ---------------------------------------------------------------------------------
const SIGNIFICANT = new Set([
  "atlas.strategy_created",
  "discovery.partner_selected",
  "render.completed",
  "render.failed",
  "verification.completed",
  "reputation.updated",
  "reputation.changed",
  "campaign.reassigned",
  "approval.requested",
  "campaign.approved",
  "campaign.rejected",
  "campaign.released",
  "campaign.cancelled",
  "campaign.needs_human",
  "security.incident",
  "review.accepted",
  "review.rejected",
  "security.message_rejected",
  "agent.registration_refused",
  "scenario.fixture_step",
]);

/** Decisions worth jumping to in a replay (types taken from real campaign and scenario logs). */
export function isSignificant(e: TimelineEvent): boolean {
  return SIGNIFICANT.has(e.type) || Boolean(e.reputation && e.reputation.delta !== null);
}

export interface ReputationChangeView {
  agent: string | null;
  before: number | null;
  after: number | null;
  delta: number | null;
  rule: string | null;
}

/** Reputation before/after recorded on the event itself; null when the event has none. */
export function reputationOf(e: TimelineEvent): ReputationChangeView | null {
  if (e.reputation && (e.reputation.before !== null || e.reputation.after !== null)) {
    const d = e.data ?? {};
    return {
      agent: typeof d["agent"] === "string" ? (d["agent"] as string) : null,
      before: e.reputation.before,
      after: e.reputation.after,
      delta: e.reputation.delta,
      rule: e.reputation.rule,
    };
  }
  const d = e.data;
  if (d && typeof d["previous_score"] === "number" && typeof d["new_score"] === "number") {
    return {
      agent: typeof d["agent"] === "string" ? (d["agent"] as string) : null,
      before: d["previous_score"] as number,
      after: d["new_score"] as number,
      delta: typeof d["delta"] === "number" ? (d["delta"] as number) : null,
      rule: typeof d["rule_id"] === "string" ? (d["rule_id"] as string) : null,
    };
  }
  return null;
}
