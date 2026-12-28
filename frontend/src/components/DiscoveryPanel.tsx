import { useMemo, useState } from "react";
import type { Agent, TimelineEvent } from "../api/types";
import { discoveryRuns } from "../lib/events";
import { humanize } from "../lib/format";
import { Badge, cx, Empty, Table } from "./ui";

const FACTORS: [string, string][] = [
  ["fit", "Capability fit"],
  ["reputation", "Reputation"],
  ["success", "Verified success"],
  ["workload", "Workload"],
];

export function DiscoveryPanel({ events, agents }: { events: TimelineEvent[]; agents: Agent[] }) {
  const runs = useMemo(() => discoveryRuns(events, agents), [events, agents]);
  const [selected, setSelected] = useState<string | null>(null);
  if (!runs.length) return <Empty title="Discovery has not run yet">ATLAS ranks candidates after it writes the strategy.</Empty>;

  const labels = new Map<string, string>();
  let producerCount = 0;
  for (const r of runs) {
    if (r.role === "producer") producerCount += 1;
    labels.set(r.runId, r.role === "producer" ? (producerCount === 1 ? "Producer" : `Producer · reassignment ${producerCount - 1}`) : humanize(r.role));
  }
  const run = runs.find((r) => r.runId === selected) ?? runs.find((r) => r.role === "producer") ?? runs[0]!;

  const excluded = run.candidates.filter((c) => !c.eligible);
  return (
    <div>
      <div className="mb-4 flex flex-wrap gap-2" role="tablist" aria-label="Discovery runs">
        {runs.map((r) => (
          <button
            key={r.runId}
            role="tab"
            aria-selected={r.runId === run.runId}
            onClick={() => setSelected(r.runId)}
            className={cx("min-h-11 rounded-lg px-4 text-body font-medium", r.runId === run.runId ? "bg-ink text-white" : "bg-stone-100 text-muted hover:text-text")}
          >
            {labels.get(r.runId)}
          </button>
        ))}
      </div>
      <p className="mb-2 text-lead">
        Selected: <span className="font-semibold">{run.selected ?? "none"}</span>
        {run.eligibleCount !== null && (
          <span className="text-muted">
            {" "}
            · {run.eligibleCount} eligible of {run.candidates.length} evaluated
          </span>
        )}
      </p>
      {run.selectionExplanation && (
        <details className="mb-4">
          <summary className="flex min-h-11 cursor-pointer items-center text-body font-medium text-text">Recorded selection explanation</summary>
          <p className="mt-1 text-meta text-muted [overflow-wrap:anywhere]">{run.selectionExplanation}</p>
        </details>
      )}
      {run.ties.length > 0 && (
        <p className="mb-4 rounded-lg border border-line bg-stone-50 px-4 py-3 text-body text-muted">
          Tie on score: {run.ties.map((t) => t.join(" = ")).join("; ")}. The backend breaks ties by verified task count, then by
          handle (A–Z), so the order is deterministic.
        </p>
      )}
      <Table caption={`Discovery ranking for ${labels.get(run.runId)}`}>
        <thead>
          <tr>
            <th>Rank</th>
            <th>Agent</th>
            <th>Score</th>
            {FACTORS.map(([k, label]) => (
              <th key={k} className="whitespace-nowrap">
                {label}
              </th>
            ))}
            <th>Status</th>
          </tr>
        </thead>
        <tbody>
          {run.candidates.filter((c) => c.eligible).map((c) => (
            <tr key={`${c.handle}-${c.agentId}`} className={cx(c.handle === run.selected && "bg-brand-soft", !c.eligible && "text-muted")}>
              <td className="font-mono text-meta">{c.eligible && c.rank !== null ? c.rank : "—"}</td>
              <td className="whitespace-nowrap">
                <span className="font-medium">{c.handle}</span>
                {c.isTestAgent && <span className="ml-1 text-meta text-amber-800">test</span>}
              </td>
              <td className="font-mono text-meta">{c.score !== null ? c.score.toFixed(3) : "—"}</td>
              {FACTORS.map(([k]) => (
                <td key={k} className="font-mono text-meta">
                  {typeof c.factors[k] === "number" ? c.factors[k]!.toFixed(2) : "—"}
                </td>
              ))}
              <td>
                {c.handle === run.selected ? (
                  <Badge tone="success">selected</Badge>
                ) : c.eligible ? (
                  <Badge tone="neutral">eligible</Badge>
                ) : (
                  <span className="text-meta">{c.rejectionReasons.map((r) => r.replace(/_/g, " ")).join("; ")}</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </Table>
      <p className="mt-3 text-meta text-muted">Factors are normalised 0–1 at ranking time, as recorded in the discovery events.</p>
      {excluded.length > 0 && (
        <details className="mt-4">
          <summary className="flex min-h-11 cursor-pointer items-center text-body font-medium text-text">
            {excluded.length} agents not eligible for this role
          </summary>
          <ul className="mt-2 space-y-2">
            {excluded.map((c) => (
              <li key={`${c.handle}-${c.agentId}`} className="text-body">
                <span className="font-medium">{c.handle}</span>
                {c.isTestAgent && <span className="ml-2 text-meta text-amber-800">test agent</span>}
                <span className="block text-meta text-muted [overflow-wrap:anywhere]">{c.rejectionReasons.map((r) => r.replace(/_/g, " ")).join("; ")}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
