import type { LedgerEntry } from "../api/types";

/** Step chart of an agent's score from real ledger rows. Each step is one recorded change;
 * the table below the chart carries the same data for screen readers. */
export function ReputationChart({ start, ledger }: { start: number; ledger: LedgerEntry[] }) {
  const points = [start, ...ledger.map((l) => l.new_score)];
  const W = 560;
  const H = 160;
  const pad = { l: 40, r: 12, t: 12, b: 26 };
  const lo = Math.max(0, Math.min(...points, 40) - 5);
  const hi = Math.min(100, Math.max(...points, 60) + 5);
  const x = (i: number) => pad.l + (i * (W - pad.l - pad.r)) / Math.max(1, points.length - 1);
  const y = (v: number) => pad.t + ((hi - v) * (H - pad.t - pad.b)) / (hi - lo || 1);
  let d = `M ${x(0)} ${y(points[0]!)}`;
  points.slice(1).forEach((v, i) => {
    d += ` H ${x(i + 1)} V ${y(v)}`;
  });
  const ticks = [lo, (lo + hi) / 2, hi].map((t) => Math.round(t));
  const summary = ledger.length
    ? `Score from ${start} to ${points[points.length - 1]} over ${ledger.length} recorded change${ledger.length === 1 ? "" : "s"}.`
    : `No recorded changes; score is the neutral start of ${start}.`;
  return (
    <figure>
      <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="img" aria-label={summary}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={pad.l} x2={W - pad.r} y1={y(t)} y2={y(t)} stroke="#ece7dd" />
            <text x={pad.l - 6} y={y(t) + 3} textAnchor="end" fontSize="14" fill="#736d64">
              {t}
            </text>
          </g>
        ))}
        <line x1={pad.l} x2={W - pad.r} y1={y(start)} y2={y(start)} stroke="#c9c2b4" strokeDasharray="3 3" />
        <path d={d} fill="none" stroke="#047857" strokeWidth="2" />
        {points.map((v, i) => (
          <circle key={i} cx={x(i)} cy={y(v)} r="3.5" fill={i === 0 ? "#9a948a" : ledger[i - 1]!.delta < 0 ? "#dc2626" : "#047857"}>
            <title>{i === 0 ? `Start ${v}` : `${ledger[i - 1]!.rule_id}: ${ledger[i - 1]!.previous_score} → ${v}`}</title>
          </circle>
        ))}
        <text x={pad.l} y={H - 6} fontSize="14" fill="#736d64">
          start
        </text>
        <text x={W - pad.r} y={H - 6} fontSize="14" fill="#736d64" textAnchor="end">
          latest
        </text>
      </svg>
      <figcaption className="mt-1 text-meta text-muted">{summary}</figcaption>
    </figure>
  );
}
