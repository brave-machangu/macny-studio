import { describe, expect, it } from "vitest";
import type { Agent, TimelineEvent } from "../api/types";
import { agentActivity, discoveryRuns, flowFacts, isSignificant, lastId, mergeEvents, reachedPosition, reputationOf, settleState, stagePosition } from "./events";

// Test fixtures shaped like events captured from the running backend (labelled test data).
function ev(id: number, type: string, over: Partial<TimelineEvent> = {}): TimelineEvent {
  return {
    id,
    event_id: `e${id}`,
    campaign_id: "c1",
    timestamp: `2026-12-27T21:15:${String(id).padStart(2, "0")}Z`,
    type,
    action: type,
    outcome: "success",
    agent: { handle: "ATLAS", agent_id: "a-atlas", kind: "agent", is_test_agent: false },
    state: "planning",
    stage: "planning",
    explanation: "",
    evidence_refs: [],
    duration_ms: null,
    progress: null,
    data: null,
    hash: `h${id}`,
    ...over,
  };
}
const agent = (id: string, handle: string, test = false): Agent =>
  ({ id, handle, is_test_agent: test, reputation: 50, capabilities: [], permissions: [] }) as unknown as Agent;

describe("mergeEvents", () => {
  it("dedupes by sequence id and keeps ascending order", () => {
    const a = [ev(1, "x"), ev(3, "x")];
    const merged = mergeEvents(a, [ev(3, "x"), ev(2, "x"), ev(4, "x")]);
    expect(merged.map((e) => e.id)).toEqual([1, 2, 3, 4]);
    expect(lastId(merged)).toBe(4);
  });
  it("returns the same array when nothing is new (no re-render)", () => {
    const a = [ev(1, "x")];
    expect(mergeEvents(a, [ev(1, "x")])).toBe(a);
  });
});

describe("discoveryRuns", () => {
  const agents = [agent("n", "NOVA"), agent("l", "LUMEN"), agent("q", "QUICKCUT", true)];
  const cand = (id: number, aid: string, rank: number, score: number, reasons: string[] = []) =>
    ev(id, "discovery.candidate_evaluated", {
      evidence_refs: ["discovery:run1", `agent:${aid}`],
      explanation: `X for producer: rank ${rank}`,
      data: { role: "producer", rank, score, factors: { fit: 1, reputation: 0.5, success: 0.5, workload: 1 }, rejection_reasons: reasons },
    });
  it("groups candidates by run, resolves handles from the registry and detects ties", () => {
    const runs = discoveryRuns(
      [
        cand(1, "l", 2, 0.725),
        cand(2, "n", 1, 0.725),
        cand(3, "q", 3, 0.2, ["synthetic_test_agent_excluded"]),
        ev(4, "discovery.partner_selected", { evidence_refs: ["discovery:run1"], data: { role: "producer", selected: "NOVA", eligible: 2, candidates: 3 }, explanation: "selected NOVA" }),
      ],
      agents,
    );
    expect(runs).toHaveLength(1);
    const run = runs[0]!;
    expect(run.selected).toBe("NOVA");
    expect(run.candidates.map((c) => c.handle)).toEqual(["NOVA", "LUMEN", "QUICKCUT"]);
    expect(run.candidates[2]!.eligible).toBe(false);
    expect(run.candidates[2]!.isTestAgent).toBe(true);
    expect(run.ties).toEqual([["NOVA", "LUMEN"]]);
  });
});

describe("agentActivity", () => {
  const nova = { handle: "NOVA", agent_id: "n", kind: "agent", is_test_agent: false };
  const sentinel = { handle: "SENTINEL", agent_id: "s", kind: "agent", is_test_agent: false };
  it("only marks an agent active after the backend reports it, and marks a failed producer", () => {
    expect(agentActivity([ev(1, "atlas.planning_started")]).NOVA).toBeUndefined();
    const act = agentActivity([
      ev(1, "render.started", { agent: nova }),
      ev(2, "render.completed", { agent: nova }),
      ev(3, "artifact.submitted", { agent: nova }),
      ev(4, "verification.started", { agent: sentinel }),
    ]);
    expect(act.NOVA!.state).toBe("done");
    expect(act.SENTINEL!.state).toBe("active");
    const failed = agentActivity([
      ev(3, "artifact.submitted", { agent: nova }),
      ev(5, "verification.completed", { agent: sentinel, data: { verdict: "fail" } }),
    ]);
    expect(failed.NOVA!.state).toBe("failed");
    expect(failed.SENTINEL!.state).toBe("done");
  });
});

describe("replay helpers", () => {
  it("reads reputation before/after only from recorded data", () => {
    const rep = ev(9, "reputation.updated", { data: { agent: "NOVA", rule_id: "QA_PASS", previous_score: 50, new_score: 55, delta: 5 } });
    expect(reputationOf(rep)).toEqual({ agent: "NOVA", before: 50, after: 55, delta: 5, rule: "QA_PASS" });
    expect(reputationOf(ev(10, "render.started"))).toBeNull();
    expect(isSignificant(rep)).toBe(true);
    expect(isSignificant(ev(11, "campaign.state_changed"))).toBe(false);
  });
  it("maps backend stages onto the happy-path stepper", () => {
    expect(stagePosition("created")).toBe(0);
    expect(stagePosition("awaiting_human_approval")).toBe(5);
    expect(stagePosition("released")).toBe(7);
    expect(stagePosition("unknown")).toBe(-1);
  });
});

describe("honest terminal states", () => {
  it("settles live states once the campaign has ended", () => {
    expect(settleState("active", "cancelled")).toBe("cancelled");
    expect(settleState("waiting", "released")).toBe("done");
    expect(settleState("failed", "cancelled")).toBe("failed");
    expect(settleState("active", "rendering")).toBe("active");
  });
  it("draws submit/verdict edges only after the events exist", () => {
    const nova = { handle: "NOVA", agent_id: "n", kind: "agent", is_test_agent: false };
    expect(flowFacts([ev(1, "render.started", { agent: nova })])).toEqual({ submitted: new Set(), verdictIssued: false });
    const f = flowFacts([ev(1, "artifact.submitted", { agent: nova }), ev(2, "verification.completed")]);
    expect([...f.submitted]).toEqual(["NOVA"]);
    expect(f.verdictIssued).toBe(true);
  });
  it("reports how far a cancelled or rejected campaign got", () => {
    expect(reachedPosition([ev(1, "campaign.created"), ev(2, "atlas.planning_started")])).toBe(1);
    expect(reachedPosition([ev(1, "render.started"), ev(2, "approval.requested")])).toBe(5);
  });
});
