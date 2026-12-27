import { Check, Play, Radio, RefreshCw, WifiOff } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "../api/client";
import type { Agent, Artifact, Campaign, CampaignStatusSnapshot, TimelineEvent, Verification } from "../api/types";
import { AgentNetwork } from "../components/AgentNetwork";
import { DiscoveryPanel } from "../components/DiscoveryPanel";
import { EventFeed } from "../components/EventFeed";
import { EvidencePanel } from "../components/EvidencePanel";
import { HumanControls } from "../components/HumanControls";
import { Replay } from "../components/Replay";
import { Badge, Button, cx, ErrorNotice, Loading, Notice, PageHeader, Section } from "../components/ui";
import { VideoPanel } from "../components/VideoPanel";
import { latestProgress, reachedPosition, STAGE_STEPS, stagePosition, stageSummary } from "../lib/events";
import { formatElapsed, formatMs } from "../lib/format";
import { useNow } from "../lib/hooks";
import { useCampaignStream, type StreamState } from "../lib/useCampaignStream";

function StreamIndicator({ state, attempt, onRetry }: { state: StreamState; attempt: number; onRetry: () => void }) {
  if (state === "live")
    return (
      <span className="inline-flex items-center gap-1.5 text-xs text-emerald-800">
        <Radio className="size-3.5" aria-hidden /> Live stream connected
      </span>
    );
  if (state === "idle") return <span className="text-xs text-muted">Stream idle: no automated work pending</span>;
  if (state === "loading") return <span className="text-xs text-muted">Loading history…</span>;
  return (
    <span className="inline-flex items-center gap-2 text-xs text-amber-900">
      <WifiOff className="size-3.5" aria-hidden /> Connection lost; reconnecting (attempt {attempt}). Showing the last status snapshot.
      <button className="underline" onClick={onRetry}>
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
                "flex items-center gap-1 rounded-full px-2 py-0.5 text-xs",
                done && "bg-emerald-50 text-emerald-800",
                current && (branch ? "bg-amber-50 text-amber-900 ring-1 ring-amber-300" : "bg-sky-50 text-sky-800 ring-1 ring-sky-200"),
                !done && !current && "text-faint",
              )}
            >
              {done && <Check className="size-3" aria-hidden />}
              {s.label}
            </span>
            {(i < STAGE_STEPS.length - 1 || terminal) && <span className="h-px w-3 bg-line-strong" aria-hidden />}
          </li>
        );
      })}
      {terminal && (
        <li className="rounded-full bg-stone-800 px-2 py-0.5 text-xs font-medium text-white">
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

export default function CampaignWorkspace() {
  const { id = "" } = useParams();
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

  return (
    <>
      <PageHeader
        title={
          <span className="flex flex-wrap items-center gap-3">
            {status.business}
            {facts?.product && <span className="font-normal text-muted">· {facts.product}</span>}
            <Badge tone={summary.tone} dot={summary.tone === "active"}>
              {summary.label}
            </Badge>
          </span>
        }
        description={summary.detail}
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
      <div className="mb-6 space-y-3 rounded-lg border border-line bg-panel px-4 py-3">
        <Stepper stage={status.stage} status={status.status} events={stream.events} />
        <div className="flex flex-wrap items-center gap-x-6 gap-y-1 text-xs text-muted">
          <span>
            Elapsed:{" "}
            <Elapsed from={ex?.started_at} to={ex?.automation_finished_at ?? stream.events[stream.events.length - 1]?.timestamp ?? null} active={active} />
            {ex?.automation_finished_at && <span> (automated work finished)</span>}
          </span>
          {progress && active && (
            <span aria-live="polite">
              Progress: <strong className="text-text">{progress.done} of {progress.total}</strong> {progress.unit} checked
            </span>
          )}
          {status.status === "rendering" && <span>Rendering: FFmpeg reports no percentage, so none is shown.</span>}
          {m?.planning_llm_ms !== undefined && <span>LLM planning {formatMs(m.planning_llm_ms)} ({m.strategy_source})</span>}
          {m?.render_ms?.length ? <span>Render {m.render_ms.map((x) => formatMs(x)).join(" + ")}</span> : null}
          {m?.verification_ms?.length ? <span>Verification {m.verification_ms.map((x) => formatMs(x)).join(" + ")}</span> : null}
          <span className="ml-auto">
            <StreamIndicator state={stream.state} attempt={stream.attempt} onRetry={resync} />
          </span>
        </div>
        {!status.artifact && (status.next_actions.includes("cancel") || status.status === "cancelled") && <HumanControls status={status} onChanged={onChanged} />}
        {ex?.error && <ErrorNotice error={new Error(ex.error)} title="Execution error" />}
        {ex?.scenario && <Notice tone="warning">Controlled scenario run: {ex.scenario}</Notice>}
      </div>

      {status.artifact && (
        <Section className="mb-6" title="Advertisement" description="The actual MP4 produced for this campaign, and your decision on it.">
          <VideoPanel status={status} artifact={artifact}>
            <HumanControls status={status} onChanged={onChanged} />
          </VideoPanel>
        </Section>
      )}

      <Section title="Live agent network" description="Who is doing what. Built only from discovery and timeline events; solid arrows are messages that were actually sent.">
        <AgentNetwork events={stream.events} agents={agents} status={status} />
      </Section>

      <div className="mt-6 grid grid-cols-1 gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        <Section title="Live activity" description="Every event comes from the hash-linked ledger, streamed over SSE.">
          <EventFeed events={stream.events} />
        </Section>
        <Section title="Autonomous discovery" description="How ATLAS chose its partners. No partner is hardcoded.">
          <DiscoveryPanel events={stream.events} agents={agents} />
        </Section>
      </div>

      <Section className="mt-6" title="Verification evidence" description="SENTINEL's independent inspection of the actual file, in plain terms.">
        <EvidencePanel verification={verification} />
      </Section>

      <Section className="mt-6" title="Trust Replay" description="Step through every persisted decision of this campaign.">
        <Replay events={stream.events} />
      </Section>

      <p className="mt-6 text-xs text-faint">
        Campaign ID <span className="font-mono">{status.campaign_id}</span> ·{" "}
        <Link to="/" className="underline">
          New campaign
        </Link>
      </p>
    </>
  );
}
