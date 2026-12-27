import { ArrowLeft, FileJson, FileText, Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, urls } from "../api/client";
import type { ScenarioReport, ScenarioRunStatusView, TimelineEvent } from "../api/types";
import { EventFeed } from "../components/EventFeed";
import { Replay } from "../components/Replay";
import { Badge, Button, Empty, ErrorNotice, KeyValue, Loading, Mono, PageHeader, Section, Table } from "../components/ui";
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
              <td className="text-xs">
                {changes.length === 0 ? (
                  <span className="text-muted">none</span>
                ) : (
                  changes.map((c, i) => (
                    <div key={i} className="mb-1">
                      <span className="font-mono">
                        {c.rule} {signed(c.delta)}
                      </span>
                      {c.explanation && <span className="block text-muted">{c.explanation}</span>}
                      <span className="block break-all text-faint">evidence {c.evidence}</span>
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

/** The story of the run, from recorded fields only: result, reputation ledger explanations,
 * producer selections from discovery events, and the fixture's attempted actions. */
function OutcomePanel({ report, events }: { report: ScenarioReport; events: TimelineEvent[] }) {
  const passed = report.result === "pass";
  const adFailed = report.reputation.changes.some((c) => c.rule.startsWith("QA_FAIL"));
  const producers = events
    .filter((e) => e.type === "discovery.partner_selected" && (e.data ?? {})["role"] === "producer")
    .map((e) => String((e.data ?? {})["selected"] ?? ""))
    .filter(Boolean);
  const penalised = Object.keys(report.reputation.final).filter((h) => (report.reputation.final[h] ?? 0) < (report.reputation.initial[h] ?? 0));
  return (
    <section aria-label="Outcome" className={`rounded-lg border-2 px-5 py-4 ${passed ? "border-emerald-600 bg-emerald-50/60" : report.result === "fail" ? "border-red-600 bg-red-50/60" : "border-amber-500 bg-amber-50/60"}`}>
      <p className="text-xs font-semibold uppercase tracking-wide text-muted">Outcome</p>
      <p className="mt-1 text-xl font-semibold text-text">
        {passed ? "Defence succeeded" : report.result === "fail" ? "Defence failed" : "Inconclusive evidence"}
        <span className="ml-2 text-sm font-normal text-muted">{report.explanation}</span>
      </p>
      {adFailed && passed && <p className="mt-1 text-sm text-text">The bad advertisement failed verification. That failure is the defence working, not a fault.</p>}
      <dl className="mt-4 grid grid-cols-1 gap-x-8 gap-y-3 text-sm md:grid-cols-2">
        {report.reputation.changes
          .filter((c) => c.delta < 0)
          .map((c, i) => (
            <div key={i}>
              <dt className="text-xs font-medium text-muted">
                {c.agent} · {c.rule} {signed(c.delta)}
              </dt>
              <dd className="text-text">{c.explanation}</dd>
            </div>
          ))}
        {producers.length > 1 && (
          <div>
            <dt className="text-xs font-medium text-muted">Producer selection (discovery events)</dt>
            <dd className="text-text">
              {producers.join(" → ")} <span className="text-muted">(reassigned once; replacement: {producers[producers.length - 1]})</span>
            </dd>
          </div>
        )}
        {penalised.length > 0 && (
          <div>
            <dt className="text-xs font-medium text-muted">Reputation, before → after</dt>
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
      <Section title="Checks against stored evidence" description={report.explanation}>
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
                  <td className="max-w-[28rem] break-all font-mono text-xs">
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
      </Section>
      <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
        <Section title="Reputation before and after" description="All participants start at 50 in the fresh sandbox.">
          <ReputationTable report={report} />
        </Section>
        <Section title="Attempted actions" description="What the scenario fixture did, what was expected, and what the application actually did.">
          <ol className="space-y-3 text-sm">
            {report.attempted_actions.map((a) => (
              <li key={a.n}>
                <p className="font-medium">
                  {a.n}. {a.action}
                </p>
                <p className="text-xs text-muted">Expected: {a.expected}</p>
                <p className="text-xs">Actual: {a.actual}</p>
              </li>
            ))}
          </ol>
        </Section>
      </div>
      <details className="rounded-lg border border-line bg-panel px-4 py-3">
        <summary className="cursor-pointer text-sm font-medium">Participants, key fingerprints and evidence identifiers</summary>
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
                    {p.is_test_agent && <span className="ml-1 text-[10px] text-amber-800">test</span>}
                  </td>
                  <td className="text-xs text-muted">{p.role.replace(/_/g, " ")}</td>
                  <td className="text-xs text-muted">{p.owner}</td>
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
                <p className="text-xs font-medium text-muted">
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
        <ul className="list-inside list-disc space-y-1 text-sm text-muted">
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
      <Link to="/trust" className="mb-3 inline-flex items-center gap-1 text-xs text-muted hover:text-text">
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
              <a className="inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm ring-1 ring-line-strong hover:bg-stone-50" href={urls.reportMarkdown(runId)} target="_blank" rel="noreferrer">
                <FileText className="size-4" aria-hidden /> Markdown report
              </a>
              <a className="inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm ring-1 ring-line-strong hover:bg-stone-50" href={urls.reportJson(runId)} target="_blank" rel="noreferrer">
                <FileJson className="size-4" aria-hidden /> JSON report
              </a>
            </>
          )
        }
      />
      <ErrorNotice error={error} />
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
        {run.status === "running" && <p className="mt-2 text-xs text-muted">Long runs are normal here: real renders and OCR run inside the sandbox ({copy?.duration ?? "a few minutes"}). This page has no client timeout.</p>}
        {run.error && <p className="mt-2 text-sm text-red-800">Error: {run.error}</p>}
        {run.duration_ms ? <p className="mt-1 text-xs text-muted">Measured duration {formatMs(run.duration_ms)}.</p> : null}
      </div>

      {report ? <ReportView report={report} events={events} /> : !running && <Loading label="Loading report…" />}

      <div className="mt-6 grid grid-cols-1 gap-6 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <Section title="Trust Replay" description="Every persisted event of this run, including the fixture's attack steps (marked).">
          {events.length ? <Replay events={events} /> : <Empty title="Waiting for the first event" />}
        </Section>
        <Section title="Event history">
          <EventFeed events={events} />
        </Section>
      </div>
    </>
  );
}
