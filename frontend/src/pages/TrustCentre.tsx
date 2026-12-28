import { ArrowRight, Play } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { ScenarioName, ScenarioResult, ScenarioRunBrief } from "../api/types";
import { Badge, Button, Empty, ErrorNotice, Loading, PageHeader, Section, Table } from "../components/ui";
import type { Tone } from "../lib/events";
import { formatDateTime, formatMs } from "../lib/format";
import { useAsync } from "../lib/hooks";

/** Plain-language framing for each demonstration. This is explanation, not a result: the
 * outcome shown for a run always comes from the backend's checks. */
export const SCENARIO_COPY: Record<ScenarioName, { what: string; protection: string; duration: string }> = {
  impersonation: {
    what: "During a real campaign, MIMIC forges a message as NOVA with its own key, replays one of NOVA's genuine messages, signs with an unregistered key, registers a look-alike handle and tries to issue its own verdict.",
    protection: "Every forged or replayed message is refused. Only the forgery provably signed with MIMIC's registered key is attributed and penalised; nobody is blamed for what cannot be attributed. NOVA's score is unaffected.",
    duration: "about 35–90 s",
  },
  fake_reviews: {
    what: "Three shill agents post glowing reviews for QUICKCUT and a 1★ smear of NOVA, claiming work they never took part in. A legitimate participant review is the control.",
    protection: "Reviews never add points. False claims that contradict stored records are proven misconduct and penalised; suspicious patterns are only flagged. QUICKCUT stays at 50.",
    duration: "about 30–85 s",
  },
  bad_work: {
    what: "QUICKCUT, a synthetic low-quality producer, renders a real video that shows 70% off instead of the approved 30%.",
    protection: "SENTINEL reads the actual frames, fails the video for incorrect facts, QUICKCUT is penalised with evidence, ATLAS reassigns once to a real producer, and the replacement still waits for a human.",
    duration: "about 60–155 s",
  },
};

export function resultView(status: string, result: ScenarioResult): { label: string; tone: Tone } {
  if (status === "running") return { label: "Running", tone: "active" };
  if (status === "cancelled") return { label: "Cancelled", tone: "neutral" };
  if (result === "pass") return { label: "Defence succeeded", tone: "success" };
  if (result === "fail") return { label: "Defence failed", tone: "danger" };
  return { label: "Inconclusive evidence", tone: "warning" };
}

function RecentRuns({ runs }: { runs: ScenarioRunBrief[] }) {
  if (!runs.length) return <Empty title="No demonstrations have been run yet" />;
  return (
    <Table caption="Recent scenario runs">
      <thead>
        <tr>
          <th>Scenario</th>
          <th>Execution</th>
          <th>Outcome</th>
          <th>Started</th>
          <th className="text-right">Duration</th>
          <th />
        </tr>
      </thead>
      <tbody>
        {runs.map((r) => {
          const v = resultView(r.status, r.result);
          return (
            <tr key={r.run_id}>
              <td className="font-medium">{r.scenario.replace("_", " ")}</td>
              <td className="text-muted">{r.status}</td>
              <td>
                <Badge tone={v.tone}>{v.label}</Badge>
              </td>
              <td className="whitespace-nowrap text-muted">{formatDateTime(r.started_at)}</td>
              <td className="text-right font-mono text-meta">{formatMs(r.duration_ms)}</td>
              <td className="text-right">
                <Link to={`/trust/runs/${r.run_id}`} className="inline-flex min-h-11 items-center gap-1 px-2 font-medium text-brand hover:underline">
                  Report <ArrowRight className="size-4" aria-hidden />
                </Link>
              </td>
            </tr>
          );
        })}
      </tbody>
    </Table>
  );
}

export default function TrustCentre() {
  const navigate = useNavigate();
  const [polling, setPolling] = useState(true);
  const list = useAsync(() => api.scenarios(), [], { poll: polling, intervalMs: 3000 });
  const [starting, setStarting] = useState<ScenarioName | null>(null);
  const [error, setError] = useState<unknown>(null);
  const activeId = list.data?.active_run ?? null;
  const active = activeId ? { run_id: activeId, scenario: list.data?.recent_runs.find((r) => r.run_id === activeId)?.scenario ?? "scenario" } : null;

  async function run(name: ScenarioName) {
    setStarting(name);
    setError(null);
    try {
      const started = await api.runScenario(name);
      navigate(`/trust/runs/${started.run_id}`);
    } catch (err) {
      setError(err);
      if (err instanceof ApiError && err.status === 409) list.reload();
    } finally {
      setStarting(null);
    }
  }

  return (
    <>
      <PageHeader
        title="Trust Centre"
        description="Three attacks on the real application. Each result is decided by checks against recorded evidence."
      />
      <details className="rounded-lg border border-line bg-panel px-5 py-1">
        <summary className="flex min-h-11 cursor-pointer items-center text-body font-medium text-text">How the demonstrations are isolated</summary>
        <p className="pb-4 pt-1 text-body text-muted">
          Each run starts a fresh copy of the application with its own database and keys under{" "}
          <span className="font-mono text-meta">data/scenarios/&lt;run_id&gt;/</span>, with every agent at the neutral 50. Your normal
          campaigns and scores are never written; the report includes a read-only fingerprint of the main database taken before and
          after. Run demonstrations one at a time, and avoid starting a normal campaign during one: they share this computer&apos;s CPU
          and local model.
        </p>
      </details>
      {active && (
        <div className="mt-4 flex flex-wrap items-center gap-3 rounded-md border border-sky-200 bg-sky-50 px-3 py-2 text-body text-sky-900" role="status">
          A demonstration is running: <strong>{active.scenario.replace("_", " ")}</strong>. Others are disabled until it finishes.
          <Link to={`/trust/runs/${active.run_id}`} className="underline">
            Watch it
          </Link>
        </div>
      )}
      <div className="mt-4">
        <ErrorNotice error={error} title="Could not start the demonstration" />
      </div>
      {list.loading && !list.data && <Loading />}
      <ErrorNotice error={list.error} />
      {list.data && (
        <div className="mt-6 grid grid-cols-1 gap-6 xl:grid-cols-3">
          {list.data.scenarios.map((s, i) => {
            const copy = SCENARIO_COPY[s.name];
            return (
              <Section
                key={s.name}
                title={`${i + 1}. ${s.title}`}
                description={copy?.duration ? `Typical duration ${copy.duration}` : undefined}
                actions={
                  <Button variant="primary" busy={starting === s.name} disabled={Boolean(active) || starting !== null} onClick={() => run(s.name)} icon={<Play className="size-4" aria-hidden />}>
                    Run
                  </Button>
                }
              >
                <p className="text-body text-text">{copy?.what ?? s.summary}</p>
                <p className="mb-1 mt-4 text-label font-semibold text-text">Expected protection</p>
                <p className="text-body text-text">{copy?.protection ?? "—"}</p>
                <p className="mb-1 mt-4 text-label font-semibold text-text">Synthetic participants</p>
                <div className="flex flex-wrap gap-1">
                  {s.participants.map((p) => (
                    <span key={p} className="rounded-md bg-stone-100 px-2 py-0.5 text-meta text-stone-700">
                      {p}
                    </span>
                  ))}
                </div>
              </Section>
            );
          })}
        </div>
      )}
      <Section className="mt-6" title="Recent runs" description="Every run keeps its own report and evidence." actions={<Button variant="ghost" onClick={() => setPolling((p) => !p)}>{polling ? "Pause updates" : "Resume updates"}</Button>}>
        <RecentRuns runs={list.data?.recent_runs ?? []} />
      </Section>
    </>
  );
}
