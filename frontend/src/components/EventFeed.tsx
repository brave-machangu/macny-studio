import { useMemo, useState } from "react";
import type { TimelineEvent } from "../api/types";
import { isSignificant } from "../lib/events";
import { formatMs, formatTime } from "../lib/format";
import { Badge, cx, Empty } from "./ui";

export function outcomeTone(outcome: string) {
  if (["success", "pass", "accepted", "selected", "confirmed", "eligible", "QA_PASS", "approved", "released"].includes(outcome)) return "success" as const;
  if (["running", "queued", "attempt", "waiting", "pending_verification"].includes(outcome)) return "active" as const;
  if (["rejected", "fail", "failed", "error", "impersonation", "unauthorized_action", "replay", "forged_unattributed"].includes(outcome)) return "danger" as const;
  if (outcome === outcome.toUpperCase() && outcome.length > 3) return "warning" as const; // reputation rule ids
  return "neutral" as const;
}

export function EventRow({ e, selected }: { e: TimelineEvent; selected?: boolean }) {
  return (
    <div className={cx("grid grid-cols-[5rem_1fr] gap-4 px-4 py-3 text-body max-sm:grid-cols-1 max-sm:gap-1", selected && "bg-brand-soft")}>
      <time className="pt-0.5 font-mono text-meta text-faint" dateTime={e.timestamp}>
        {formatTime(e.timestamp)}
      </time>
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span className={cx("text-body font-semibold", e.agent?.is_test_agent ? "text-amber-800" : "text-text")}>{e.agent?.handle ?? "SYSTEM"}</span>
          <span className="font-mono text-meta text-muted">{e.type}</span>
          <Badge tone={outcomeTone(e.outcome)}>{e.outcome}</Badge>
          {e.fixture && <Badge tone="warning">test fixture</Badge>}
          {e.duration_ms !== null && <span className="text-meta text-faint">{formatMs(e.duration_ms)}</span>}
          {e.progress && (
            <span className="text-meta text-muted">
              {e.progress.done}/{e.progress.total} {e.progress.unit}
            </span>
          )}
        </div>
        <p className="mt-1 line-clamp-3 break-words text-body text-text" title={e.explanation}>
          {e.explanation}
        </p>
      </div>
    </div>
  );
}

export function EventFeed({ events, max = 300 }: { events: TimelineEvent[]; max?: number }) {
  const [decisionsOnly, setDecisionsOnly] = useState(false);
  const shown = useMemo(() => {
    const list = decisionsOnly ? events.filter(isSignificant) : events;
    return list.slice(-max).reverse();
  }, [events, decisionsOnly, max]);
  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2 text-label text-muted">
        <span>
          {events.length} event{events.length === 1 ? "" : "s"} · newest first
        </span>
        <label className="flex min-h-11 cursor-pointer items-center gap-2 font-medium text-text">
          <input type="checkbox" checked={decisionsOnly} onChange={(e) => setDecisionsOnly(e.target.checked)} className="size-4 accent-[var(--color-brand)]" />
          Decisions only
        </label>
      </div>
      {shown.length === 0 ? (
        <Empty title="No events yet">Events appear here as the backend writes them to the ledger.</Empty>
      ) : (
        <div className="max-h-[640px] divide-y divide-line overflow-y-auto rounded-lg border border-line" aria-live="polite" aria-relevant="additions">
          {shown.map((e) => (
            <EventRow key={e.id} e={e} />
          ))}
        </div>
      )}
    </div>
  );
}
