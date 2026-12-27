import { Background, Handle, MarkerType, Position, ReactFlow, type Edge, type Node, type NodeProps } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { useMemo } from "react";
import type { Agent, CampaignStatusSnapshot, TimelineEvent } from "../api/types";
import { agentActivity, discoveryRuns, type Activity, type NodeState } from "../lib/events";
import { cx } from "./ui";

type AgentNodeData = {
  title: string;
  role: string;
  reputation: number | null;
  state: NodeState;
  activity: string | null;
  capability: string | null;
  badge: string | null;
  muted: boolean;
};
type AgentNode = Node<AgentNodeData, "agent">;

const STATE_STYLE: Record<NodeState, { ring: string; label: string; dot: string }> = {
  idle: { ring: "border-line-strong", label: "Idle", dot: "bg-stone-300" },
  waiting: { ring: "border-indigo-300", label: "Waiting", dot: "bg-indigo-400" },
  active: { ring: "border-sky-400 shadow-[0_0_0_3px_rgba(56,189,248,0.15)]", label: "Working", dot: "bg-sky-500 animate-pulse" },
  done: { ring: "border-emerald-400", label: "Done", dot: "bg-emerald-500" },
  failed: { ring: "border-red-400", label: "Failed", dot: "bg-red-500" },
  cancelled: { ring: "border-stone-400", label: "Cancelled", dot: "bg-stone-500" },
};

function AgentCard({ data }: NodeProps<AgentNode>) {
  const s = STATE_STYLE[data.state];
  return (
    <div className={cx("w-[210px] rounded-lg border-2 bg-white px-3 py-2 text-left", s.ring, data.muted && "opacity-60")}>
      <Handle type="target" position={Position.Left} className="!size-1.5 !border-0 !bg-stone-300" />
      <div className="flex items-center justify-between gap-2">
        <span className="text-sm font-semibold text-text">{data.title}</span>
        <span className="flex items-center gap-1 text-[10px] text-muted">
          <span className={cx("size-1.5 rounded-full", s.dot)} aria-hidden />
          {s.label}
        </span>
      </div>
      <p className="text-[11px] text-muted">
        {data.role}
        {data.reputation !== null && <> · rep {data.reputation.toFixed(0)}</>}
      </p>
      {data.capability && <p className="mt-0.5 truncate font-mono text-[10px] text-faint">{data.capability}</p>}
      {data.badge && <p className="mt-1 inline-block rounded bg-stone-100 px-1 text-[10px] font-medium text-stone-700">{data.badge}</p>}
      {data.activity && <p className="mt-1 line-clamp-2 text-[11px] leading-snug text-text">{data.activity}</p>}
      <Handle type="source" position={Position.Right} className="!size-1.5 !border-0 !bg-stone-300" />
    </div>
  );
}

const nodeTypes = { agent: AgentCard };

function capabilityFor(agent: Agent | undefined, role: "planner" | "producer" | "verifier"): string | null {
  if (!agent) return null;
  const caps = agent.capabilities;
  const pick =
    role === "producer"
      ? caps.find((c) => c.startsWith("specialty.")) ?? caps.find((c) => c.startsWith("video."))
      : role === "verifier"
        ? caps.find((c) => c.includes("verif")) ?? caps[0]
        : caps.find((c) => c.includes("plan") || c.includes("strategy")) ?? caps[0];
  return pick ?? null;
}

function humanState(status: string): NodeState {
  if (status === "verified" || status === "needs_review" || status === "needs_human") return "waiting";
  if (status === "approved" || status === "released") return "done";
  if (status === "human_rejected") return "failed";
  if (status === "cancelled") return "cancelled";
  return "idle";
}

export function AgentNetwork({ events, agents, status }: { events: TimelineEvent[]; agents: Agent[]; status: CampaignStatusSnapshot | null }) {
  const { nodes, edges } = useMemo(() => {
    const byHandle = new Map(agents.map((a) => [a.handle, a]));
    const activity = agentActivity(events);
    const act = (h: string): Activity => activity[h] ?? { state: "idle", text: null, eventId: null };
    const runs = discoveryRuns(events, agents);
    const producerRuns = runs.filter((r) => r.role === "producer");
    const verifierRun = runs.filter((r) => r.role === "verifier").pop();
    const selectedProducers = producerRuns.map((r) => r.selected).filter((h): h is string => Boolean(h));
    const current = status?.partners?.producer?.handle ?? selectedProducers[selectedProducers.length - 1] ?? null;
    const verifier = status?.partners?.verifier?.handle ?? verifierRun?.selected ?? "SENTINEL";

    // Every eligible producer that any discovery run ranked, latest run first.
    const shown: string[] = [];
    for (const run of [...producerRuns].reverse()) for (const c of run.candidates) if (c.eligible && !shown.includes(c.handle)) shown.push(c.handle);
    for (const h of selectedProducers) if (!shown.includes(h)) shown.push(h);

    const nodes: AgentNode[] = [];
    const edges: Edge[] = [];
    const rowH = 132;
    const height = Math.max(1, shown.length) * rowH;
    const mid = height / 2 - 60;
    const atlas = byHandle.get("ATLAS");
    nodes.push({
      id: "ATLAS",
      type: "agent",
      position: { x: 0, y: mid },
      data: { title: "ATLAS", role: "Strategist", reputation: atlas?.reputation ?? null, state: act("ATLAS").state, activity: act("ATLAS").text, capability: capabilityFor(atlas, "planner"), badge: null, muted: false },
    });
    if (!shown.length) {
      nodes.push({
        id: "pending",
        type: "agent",
        position: { x: 300, y: mid },
        data: { title: "Producer", role: "Not yet discovered", reputation: null, state: "idle", activity: "ATLAS ranks producers by capability, reputation, verified success and workload.", capability: null, badge: null, muted: true },
      });
      edges.push({ id: "a-p", source: "ATLAS", target: "pending", style: { strokeDasharray: "4 4", stroke: "#c9c2b4" } });
    }
    shown.forEach((h, i) => {
      const a = byHandle.get(h);
      const wasSelected = selectedProducers.includes(h);
      const isCurrent = h === current;
      const activityNow = act(h);
      const rank = producerRuns[producerRuns.length - 1]?.candidates.find((c) => c.handle === h)?.rank ?? null;
      const badge = isCurrent ? "Selected producer" : wasSelected ? "Replaced after failed verification" : rank !== null ? `Eligible · rank ${rank}` : "Eligible";
      nodes.push({
        id: h,
        type: "agent",
        position: { x: 300, y: i * rowH },
        data: { title: h, role: a?.role?.replace(/_/g, " ") ?? "Producer", reputation: a?.reputation ?? null, state: wasSelected ? activityNow.state : "idle", activity: wasSelected ? activityNow.text : null, capability: capabilityFor(a, "producer"), badge, muted: !wasSelected },
      });
      const failed = wasSelected && activityNow.state === "failed";
      edges.push({
        id: `a-${h}`,
        source: "ATLAS",
        target: h,
        animated: wasSelected && activityNow.state === "active",
        style: wasSelected ? { stroke: failed ? "#dc2626" : "#047857", strokeWidth: 2 } : { stroke: "#c9c2b4", strokeDasharray: "4 4" },
        markerEnd: wasSelected ? { type: MarkerType.ArrowClosed, color: failed ? "#dc2626" : "#047857" } : undefined,
        label: wasSelected ? (failed ? "failed verification" : "task.offer") : undefined,
        labelStyle: { fontSize: 10, fill: "#6a655c" },
      });
      if (wasSelected) {
        edges.push({
          id: `${h}-v`,
          source: h,
          target: verifier,
          style: { stroke: failed ? "#dc2626" : "#047857", strokeWidth: 1.5 },
          markerEnd: { type: MarkerType.ArrowClosed, color: failed ? "#dc2626" : "#047857" },
          label: "artifact.submit",
          labelStyle: { fontSize: 10, fill: "#6a655c" },
        });
      }
    });
    const sentinel = byHandle.get(verifier);
    nodes.push({
      id: verifier,
      type: "agent",
      position: { x: 600, y: mid },
      data: { title: verifier, role: "Independent QA", reputation: sentinel?.reputation ?? null, state: act(verifier).state, activity: act(verifier).text, capability: capabilityFor(sentinel, "verifier"), badge: verifierRun?.selected ? "Selected verifier" : null, muted: false },
    });
    const hs = humanState(status?.status ?? "");
    nodes.push({
      id: "HUMAN",
      type: "agent",
      position: { x: 900, y: mid },
      data: {
        title: "Human approval",
        role: "Final decision",
        reputation: null,
        state: hs,
        activity: hs === "waiting" ? "Waiting for your decision. Nothing is released automatically." : hs === "done" ? `Decision: ${status?.status}` : hs === "failed" ? "Rejected with a recorded reason" : null,
        capability: null,
        badge: null,
        muted: hs === "idle",
      },
    });
    edges.push({
      id: "v-h",
      source: verifier,
      target: "HUMAN",
      style: hs === "idle" ? { stroke: "#c9c2b4", strokeDasharray: "4 4" } : { stroke: "#047857", strokeWidth: 1.5 },
      markerEnd: hs === "idle" ? undefined : { type: MarkerType.ArrowClosed, color: "#047857" },
      label: hs === "idle" ? undefined : "verdict",
      labelStyle: { fontSize: 10, fill: "#6a655c" },
    });
    return { nodes, edges };
  }, [events, agents, status]);

  return (
    <div className="h-[420px] rounded-md border border-line bg-[#fbfaf7]" role="img" aria-label="Agent collaboration network for this campaign">
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        fitView
        fitViewOptions={{ padding: 0.15 }}
        nodesDraggable={false}
        nodesConnectable={false}
        elementsSelectable={false}
        zoomOnScroll={false}
        panOnScroll={false}
        proOptions={{ hideAttribution: true }}
        minZoom={0.4}
      >
        <Background gap={20} color="#e6e1d6" />
      </ReactFlow>
    </div>
  );
}
