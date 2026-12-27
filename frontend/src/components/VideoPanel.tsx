import { useRef, type ReactNode } from "react";
import { urls } from "../api/client";
import type { Artifact, CampaignStatusSnapshot } from "../api/types";
import type { Tone } from "../lib/events";
import { formatBytes, formatMs, shortHash } from "../lib/format";
import { cx, Empty, KeyValue, Mono } from "./ui";

/** Artifact state as a human should read it. Never says "approved" unless a human approved. */
export function artifactState(status: CampaignStatusSnapshot): { label: string; tone: Tone } {
  const a = status.artifact;
  if (!a) return { label: "No artifact yet", tone: "neutral" };
  if (status.release.released) return { label: "Released", tone: "success" };
  switch (a.verification_status) {
    case "approved":
      return { label: "Human approved", tone: "success" };
    case "rejected_by_human":
      return { label: "Rejected by human", tone: "danger" };
    case "verified":
      return { label: "Verified · awaiting human approval", tone: "info" };
    case "needs_review":
      return { label: "Needs review (inconclusive)", tone: "warning" };
    case "failed":
      return { label: "Failed verification", tone: "danger" };
    default:
      return { label: "Pending verification", tone: "active" };
  }
}

/** Text on the ribbon over the player: preview versus approved deliverable, never ambiguous. */
function ribbon(status: CampaignStatusSnapshot): { text: string; className: string } {
  const a = status.artifact!;
  if (status.release.released || a.verification_status === "approved") return { text: "Approved deliverable", className: "bg-emerald-700 text-white" };
  switch (a.verification_status) {
    case "verified":
      return { text: "Verified preview · awaiting your approval", className: "bg-sky-700 text-white" };
    case "needs_review":
      return { text: "Preview · evidence inconclusive", className: "bg-amber-500 text-ink" };
    case "failed":
      return { text: "Preview · failed verification", className: "bg-red-700 text-white" };
    case "rejected_by_human":
      return { text: "Preview · rejected by human", className: "bg-stone-700 text-white" };
    default:
      return { text: "Preview · not yet verified", className: "bg-stone-700 text-white" };
  }
}

export function VideoPanel({ status, artifact, children }: { status: CampaignStatusSnapshot; artifact: Artifact | null; children?: ReactNode }) {
  const a = status.artifact;
  const playedOnce = useRef<string | null>(null);
  if (!a) {
    return (
      <Empty title="No video yet">
        The producer's MP4 appears here once it has been rendered, hashed and submitted. It stays labelled "not yet verified" until
        SENTINEL decides.
      </Empty>
    );
  }
  const r = ribbon(status);
  const portrait = artifact ? artifact.height > artifact.width : true;
  return (
    <div className="grid grid-cols-1 gap-6 md:grid-cols-[auto_minmax(0,1fr)]">
      <figure className="mx-auto w-fit overflow-hidden rounded-lg bg-ink">
        <p className={cx("px-3 py-1.5 text-center text-xs font-semibold uppercase tracking-wide", r.className)}>{r.text}</p>
        <video
          key={a.id}
          src={urls.preview(a.id)}
          controls
          playsInline
          preload="metadata"
          // Show a real frame instead of the black first frame; playback still starts at 0.
          onLoadedMetadata={(e) => {
            if (playedOnce.current !== a.id) e.currentTarget.currentTime = Math.min(1.5, e.currentTarget.duration / 4);
          }}
          onPlay={(e) => {
            if (playedOnce.current !== a.id) {
              playedOnce.current = a.id;
              e.currentTarget.currentTime = 0;
            }
          }}
          className="block bg-black object-contain"
          style={
            portrait
              ? { height: "clamp(320px, calc(100vh - 340px), 640px)", aspectRatio: artifact ? `${artifact.width} / ${artifact.height}` : "9 / 16", maxWidth: "100%" }
              : { width: "min(640px, 100%)", aspectRatio: artifact ? `${artifact.width} / ${artifact.height}` : "16 / 9" }
          }
          aria-label={`Generated advertisement: ${r.text}`}
        />
      </figure>
      <div className="min-w-0 space-y-5">
        <KeyValue
          items={[
            ["Producer", <strong key="p">{status.partners?.producer?.handle ?? "—"}</strong>],
            ["Format", artifact ? `${artifact.width} × ${artifact.height} · ${artifact.duration_seconds.toFixed(1)} s` : "—"],
            ["File", `${formatBytes(artifact?.size_bytes)} · fingerprint ${shortHash(a.sha256, 12)}`],
          ]}
        />
        {children}
        <details className="text-sm">
          <summary className="cursor-pointer text-xs font-medium text-muted">Technical details</summary>
          <div className="mt-2">
            <KeyValue
              items={[
                ["Template", a.template_id ?? "—"],
                ["Frame rate", artifact ? `${artifact.fps} fps` : "—"],
                ["Codec", artifact?.codec ?? "—"],
                ["Render time", formatMs(artifact?.render_ms)],
                ["Artifact ID", <Mono key="id">{a.id}</Mono>],
                ["SHA-256", <Mono key="sha" title={a.sha256}>{a.sha256}</Mono>],
              ]}
            />
            <p className="mt-2 text-xs text-muted">Approval is bound to this exact SHA-256; a different file cannot be approved or released in its place.</p>
          </div>
        </details>
      </div>
    </div>
  );
}
