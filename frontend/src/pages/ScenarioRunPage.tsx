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
              <td className={`text-right font-mono ${before !== undefined && after < before ? "text-red-700" : after > (before ?? after) ? "text-emerald-800" : ""}`}>
                {before !== undefined ? signed(Math.round((after - before) * 10) / 10) : "—"}
              </td>
              <td className="text-xs">
                {changes.length === 0 ? (
                  <span className="text-muted">none</span>
                ) : (
                  changes.map((c, i) => (
                    <div key={i}>
                      <span className="font-mono">
                        {c.rule} {signed(c.delta)}
                      </span>{" "}
                      <span className="text-muted">({c.evidence})</span>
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

function ReportView({ report }: { report: ScenarioReport }) {
  return (
    <div className="space-y-6">
      <Section title="Checks against stored evidence" description={report.explanation}>
        <Table caption="Scenario checks">
          <thead>
            <tr>
              <th>Check</th>
              <th>Expected</th>
              <th>Actual</th>
              <th>Result</th>
            </tr>
          </thead>
          <tbody>
            {report.checks.map((c, i) => (
              <tr key={i}>
                <td>{c.check}</td>
                <td className="font-mono text-xs">{display(c.expected)}</td>
                <td className="font-mono text-xs">{display(c.actual)}</td>
                <td>{c.passed ? <Badge tone="success">passed</Badge> : <Badge tone="danger">failed</Badge>}</td>
              </tr>
            ))}
          </tbody>
        </Table>
      </Section>
      <div className="grid gap-6 xl:grid-cols-2">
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
      <div className="grid gap-6 xl:grid-cols-2">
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
            {run.scenario.replace("_", " ")} demonstration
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

      {report ? <ReportView report={report} /> : !running && <Loading label="Loading report…" />}

      <div className="mt-6 grid gap-6 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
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
