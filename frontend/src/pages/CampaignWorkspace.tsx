import { Check, Play, Radio, RefreshCw, WifiOff } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import type { Agent, Artifact, Campaign, CampaignStatusSnapshot, TimelineEvent, Verification } from "../api/types";
import { AgentNetwork } from "../components/AgentNetwork";
import { DiscoveryPanel } from "../components/DiscoveryPanel";
import { EventFeed, EventRow } from "../components/EventFeed";
import { EvidencePanel } from "../components/EvidencePanel";
import { HumanControls } from "../components/HumanControls";
import { Replay } from "../components/Replay";
import { Badge, Button, cx, ErrorNotice, KeyValue, Loading, Notice, PageHeader, Tabs } from "../components/ui";
import { ArtifactDetails, VideoFigure } from "../components/VideoPanel";
import { isSignificant, latestProgress, reachedPosition, STAGE_STEPS, stagePosition, stageSummary } from "../lib/events";
import { formatElapsed, formatMs } from "../lib/format";
import { useNow } from "../lib/hooks";
import { useCampaignStream, type StreamState } from "../lib/useCampaignStream";

function StreamIndicator({ state, attempt, onRetry }: { state: StreamState; attempt: number; onRetry: () => void }) {
  if (state === "live")
    return (
      <span className="inline-flex items-center gap-1.5 text-label text-emerald-800">
        <Radio className="size-3.5" aria-hidden /> Live stream connected
      </span>
    );
  if (state === "idle") return <span className="text-label text-muted">No automated work pending</span>;
  if (state === "loading") return <span className="text-label text-muted">Loading history…</span>;
  return (
    <span className="inline-flex flex-wrap items-center gap-2 text-label text-amber-900">
      <WifiOff className="size-3.5" aria-hidden /> Connection lost; reconnecting (attempt {attempt}). Showing the last status snapshot.
      <button className="min-h-11 px-1 font-medium underline" onClick={onRetry}>
        Retry now
      </button>
    </span>
  );
}

const TERMINAL_LABEL: Record<string, string> = { cancelled: "Cancelled", rejected: "Rejected by human", failed: "Failed" };

function Stepper({ stage, status, events }: { stage: string; status: string; events: TimelineEvent[] }) {
  const onPath = stagePosition(stage);
  // Off the happy path (cancelled, rejected, failed): show how far the recorded events got.
  const pos = onPath >= 0 ? onPath : reachedPosition(events);
  const terminal = TERMINAL_LABEL[stage];
  const branch = onPath < 0 || ["reassigning", "needs_review"].includes(stage);
  return (
    <ol className="flex flex-wrap items-center gap-x-1 gap-y-2" aria-label="Workflow progress">
      {STAGE_STEPS.map((s, i) => {
        if (terminal && i > pos) return null;
        const done = pos > i || status === "released";
        const current = pos === i && !done;
        return (
          <li key={s.key} className="flex items-center gap-1" aria-current={current ? "step" : undefined}>
            <span
              className={cx(
                "flex items-center gap-1 rounded-full px-2.5 py-1 text-label font-medium max-2xl:px-2",
                done && "bg-emerald-50 text-emerald-800",
                current && (branch ? "bg-amber-50 text-amber-900 ring-1 ring-amber-300" : "bg-sky-50 text-sky-800 ring-1 ring-sky-200"),
                !done && !current && "text-faint",
              )}
            >
              {done && <Check className="size-4" aria-hidden />}
              {s.label}
            </span>
            {(i < STAGE_STEPS.length - 1 || terminal) && <span className="h-px w-2 bg-line-strong max-2xl:hidden" aria-hidden />}
          </li>
        );
      })}
      {terminal && (
        <li className="rounded-full bg-stone-800 px-3 py-1 text-label font-medium text-white">
          {terminal}
          {stage === "cancelled" && STAGE_STEPS[pos] ? ` during ${STAGE_STEPS[pos]!.label.toLowerCase()}` : ""}
        </li>
      )}
    </ol>
  );
}

/** Ticks once a second on its own so the rest of the workspace does not re-render. */
function Elapsed({ from, to, active }: { from: string | null | undefined; to: string | null | undefined; active: boolean }) {
  const now = useNow(active);
  return <strong className="text-text">{formatElapsed(from, active ? null : to, now)}</strong>;
}

const TAB_IDS = ["overview", "network", "activity", "verification", "replay"] as const;
type TabId = (typeof TAB_IDS)[number];

export default function CampaignWorkspace() {
  const { id = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const tabParam = params.get("tab");
  const tab: TabId = (TAB_IDS as readonly string[]).includes(tabParam ?? "") ? (tabParam as TabId) : "overview";
  const setTab = (t: TabId) => setParams(t === "overview" ? {} : { tab: t }, { replace: true });
  const stream = useCampaignStream(id);
  const [campaign, setCampaign] = useState<Campaign | null>(null);
  const [status, setStatus] = useState<CampaignStatusSnapshot | null>(null);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [artifact, setArtifact] = useState<Artifact | null>(null);
  const [verification, setVerification] = useState<Verification | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [starting, setStarting] = useState(false);

  const refreshStatus = useCallback(async () => {
    try {
      setStatus(await api.status(id));
      setError(null);
    } catch (err) {
      setError(err);
    }
  }, [id]);

  useEffect(() => {
    setCampaign(null);
    setStatus(null);
    api.campaign(id).then(setCampaign, setError);
    void refreshStatus();
  }, [id, refreshStatus]);

  // Status snapshot follows the event stream (debounced); polls on its own if the stream is down.
  const eventCount = stream.events.length;
  useEffect(() => {
    const t = setTimeout(() => void refreshStatus(), 400);
    return () => clearTimeout(t);
  }, [eventCount, refreshStatus]);
  const streamDown = stream.state === "reconnecting" || stream.state === "error";
  useEffect(() => {
    if (!streamDown) return;
    const t = setInterval(() => void refreshStatus(), 4000);
    return () => clearInterval(t);
  }, [streamDown, refreshStatus]);

  // Agents (reputation shown on nodes) refresh when a reputation event arrives.
  const repEvents = useMemo(() => stream.events.filter((e) => e.type === "reputation.updated").length, [stream.events]);
  useEffect(() => {
    api.agents(true).then(setAgents, () => undefined);
  }, [repEvents]);

  const artifactKey = `${status?.artifact?.id}:${status?.artifact?.verification_status}`;
  useEffect(() => {
    const aid = status?.artifact?.id;
    if (!aid) return setArtifact(null);
    api.artifact(aid).then(setArtifact, () => setArtifact(null));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [artifactKey]);
  const verificationId = status?.verification?.id;
  useEffect(() => {
    if (!verificationId) return setVerification(null);
    api.verification(verificationId).then(setVerification, () => setVerification(null));
  }, [verificationId]);

  // If work restarted while the stream was idle (e.g. started from another tab), reopen it.
  const { resync } = stream;
  const lastResync = useRef(0);
  useEffect(() => {
    if (status && !status.resting && stream.state === "idle" && Date.now() - lastResync.current > 3000) {
      lastResync.current = Date.now();
      resync();
    }
  }, [status, stream.state, resync]);

  const active = Boolean(status && !status.resting);
  const progress = latestProgress(stream.events);
  const onChanged = useCallback(() => {
    void refreshStatus();
    resync();
  }, [refreshStatus, resync]);

  if (error && !status)
    return (
      <div className="space-y-3">
        <ErrorNotice error={error} title="Campaign could not be loaded" />
        <Button variant="secondary" onClick={() => void refreshStatus()} icon={<RefreshCw className="size-4" aria-hidden />}>
          Retry
        </Button>
      </div>
    );
  if (!status) return <Loading label="Loading campaign…" />;

  const summary = stageSummary(status.status);
  const ex = status.execution;
  const m = ex?.metrics;
  const facts = campaign?.facts.formatted;

  async function start() {
    setStarting(true);
    try {
      await api.run(id);
      onChanged();
    } catch (err) {
      setError(err);
    } finally {
      setStarting(false);
    }
  }

  const tabs: { id: TabId; label: string; badge?: ReactNode }[] = [
    { id: "overview", label: "Overview" },
    { id: "network", label: "Agent network" },
    { id: "activity", label: "Activity", badge: <span className="rounded-full bg-stone-100 px-2 text-meta text-muted">{stream.events.length}</span> },
    { id: "verification", label: "Verification" },
    { id: "replay", label: "Trust Replay" },
  ];
  const timings = [
    m?.planning_llm_ms !== undefined ? `planning ${formatMs(m.planning_llm_ms)} (${m.strategy_source})` : null,
    m?.render_ms?.length ? `render ${m.render_ms.map((x) => formatMs(x)).join(" + ")}` : null,
    m?.verification_ms?.length ? `verification ${m.verification_ms.map((x) => formatMs(x)).join(" + ")}` : null,
  ].filter((x): x is string => Boolean(x));
  const recent = stream.events.filter(isSignificant).slice(-4).reverse();
  const required = verification ? Object.values(verification.record.facts?.required ?? {}) : [];
  const confirmed = required.filter((f) => f.status === "confirmed").length;
  const verdict = verification?.record.verdict;

  return (
    <>
      <PageHeader
        title={
          <span className="flex flex-wrap items-center gap-x-4 gap-y-2">
            {status.business}
            <Badge tone={summary.tone} dot={summary.tone === "active"}>
              {summary.label}
            </Badge>
          </span>
        }
        description={
          <>
            {facts?.product && <span className="font-medium text-text">{facts.product} · </span>}
            {summary.detail}
          </>
        }
        actions={
          <>
            {status.next_actions.includes("run") && (
              <Button variant="primary" busy={starting} onClick={start} icon={<Play className="size-4" aria-hidden />}>
                Start autonomous execution
              </Button>
            )}
            <Button variant="ghost" onClick={onChanged} icon={<RefreshCw className="size-4" aria-hidden />}>
              Refresh
            </Button>
          </>
        }
      />
      <div className="mb-5 space-y-3">
        <div className="flex flex-wrap items-center gap-x-6 gap-y-2 text-label text-muted">
          <Stepper stage={status.stage} status={status.status} events={stream.events} />
          <span className="flex flex-wrap items-center gap-x-6 gap-y-1">
          <span>
            Elapsed{" "}
            <Elapsed from={ex?.started_at} to={ex?.automation_finished_at ?? stream.events[stream.events.length - 1]?.timestamp ?? null} active={active} />
          </span>
          {progress && active && (
            <span aria-live="polite">
              <strong className="text-text">{progress.done} of {progress.total}</strong> {progress.unit} checked
            </span>
          )}
          <StreamIndicator state={stream.state} attempt={stream.attempt} onRetry={resync} />
          </span>
        </div>
        {ex?.error && <ErrorNotice error={new Error(ex.error)} title="Execution error" />}
        {ex?.scenario && <Notice tone="warning">Controlled scenario run: {ex.scenario}</Notice>}
      </div>

      <Tabs tabs={tabs} value={tab} onChange={setTab} label="Campaign views" idPrefix="cw" />
      <div id="cw-panel" role="tabpanel" aria-labelledby={`cw-tab-${tab}`} className="pt-6">
        {tab === "overview" && (
          // Small screens: decision, then the video it applies to, then details. Wide screens: video left.
          <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-[auto_minmax(0,1fr)] lg:grid-rows-[auto_1fr] lg:gap-x-8 lg:gap-y-0">
            <section className="min-w-0 space-y-4 rounded-xl border border-line bg-panel p-6 max-sm:p-4 lg:col-start-2 lg:row-start-1 lg:rounded-b-none" aria-labelledby="decision-h">
                <h2 id="decision-h" className="text-section font-semibold tracking-tight">
                  {status.artifact ? "Your advertisement" : "Progress"}
                </h2>
                <HumanControls status={status} onChanged={onChanged} />
            </section>
            <div className="lg:col-start-1 lg:row-span-2 lg:row-start-1">
              <VideoFigure status={status} artifact={artifact} />
            </div>
            <div className="min-w-0 divide-y divide-line rounded-xl border border-line bg-panel lg:col-start-2 lg:row-start-2 lg:rounded-t-none lg:border-t-0">
              <section className="p-6 max-sm:p-4" aria-labelledby="campaign-h">
                <h2 id="campaign-h" className="mb-4 text-sub font-semibold">Campaign</h2>
                <KeyValue
                  items={[
                    ["Offer", facts?.discount ?? "—"],
                    ["Price", facts?.sale_price ? `${facts.sale_price} (was ${facts.original_price ?? "—"})` : "—"],
                    ["Dates", facts?.dates ?? "—"],
                    ["Call to action", facts?.cta ?? "—"],
                    ["Producer", status.partners?.producer?.handle ?? "Not chosen yet"],
                    ...(timings.length ? ([["Timings", timings.join(" · ")]] as [ReactNode, ReactNode][]) : []),
                    [
                      "Verification",
                      verdict ? (
                        <span key="v" className={verdict === "pass" ? "font-medium text-emerald-800" : verdict === "fail" ? "font-medium text-red-700" : "font-medium text-amber-800"}>
                          {verdict === "pass" ? "Passed" : verdict === "fail" ? "Failed" : "Inconclusive"}
                          {required.length > 0 && <span className="font-normal text-muted"> · {confirmed} of {required.length} facts found on screen</span>}
                        </span>
                      ) : (
                        "Not checked yet"
                      ),
                    ],
                  ]}
                />
                <div className="mt-4">
                  <ArtifactDetails status={status} artifact={artifact} />
                </div>
              </section>
              <section className="p-6 max-sm:p-4" aria-labelledby="recent-h">
                <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
                  <h2 id="recent-h" className="text-sub font-semibold">Latest decisions</h2>
                  <button className="min-h-11 text-body font-medium text-brand hover:underline" onClick={() => setTab("activity")}>
                    All activity
                  </button>
                </div>
                {recent.length ? (
                  <div className="-mx-4 divide-y divide-line">
                    {recent.map((e) => (
                      <EventRow key={e.id} e={e} />
                    ))}
                  </div>
                ) : (
                  <p className="text-body text-muted">No decisions recorded yet.</p>
                )}
              </section>
            </div>
          </div>
        )}
        {tab === "network" && (
          <div className="space-y-10">
            <section aria-label="Live agent network">
              <h2 className="sr-only">Live agent network</h2>
              <AgentNetwork events={stream.events} agents={agents} status={status} />
            </section>
            <section aria-label="Autonomous discovery">
              <h2 className="mb-1 text-section font-semibold tracking-tight">How partners were chosen</h2>
              <p className="mb-5 text-body text-muted">ATLAS ranks every registered agent by capability, reputation, verified success and workload. No partner is hardcoded.</p>
              <DiscoveryPanel events={stream.events} agents={agents} />
            </section>
          </div>
        )}
        {tab === "activity" && (
          <section aria-label="Live activity">
            <h2 className="sr-only">Live activity</h2>
            <EventFeed events={stream.events} />
          </section>
        )}
        {tab === "verification" && (
          <section aria-label="Verification evidence">
            <h2 className="sr-only">Verification evidence</h2>
            <EvidencePanel verification={verification} />
          </section>
        )}
        {tab === "replay" && (
          <section aria-label="Trust Replay">
            <h2 className="sr-only">Trust Replay</h2>
            <Replay events={stream.events} />
          </section>
        )}
      </div>

      <p className="mt-10 text-meta text-muted">
        Campaign ID <span className="font-mono">{status.campaign_id}</span> ·{" "}
        <Link to="/" className="underline">
          New campaign
        </Link>
      </p>
    </>
  );
}
