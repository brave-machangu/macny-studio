import { ChevronFirst, ChevronLast, ChevronLeft, ChevronRight, SkipBack, SkipForward } from "lucide-react";
import { useEffect, useMemo, useState, type KeyboardEvent } from "react";
import type { TimelineEvent } from "../api/types";
import { isSignificant, reputationOf } from "../lib/events";
import { formatDateTime, formatMs, signed } from "../lib/format";
import { outcomeTone } from "./EventFeed";
import { Badge, Button, Empty, KeyValue, Mono } from "./ui";

/** Step through persisted ledger events. Everything shown comes from the stored event;
 * fields the event does not carry are labelled "not recorded", never estimated. */
export function Replay({ events }: { events: TimelineEvent[] }) {
  const [index, setIndex] = useState(Math.max(0, events.length - 1));
  const [follow, setFollow] = useState(true);
  useEffect(() => {
    if (follow) setIndex(Math.max(0, events.length - 1));
  }, [events.length, follow]);

  const decisions = useMemo(() => events.map((e, i) => (isSignificant(e) ? i : -1)).filter((i) => i >= 0), [events]);
  if (!events.length) return <Empty title="Nothing to replay yet" />;

  const clamp = (i: number) => Math.min(events.length - 1, Math.max(0, i));
  const go = (i: number) => {
    setFollow(clamp(i) === events.length - 1);
    setIndex(clamp(i));
  };
  const prevDecision = decisions.filter((i) => i < index).pop();
  const nextDecision = decisions.find((i) => i > index);
  const e = events[clamp(index)]!;
  const rep = reputationOf(e);

  const onKey = (k: KeyboardEvent) => {
    if (k.key === "ArrowLeft") go(index - 1);
    else if (k.key === "ArrowRight") go(index + 1);
    else return;
    k.preventDefault();
  };

  return (
    <div onKeyDown={onKey} tabIndex={0} aria-label="Trust Replay: use left and right arrow keys to step through events" role="group" className="rounded-md focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-brand">
      <div className="mb-3 flex flex-wrap items-center gap-1.5">
        <Button variant="ghost" aria-label="First event" onClick={() => go(0)} icon={<ChevronFirst className="size-4" aria-hidden />} />
        <Button variant="secondary" onClick={() => go(index - 1)} disabled={index === 0} icon={<ChevronLeft className="size-4" aria-hidden />}>
          Previous
        </Button>
        <Button variant="secondary" onClick={() => go(index + 1)} disabled={index >= events.length - 1}>
          Next <ChevronRight className="size-4" aria-hidden />
        </Button>
        <Button variant="ghost" onClick={() => prevDecision !== undefined && go(prevDecision)} disabled={prevDecision === undefined} icon={<SkipBack className="size-4" aria-hidden />}>
          Previous decision
        </Button>
        <Button variant="ghost" onClick={() => nextDecision !== undefined && go(nextDecision)} disabled={nextDecision === undefined} icon={<SkipForward className="size-4" aria-hidden />}>
          Next decision
        </Button>
        <Button variant="ghost" aria-label="Latest event" onClick={() => go(events.length - 1)} icon={<ChevronLast className="size-4" aria-hidden />} />
        <span className="ml-auto text-label text-muted" aria-live="polite">
          Event {clamp(index) + 1} of {events.length} · sequence #{e.id}
        </span>
      </div>
      <input
        type="range"
        min={0}
        max={events.length - 1}
        value={clamp(index)}
        onChange={(ev) => go(Number(ev.target.value))}
        aria-label="Replay position"
        className="mb-4 w-full accent-[var(--color-brand)]"
      />
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <div>
          <div className="mb-2 flex flex-wrap items-center gap-2">
            <span className="text-sub font-semibold">{e.agent?.handle ?? "SYSTEM"}</span>
            <span className="font-mono text-meta text-muted">{e.type}</span>
            <Badge tone={outcomeTone(e.outcome)}>{e.outcome}</Badge>
            {isSignificant(e) && <Badge tone="info">decision</Badge>}
            {e.fixture && <Badge tone="warning">test fixture step</Badge>}
          </div>
          <p className="text-lead text-text">{e.explanation || "No explanation recorded."}</p>
          <div className="mt-4">
            <KeyValue
              items={[
                ["Time", formatDateTime(e.timestamp)],
                ["Workflow state", e.state && e.state !== "-" ? `${e.state} (stage: ${e.stage})` : "not recorded"],
                ["Agent kind", e.agent?.kind ?? "not recorded"],
                ["Duration", e.duration_ms !== null ? formatMs(e.duration_ms) : "not recorded"],
                ["Event hash", <Mono key="h" title={e.hash}>{e.hash.slice(0, 20)}…</Mono>],
              ]}
            />
          </div>
        </div>
        <div className="space-y-4">
          <div>
            <p className="mb-1 text-label font-semibold text-text">Reputation</p>
            {rep ? (
              <p className="text-body">
                <span className="font-semibold">{rep.agent ?? "Agent"}</span> {rep.before ?? "?"} → {rep.after ?? "?"}
                {rep.delta !== null && <span className="ml-1 font-mono">({signed(rep.delta)})</span>}
                {rep.rule && <span className="ml-1 text-muted">· {rep.rule}</span>}
              </p>
            ) : (
              <p className="text-body text-faint">No reputation change recorded on this event.</p>
            )}
          </div>
          <div>
            <p className="mb-1 text-label font-semibold text-text">Evidence references</p>
            {e.evidence_refs?.length ? (
              <ul className="space-y-0.5">
                {e.evidence_refs.map((r) => (
                  <li key={r}>
                    <Mono>{r}</Mono>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-body text-faint">None recorded.</p>
            )}
          </div>
          {e.data && (
            <details>
              <summary className="flex min-h-11 cursor-pointer items-center text-body font-medium text-text">Recorded event data</summary>
              <pre className="mt-1 max-h-56 overflow-auto rounded bg-stone-50 p-2 text-meta leading-snug">{JSON.stringify(e.data, null, 2)}</pre>
            </details>
          )}
        </div>
      </div>
    </div>
  );
}
