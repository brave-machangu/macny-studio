import { useRef } from "react";
import { urls } from "../api/client";
import type { Artifact, CampaignStatusSnapshot } from "../api/types";
import type { Tone } from "../lib/events";
import { formatBytes, formatMs, shortHash } from "../lib/format";
import { cx, KeyValue, Mono } from "./ui";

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

/** The portrait (or landscape) player with its status ribbon. */
export function VideoFigure({ status, artifact }: { status: CampaignStatusSnapshot; artifact: Artifact | null }) {
  const a = status.artifact;
  const playedOnce = useRef<string | null>(null);
  if (!a) {
    return (
      <div className="flex aspect-[9/16] w-[min(100%,320px)] flex-col items-center justify-center gap-3 rounded-xl border-2 border-dashed border-line-strong bg-panel px-6 text-center max-lg:mx-auto">
        <p className="text-sub font-semibold text-text">No video yet</p>
        <p className="text-body text-muted">Your advertisement appears here once the producer has rendered it.</p>
      </div>
    );
  }
  const r = ribbon(status);
  const portrait = artifact ? artifact.height > artifact.width : true;
  return (
    <figure className="w-fit max-w-full overflow-hidden rounded-xl bg-ink max-lg:mx-auto">
      {/* w-0 min-w-full: the ribbon wraps to the video's width instead of widening the figure. */}
      <p className={cx("w-0 min-w-full px-4 py-2 text-center text-label font-semibold", r.className)}>{r.text}</p>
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
            ? { height: "clamp(340px, calc(100vh - 380px), 640px)", aspectRatio: artifact ? `${artifact.width} / ${artifact.height}` : "9 / 16", maxWidth: "100%" }
            : { width: "min(640px, 100%)", aspectRatio: artifact ? `${artifact.width} / ${artifact.height}` : "16 / 9" }
        }
        aria-label={`Generated advertisement: ${r.text}`}
      />
    </figure>
  );
}

/** Exact file identity, kept behind a disclosure: approval is bound to this SHA-256. */
export function ArtifactDetails({ status, artifact }: { status: CampaignStatusSnapshot; artifact: Artifact | null }) {
  const a = status.artifact;
  if (!a) return null;
  return (
    <details>
      <summary className="flex min-h-11 cursor-pointer items-center text-body font-medium text-text">Technical details of the file</summary>
      <div className="mt-2">
        <KeyValue
          items={[
            ["Format", artifact ? `${artifact.width} × ${artifact.height} · ${artifact.duration_seconds.toFixed(1)} s · ${artifact.fps} fps` : "—"],
            ["Codec", artifact?.codec ?? "—"],
            ["Size", formatBytes(artifact?.size_bytes)],
            ["Template", a.template_id ?? "—"],
            ["Render time", formatMs(artifact?.render_ms)],
            ["Artifact ID", <Mono key="id">{a.id}</Mono>],
            ["SHA-256", <Mono key="sha" title={a.sha256}>{a.sha256}</Mono>],
          ]}
        />
        <p className="mt-3 text-meta text-muted">Approval is bound to this exact SHA-256 (fingerprint {shortHash(a.sha256, 12)}); a different file cannot be approved or released in its place.</p>
      </div>
    </details>
  );
}
