import { Background, Handle, MarkerType, Position, ReactFlow, useNodesState, type Edge, type Node, type NodeProps } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { useEffect, useMemo } from "react";
import type { Agent, CampaignStatusSnapshot, TimelineEvent } from "../api/types";
import { agentActivity, discoveryRuns, flowFacts, settleState, type Activity, type NodeState } from "../lib/events";
import { cx } from "./ui";

type AgentNodeData = {
  title: string;
  role: string;
  reputation: number | null;
  state: NodeState;
  activity: string | null;
  badge: string | null;
  muted: boolean;
};
type AgentNode = Node<AgentNodeData, "agent">;

const STATE_STYLE: Record<NodeState, { ring: string; label: string; dot: string }> = {
  idle: { ring: "border-line-strong", label: "Idle", dot: "bg-stone-300" },
  waiting: { ring: "border-indigo-300", label: "Waiting", dot: "bg-indigo-400" },
  active: { ring: "border-sky-500 shadow-[0_0_0_3px_rgba(56,189,248,0.18)]", label: "Working", dot: "bg-sky-500 animate-pulse" },
  done: { ring: "border-emerald-500", label: "Done", dot: "bg-emerald-500" },
  failed: { ring: "border-red-500", label: "Failed", dot: "bg-red-500" },
  cancelled: { ring: "border-stone-400", label: "Cancelled", dot: "bg-stone-500" },
  rejected: { ring: "border-amber-500", label: "Rejected", dot: "bg-amber-500" },
};

function AgentCard({ data }: NodeProps<AgentNode>) {
  const s = STATE_STYLE[data.state];
  return (
    <div className={cx("w-[230px] rounded-lg border-2 bg-white px-3 py-2.5 text-left", s.ring, data.muted && "opacity-80")}>
      <Handle type="target" position={Position.Left} className="!size-2 !border-0 !bg-stone-300" />
      <div className="flex items-center justify-between gap-2">
        <span className="text-[15px] font-semibold text-text">{data.title}</span>
        <span className="flex items-center gap-1.5 text-xs font-medium text-muted">
          <span className={cx("size-2 rounded-full", s.dot)} aria-hidden />
          {s.label}
        </span>
      </div>
      <p className="text-xs text-muted">
        {data.role}
        {data.reputation !== null && <> · reputation {data.reputation.toFixed(0)}</>}
      </p>
      {data.badge && <p className="mt-1.5 inline-block rounded bg-stone-100 px-1.5 py-0.5 text-xs font-medium text-stone-700">{data.badge}</p>}
      {data.activity && <p className="mt-1.5 line-clamp-2 text-xs leading-snug text-text">{data.activity}</p>}
      <Handle type="source" position={Position.Right} className="!size-2 !border-0 !bg-stone-300" />
    </div>
  );
}

const nodeTypes = { agent: AgentCard };

function humanState(status: string): NodeState {
  if (status === "verified" || status === "needs_review" || status === "needs_human") return "waiting";
  if (status === "approved" || status === "released") return "done";
  if (status === "human_rejected") return "rejected";
  if (status === "cancelled") return "cancelled";
  return "idle";
}

const GREEN = "#047857";
const RED = "#dc2626";
const GREY = "#b9b1a2";
const solid = (color: string, label?: string, animated = false): Partial<Edge> => ({
  style: { stroke: color, strokeWidth: 2 },
  markerEnd: { type: MarkerType.ArrowClosed, color },
  label,
  animated,
  labelStyle: { fontSize: 12, fill: "#4a463f" },
  labelBgStyle: { fill: "#fbfaf7" },
});
const pending: Partial<Edge> = { style: { stroke: GREY, strokeDasharray: "5 5" } };

export function AgentNetwork({ events, agents, status }: { events: TimelineEvent[]; agents: Agent[]; status: CampaignStatusSnapshot | null }) {
  const { nodes, edges, height, summary } = useMemo(() => {
    const campaignStatus = status?.status;
    const byHandle = new Map(agents.map((a) => [a.handle, a]));
    const activity = agentActivity(events);
    const act = (h: string): Activity => {
      const a = activity[h] ?? { state: "idle" as NodeState, text: null, eventId: null };
      return { ...a, state: settleState(a.state, campaignStatus) };
    };
    const { submitted, verdictIssued } = flowFacts(events);
    const runs = discoveryRuns(events, agents);
    const producerRuns = runs.filter((r) => r.role === "producer");
    const verifierRun = runs.filter((r) => r.role === "verifier").pop();
    const selectedProducers = [...new Set(producerRuns.map((r) => r.selected).filter((h): h is string => Boolean(h)))];
    const current = status?.partners?.producer?.handle ?? selectedProducers[selectedProducers.length - 1] ?? null;
    const verifier = status?.partners?.verifier?.handle ?? verifierRun?.selected ?? "SENTINEL";
    const latestRun = producerRuns[producerRuns.length - 1];
    const alsoEligible = (latestRun?.candidates ?? []).filter((c) => c.eligible && !selectedProducers.includes(c.handle));

    const rows = Math.max(1, selectedProducers.length + (alsoEligible.length ? 1 : 0));
    const rowH = 128;
    const mid = ((rows - 1) * rowH) / 2;
    const X = [0, 330, 660, 990]; // gaps wide enough for edge labels
    const nodes: AgentNode[] = [];
    const edges: Edge[] = [];
    const summary: string[] = [];
    const add = (id: string, x: number, y: number, data: AgentNodeData) => {
      nodes.push({ id, type: "agent", position: { x, y }, data });
      summary.push(`${data.title}${data.badge ? ` (${data.badge})` : ""}: ${STATE_STYLE[data.state].label}${data.activity ? `. ${data.activity}` : ""}`);
    };

    const atlas = act("ATLAS");
    add("ATLAS", X[0]!, mid, { title: "ATLAS", role: "Strategist", reputation: byHandle.get("ATLAS")?.reputation ?? null, state: atlas.state, activity: decisionMade(campaignStatus) ? null : atlas.text, badge: null, muted: false });

    if (!selectedProducers.length) {
      add("pending", X[1]!, mid, { title: "Producer", role: "Not yet discovered", reputation: null, state: "idle", activity: "ATLAS ranks producers by capability, reputation, verified success and workload.", badge: null, muted: true });
      edges.push({ id: "a-p", source: "ATLAS", target: "pending", ...pending });
    }
    selectedProducers.forEach((h, i) => {
      const a = act(h);
      const isCurrent = h === current;
      const failed = a.state === "failed";
      const badge = isCurrent ? (selectedProducers.length > 1 ? "Replacement producer" : "Selected producer") : failed ? "Failed verification · replaced" : "Previously selected";
      add(h, X[1]!, i * rowH, { title: h, role: "Video producer", reputation: byHandle.get(h)?.reputation ?? null, state: a.state, activity: a.text, badge, muted: false });
      edges.push({ id: `a-${h}`, source: "ATLAS", target: h, ...solid(failed ? RED : GREEN, "task.offer", a.state === "active") });
      edges.push(submitted.has(h) ? { id: `${h}-v`, source: h, target: verifier, ...solid(failed ? RED : GREEN, failed ? "failed verification" : "artifact.submit") } : { id: `${h}-v`, source: h, target: verifier, ...pending });
    });
    if (alsoEligible.length) {
      const label = alsoEligible.map((c) => `${c.handle} (rank ${c.rank})`).join(", ");
      add("others", X[1]!, selectedProducers.length * rowH, { title: `${alsoEligible.length} more eligible`, role: "Ranked, not selected", reputation: null, state: "idle", activity: label, badge: null, muted: true });
      edges.push({ id: "a-others", source: "ATLAS", target: "others", ...pending });
    }

    const v = act(verifier);
    add(verifier, X[2]!, mid, { title: verifier, role: "Independent QA", reputation: byHandle.get(verifier)?.reputation ?? null, state: v.state, activity: v.text, badge: verifierRun?.selected ? "Selected verifier" : null, muted: false });
    const hs = humanState(campaignStatus ?? "");
    const humanText = hs === "waiting" ? "Waiting for your decision. Nothing is released automatically." : hs === "done" ? (campaignStatus === "released" ? "Approved and released" : "Approved") : hs === "rejected" ? "Rejected with a recorded reason" : hs === "cancelled" ? "Campaign stopped before a decision" : null;
    add("HUMAN", X[3]!, mid, { title: "Human approval", role: "Final decision", reputation: null, state: hs, activity: humanText, badge: null, muted: hs === "idle" || hs === "cancelled" });
    edges.push(verdictIssued && hs !== "idle" && hs !== "cancelled" ? { id: "v-h", source: verifier, target: "HUMAN", ...solid(GREEN, "verdict") } : { id: "v-h", source: verifier, target: "HUMAN", ...pending });
    return { nodes, edges, height: Math.max(280, rows * rowH + 90), summary };
  }, [events, agents, status]);

  // Controlled nodes: keep React Flow's measured sizes when the graph is rebuilt, otherwise a
  // rebuilt node stays hidden until it is measured again (and an unchanged size never is).
  const [rfNodes, setRfNodes, onNodesChange] = useNodesState<AgentNode>(nodes);
  useEffect(() => {
    setRfNodes((prev) => nodes.map((n) => ({ ...n, measured: prev.find((p) => p.id === n.id)?.measured })));
  }, [nodes, setRfNodes]);

  return (
    <div>
      <div className="overflow-hidden rounded-md border border-line bg-[#fbfaf7]" style={{ height }} aria-hidden>
        <ReactFlow
          nodes={rfNodes}
          onNodesChange={onNodesChange}
          edges={edges}
          nodeTypes={nodeTypes}
          fitView
          fitViewOptions={{ padding: 0.08, maxZoom: 1 }}
          nodesDraggable={false}
          nodesConnectable={false}
          nodesFocusable={false}
          edgesFocusable={false}
          elementsSelectable={false}
          zoomOnScroll={false}
          panOnScroll={false}
          preventScrolling={false}
          proOptions={{ hideAttribution: true }}
          minZoom={0.45}
          maxZoom={1.2}
        >
          <Background gap={20} color="#e6e1d6" />
        </ReactFlow>
      </div>
      <ul className="sr-only" aria-label="Agent network summary">
        {summary.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
      <p className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted">
        <span><span className="mr-1 inline-block h-0.5 w-5 align-middle bg-emerald-700" aria-hidden />message sent (signed; moving dashes = work in progress)</span>
        <span><span className="mr-1 inline-block w-5 border-t-2 border-dashed border-stone-400 align-middle" aria-hidden />not happened yet / not selected</span>
        <span><span className="mr-1 inline-block h-0.5 w-5 align-middle bg-red-600" aria-hidden />failed verification</span>
      </p>
    </div>
  );
}

function decisionMade(status: string | undefined): boolean {
  return status === "approved" || status === "released" || status === "human_rejected" || status === "cancelled";
}
