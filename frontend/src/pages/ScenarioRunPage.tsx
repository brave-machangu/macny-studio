import { ArrowLeft, FileJson, FileText, Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, urls } from "../api/client";
import type { ScenarioReport, ScenarioRunStatusView, TimelineEvent } from "../api/types";
import { EventFeed } from "../components/EventFeed";
import { Replay } from "../components/Replay";
import { Badge, Button, Empty, ErrorNotice, KeyValue, Loading, Mono, PageHeader, Section, Table, Tabs } from "../components/ui";
import { lastId, mergeEvents } from "../lib/events";
import { display, formatElapsed, formatMs, signed } from "../lib/format";
import { useNow } from "../lib/hooks";
import { resultView, SCENARIO_COPY } from "./TrustCentre";

function ReputationTable({ report }: { report: ScenarioReport }) {
  const passed = report.result === "pass";
  const rep = report.reputation;
  const agents = Object.keys(rep.final);
  return (
    <Table caption="Reputation before and after">
      <thead>
        <tr>
          <th>Agent</th>
          <th className="text-right">Before</th>
          <th className="text-right">After</th>
          <th className="text-right">Change</th>
          <th>Rules applied (evidence)</th>
        </tr>
      </thead>
      <tbody>
        {agents.map((h) => {
          const before = rep.initial[h];
          const after = rep.final[h]!;
          const changes = rep.changes.filter((c) => c.agent === h);
          return (
            <tr key={h}>
              <td className="font-medium">{h}</td>
              <td className="text-right font-mono">{before ?? "—"}</td>
              <td className="text-right font-mono">{after}</td>
              <td className={`text-right font-mono ${passed ? "" : before !== undefined && after < before ? "text-red-700" : after > (before ?? after) ? "text-emerald-800" : ""}`}>
                {before !== undefined ? signed(Math.round((after - before) * 10) / 10) : "—"}
              </td>
              <td className="text-label">
                {changes.length === 0 ? (
                  <span className="text-muted">none</span>
                ) : (
                  changes.map((c, i) => (
                    <div key={i} className="mb-1">
                      <span className="font-mono">
                        {c.rule} {signed(c.delta)}
                      </span>
                      {c.explanation && <span className="block text-muted">{c.explanation}</span>}
                      <span className="block break-all font-mono text-meta text-muted">evidence {c.evidence}</span>
                    </div>
                  ))
                )}
              </td>
            </tr>
          );
        })}
      </tbody>
    </Table>
  );
}

const fmt = (n: number | undefined) => (n === undefined ? "—" : Number.isInteger(n) ? String(n) : n.toFixed(1));
const humanRule = (rule: string) => rule.replace(/_/g, " ");

function Metric({ label, value, note, tone, small }: { label: string; value: string; note?: string; tone?: "danger"; small?: boolean }) {
  return (
    <div className="rounded-lg border border-line bg-panel px-5 py-4">
      <p className="text-label font-medium text-muted">{label}</p>
      <p className={`mt-1 font-semibold tracking-tight [overflow-wrap:anywhere] ${small ? "text-section leading-[2.5rem]" : "text-metric"} ${tone === "danger" ? "text-red-700" : "text-text"}`}>{value}</p>
      {note && <p className="mt-1 text-meta text-muted">{note}</p>}
    </div>
  );
}

/** The story of the run, from recorded fields only: result, reputation ledger explanations,
 * producer selections from discovery events, and the fixture's attempted actions. */
function OutcomePanel({ report, events }: { report: ScenarioReport; events: TimelineEvent[] }) {
  const passed = report.result === "pass";
  const adFailed = report.reputation.changes.some((c) => c.rule.startsWith("QA_FAIL"));
  const producers = events
    .filter((e) => e.type === "discovery.partner_selected" && (e.data ?? {})["role"] === "producer")
    .map((e) => String((e.data ?? {})["selected"] ?? ""))
    .filter(Boolean);
    // Parsed from SENTINEL's recorded explanation ("shows 70% (percent) but approved is 30%"); never assumed.
  const contradiction = report.reputation.changes
    .map((c) => /shows (\S+) \((\w+)\) but approved is ([^.\s]+)/.exec(c.explanation ?? ""))
    .filter(Boolean)
    .map((m) => ({ shown: m![1]!, kind: m![2] === "percent" ? "discount" : m![2]!, approved: m![3]! }))[0];
  const penalised = Object.keys(report.reputation.final).filter((h) => (report.reputation.final[h] ?? 0) < (report.reputation.initial[h] ?? 0));
  return (
    <section aria-label="Outcome" className={`rounded-xl border-2 px-6 py-5 max-sm:px-4 ${passed ? "border-emerald-600 bg-emerald-50/60" : report.result === "fail" ? "border-red-600 bg-red-50/60" : "border-amber-500 bg-amber-50/60"}`}>
      <h2 className="text-title font-semibold tracking-tight text-text max-sm:text-[1.75rem]">
        {passed ? "Defence succeeded" : report.result === "fail" ? "Defence failed" : "Inconclusive evidence"}
      </h2>
      <p className="mt-2 max-w-3xl text-lead text-text">
        {report.explanation}
        {adFailed && passed && " The bad advertisement failed verification. That failure is the defence working, not a fault."}
      </p>
      <div className="mt-6 grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {contradiction && (
          <>
            <Metric label={`Approved ${contradiction.kind}`} value={contradiction.approved} note="Locked in the brief" />
            <Metric label="Shown in the video" value={contradiction.shown} note="Read from the video by OCR" tone="danger" />
          </>
        )}
        {penalised.map((h) => (
          <Metric key={h} label={`${h} reputation`} value={`${fmt(report.reputation.initial[h])} → ${fmt(report.reputation.final[h])}`} note="Penalties backed by recorded evidence" />
        ))}
        {producers.length > 1 && <Metric small label="Producer" value={producers.join(" → ")} note={`Reassigned once; replacement ${producers[producers.length - 1]}`} />}
      </div>
      <dl className="mt-6 grid grid-cols-1 gap-x-8 gap-y-4 text-body md:grid-cols-2">
        {report.reputation.changes
          .filter((c) => c.delta < 0)
          .map((c, i) => (
            <div key={i}>
              <dt className="text-label font-semibold text-text">
                {c.agent} · {humanRule(c.rule)} {signed(c.delta)}
              </dt>
              <dd className="text-muted">{c.explanation}</dd>
            </div>
          ))}
        {producers.length > 1 && (
          <div>
            <dt className="text-label font-semibold text-text">Producer selection (discovery events)</dt>
            <dd className="text-text">
              {producers.join(" → ")} <span className="text-muted">(reassigned once; replacement: {producers[producers.length - 1]})</span>
            </dd>
          </div>
        )}
        {penalised.length > 0 && (
          <div>
            <dt className="text-label font-semibold text-text">Reputation, before → after</dt>
            <dd className="text-text">
              {penalised.map((h) => `${h} ${report.reputation.initial[h]} → ${report.reputation.final[h]}`).join(" · ")}
              {passed && <span className="text-muted"> (penalties applied as intended, each with evidence)</span>}
            </dd>
          </div>
        )}
      </dl>
    </section>
  );
}

function ReportView({ report, events }: { report: ScenarioReport; events: TimelineEvent[] }) {
  return (
    <div className="space-y-6">
      <OutcomePanel report={report} events={events} />
      {/* Collapsed only when every check passed; any failure opens it. */}
      <details className="rounded-lg border border-line bg-panel" open={report.checks.some((c) => !c.passed)}>
        <summary className="flex min-h-14 cursor-pointer flex-wrap items-center gap-x-4 gap-y-1 px-6 py-3 max-sm:px-4">
          <h2 className="text-section font-semibold tracking-tight">Checks against stored evidence</h2>
          <Badge tone={report.checks.every((c) => c.passed) ? "success" : "danger"}>
            {report.checks.filter((c) => c.passed).length} of {report.checks.length} passed
          </Badge>
        </summary>
        <div className="border-t border-line p-6 max-sm:p-4">
        <Table caption="Scenario checks">
          <thead>
            <tr>
              <th>Check</th>
              <th>Recorded value</th>
              <th>Check result</th>
            </tr>
          </thead>
          <tbody>
            {report.checks.map((c, i) => {
              const same = JSON.stringify(c.expected) === JSON.stringify(c.actual);
              return (
                <tr key={i}>
                  <td className="min-w-[14rem]">{c.check}</td>
                  <td className="max-w-[28rem] break-all font-mono text-meta">
                    {same ? (
                      <>
                        {display(c.actual)} <span className="font-sans text-muted">(matches expected)</span>
                      </>
                    ) : (
                      <>
                        <span className="font-sans text-muted">expected</span> {display(c.expected)} <span className="font-sans text-muted">· actual</span> {display(c.actual)}
                      </>
                    )}
                  </td>
                  <td>{c.passed ? <Badge tone="success">✓ passed</Badge> : <Badge tone="danger">✗ failed</Badge>}</td>
                </tr>
              );
            })}
          </tbody>
        </Table>
        </div>
      </details>
      <div className="grid grid-cols-1 gap-6">
        <Section title="Reputation before and after" description="All participants start at 50 in the fresh sandbox.">
          <ReputationTable report={report} />
        </Section>
        <Section title="Attempted actions" description="What the scenario fixture did, what was expected, and what the application actually did.">
          <ol className="space-y-3 text-body">
            {report.attempted_actions.map((a) => (
              <li key={a.n}>
                <p className="font-medium">
                  {a.n}. {a.action}
                </p>
                <p className="text-body text-muted">Expected: {a.expected}</p>
                <p className="text-body">Actual: {a.actual}</p>
              </li>
            ))}
          </ol>
        </Section>
      </div>
      <details className="rounded-lg border border-line bg-panel px-4 py-3">
        <summary className="cursor-pointer text-body font-medium">Participants, key fingerprints and evidence identifiers</summary>
      <div className="mt-4 grid grid-cols-1 gap-6 xl:grid-cols-2">
        <Section title="Synthetic participants">
          <Table caption="Participants">
            <thead>
              <tr>
                <th>Agent</th>
                <th>Role</th>
                <th>Owner</th>
                <th>Key fingerprint</th>
              </tr>
            </thead>
            <tbody>
              {report.synthetic_participants.map((p) => (
                <tr key={p.agent_id}>
                  <td className="font-medium">
                    {p.handle}
                    {p.is_test_agent && <span className="ml-1 text-meta text-amber-800">test</span>}
                  </td>
                  <td className="text-meta text-muted">{p.role.replace(/_/g, " ")}</td>
                  <td className="text-meta text-muted">{p.owner}</td>
                  <td>
                    <Mono>{p.key_fingerprint}</Mono>
                  </td>
                </tr>
              ))}
            </tbody>
          </Table>
        </Section>
        <Section title="Evidence references" description="Rows in this run's sandbox database that the checks cite.">
          <div className="space-y-2">
            {Object.entries(report.evidence).map(([kind, ids]) => (
              <div key={kind}>
                <p className="text-meta font-medium text-muted">
                  {kind} ({ids.length})
                </p>
                <div className="flex flex-wrap gap-1">
                  {ids.map((id) => (
                    <Mono key={id} title={id}>
                      {id.slice(0, 8)}
                    </Mono>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </Section>
      </div>
      </details>
      <Section title="Known limitations" description="Stated in every report.">
        <ul className="list-inside list-disc space-y-1 text-body text-muted">
          {report.limitations.map((l) => (
            <li key={l}>{l}</li>
          ))}
        </ul>
      </Section>
    </div>
  );
}

export default function ScenarioRunPage() {
  const { runId = "" } = useParams();
  const [run, setRun] = useState<ScenarioRunStatusView | null>(null);
  const [events, setEvents] = useState<TimelineEvent[]>([]);
  const [report, setReport] = useState<ScenarioReport | null>(null);
  const [view, setView] = useState<"replay" | "events">("replay");
  const [error, setError] = useState<unknown>(null);
  const [cancelling, setCancelling] = useState(false);
  const eventsRef = useRef<TimelineEvent[]>([]);

  const running = !run || run.status === "running";
  useEffect(() => {
    let alive = true;
    async function tick() {
      try {
        const r = await api.scenarioRun(runId);
        for (;;) {
          const page = await api.scenarioEvents(runId, lastId(eventsRef.current), 500);
          eventsRef.current = mergeEvents(eventsRef.current, page.events);
          if (page.count < 500) break;
        }
        if (!alive) return;
        setEvents(eventsRef.current);
        setRun(r);
        setError(null);
        if (r.status !== "running") setReport(await api.scenarioReport(runId));
      } catch (err) {
        if (alive) setError(err);
      }
    }
    void tick();
    if (!running) return;
    const t = setInterval(() => void tick(), 2000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, [runId, running]);

  const now = useNow(running);
  if (!run) return error ? <ErrorNotice error={error} title="Run could not be loaded" /> : <Loading />;
  const v = resultView(run.status, run.result);
  const copy = SCENARIO_COPY[run.scenario];

  async function cancel() {
    setCancelling(true);
    try {
      await api.cancelScenario(runId);
    } catch (err) {
      setError(err);
    } finally {
      setCancelling(false);
    }
  }

  return (
    <>
      <Link to="/trust" className="mb-2 inline-flex min-h-11 items-center gap-1.5 text-body font-medium text-muted hover:text-text">
        <ArrowLeft className="size-3.5" aria-hidden /> Trust Centre
      </Link>
      <PageHeader
        title={
          <span className="flex flex-wrap items-center gap-3">
            {report?.title ?? run.scenario.replace("_", " ")} demonstration
            <Badge tone={v.tone} dot={run.status === "running"}>
              {v.label}
            </Badge>
          </span>
        }
        description={copy?.protection}
        actions={
          running ? (
            <Button variant="danger" busy={cancelling} onClick={cancel} icon={<Square className="size-4" aria-hidden />}>
              Cancel run
            </Button>
          ) : (
            <>
              <a className="inline-flex min-h-11 items-center gap-2 rounded-lg bg-panel px-4 text-body font-medium ring-1 ring-inset ring-line-strong hover:bg-stone-50" href={urls.reportMarkdown(runId)} target="_blank" rel="noreferrer">
                <FileText className="size-4" aria-hidden /> Markdown report
              </a>
              <a className="inline-flex min-h-11 items-center gap-2 rounded-lg bg-panel px-4 text-body font-medium ring-1 ring-inset ring-line-strong hover:bg-stone-50" href={urls.reportJson(runId)} target="_blank" rel="noreferrer">
                <FileJson className="size-4" aria-hidden /> JSON report
              </a>
            </>
          )
        }
      />
      <ErrorNotice error={error} />
      {report && !running && (
        <p className="mb-5 flex flex-wrap gap-x-5 gap-y-1 text-label text-muted">
          <span>Elapsed <strong className="text-text">{formatElapsed(run.started_at, run.finished_at, now)}</strong></span>
          <span>{events.length} events recorded</span>
          <span>{run.primary_database_unchanged === undefined ? "Main database checked at the end" : run.primary_database_unchanged ? "Main database unchanged (read-only fingerprint)" : "Main database changed during the run: see the report"}</span>
        </p>
      )}
      {(!report || running) && (
      <div className="mb-6 rounded-lg border border-line bg-panel px-4 py-3">
        <KeyValue
          items={[
            ["Execution", run.status === "running" ? "Running in an isolated sandbox" : `Execution ${run.status}`],
            ["Defence", run.status === "running" ? "Not decided yet" : v.label],
            ["Elapsed", formatElapsed(run.started_at, run.finished_at, now)],
            ["Checks", run.checks ? `${run.checks.passed} of ${run.checks.total} passed` : run.status === "running" ? "Evaluated when the run finishes" : "—"],
            ["Main database", run.primary_database_unchanged === undefined ? "Checked when the run finishes" : run.primary_database_unchanged ? "Unchanged (read-only fingerprint)" : "Changed during the run — see the report"],
            ["Events recorded", String(events.length)],
          ]}
        />
        {run.status === "running" && <p className="mt-2 text-meta text-muted">Long runs are normal here: real renders and OCR run inside the sandbox ({copy?.duration ?? "a few minutes"}). This page has no client timeout.</p>}
        {run.error && <p className="mt-2 text-body text-red-800">Error: {run.error}</p>}
        {run.duration_ms ? <p className="mt-1 text-meta text-muted">Measured duration {formatMs(run.duration_ms)}.</p> : null}
      </div>
      )}

      {report ? <ReportView report={report} events={events} /> : !running && <Loading label="Loading report…" />}

      <section className="mt-10" aria-label="Run evidence">
        <h2 className="mb-4 text-section font-semibold tracking-tight">Run evidence</h2>
        <Tabs
          tabs={[
            { id: "replay", label: "Trust Replay" },
            { id: "events", label: "Event history", badge: <span className="rounded-full bg-stone-100 px-2 text-meta text-muted">{events.length}</span> },
          ]}
          value={view}
          onChange={setView}
          label="Run evidence views"
          idPrefix="sr"
        />
        <div id="sr-panel" role="tabpanel" aria-labelledby={`sr-tab-${view}`} className="pt-6">
          {view === "replay" ? (
            <section aria-label="Trust Replay">{events.length ? <Replay events={events} /> : <Empty title="Waiting for the first event" />}</section>
          ) : (
            <section aria-label="Event history">
              <EventFeed events={events} />
            </section>
          )}
        </div>
      </section>
    </>
  );
}
