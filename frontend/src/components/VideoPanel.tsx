import { urls } from "../api/client";
import type { Artifact, CampaignStatusSnapshot } from "../api/types";
import type { Tone } from "../lib/events";
import { formatBytes, formatMs } from "../lib/format";
import { Badge, Empty, KeyValue, Mono } from "./ui";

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

export function VideoPanel({ status, artifact }: { status: CampaignStatusSnapshot; artifact: Artifact | null }) {
  const a = status.artifact;
  if (!a) {
    return (
      <Empty title="No video yet">
        The producer's MP4 appears here once it has been rendered, hashed and submitted. It stays labelled "pending verification"
        until SENTINEL decides.
      </Empty>
    );
  }
  const state = artifactState(status);
  const portrait = artifact ? artifact.height > artifact.width : true;
  return (
    <div className="grid gap-5 md:grid-cols-[auto_minmax(0,1fr)]">
      <div className="flex justify-center rounded-md bg-ink p-2">
        <video
          key={a.id}
          src={urls.preview(a.id)}
          controls
          playsInline
          preload="metadata"
          className="block max-h-[560px] rounded bg-black object-contain"
          style={{
            aspectRatio: artifact ? `${artifact.width} / ${artifact.height}` : "9 / 16",
            width: portrait ? "min(315px, 100%)" : "min(560px, 100%)",
          }}
          aria-label="Generated advertisement preview"
        />
      </div>
      <div className="space-y-3">
        <Badge tone={state.tone}>{state.label}</Badge>
        {a.verification_status === "pending_verification" && (
          <p className="text-xs text-muted">This video has not been verified yet. Do not treat it as approved.</p>
        )}
        <KeyValue
          items={[
            ["Producer", status.partners?.producer?.handle ?? "—"],
            ["Template", a.template_id ?? "—"],
            ["Resolution", artifact ? `${artifact.width} × ${artifact.height}` : "—"],
            ["Duration", artifact ? `${artifact.duration_seconds.toFixed(1)} s at ${artifact.fps} fps` : "—"],
            ["Codec", artifact?.codec ?? "—"],
            ["File size", formatBytes(artifact?.size_bytes)],
            ["Render time", formatMs(artifact?.render_ms)],
            ["SHA-256", <Mono key="sha" title={a.sha256}>{a.sha256}</Mono>],
          ]}
        />
        <p className="text-[11px] text-faint">
          Approval is bound to this exact fingerprint; a different file cannot be approved or released in its place.
        </p>
      </div>
    </div>
  );
}
