import { CheckCircle2, Download, Square, XCircle } from "lucide-react";
import { useState } from "react";
import { api, ApiError, urls } from "../api/client";
import type { CampaignStatusSnapshot } from "../api/types";
import { Button, ErrorNotice, Notice } from "./ui";

const RESTING_DECISION = new Set(["verified", "needs_review", "approved", "released", "human_rejected", "cancelled"]);
const IDLE_TEXT: Record<string, string> = {
  human_rejected: "You rejected this advertisement. Create a new brief to try again.",
  cancelled: "This campaign was stopped. Its evidence is kept.",
};

const STALE_CODES = new Set(["artifact_mismatch", "illegal_transition", "not_verified", "integrity_failure", "wrong_campaign"]);

export function HumanControls({ status, onChanged }: { status: CampaignStatusSnapshot; onChanged: () => void }) {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [rejecting, setRejecting] = useState(false);
  const [confirmStop, setConfirmStop] = useState(false);
  const [acknowledge, setAcknowledge] = useState(false);

  const a = status.artifact;
  const can = (action: string) => status.next_actions.includes(action);
  const needsReview = status.status === "needs_review";
  // Stop is offered only while automated work can still be stopped: not once a decision is due or made.
  const stoppable = can("cancel") && !RESTING_DECISION.has(status.status);
  const approvable = Boolean(a) && can("approve") && (a!.verification_status === "verified" || a!.verification_status === "needs_review");

  async function act(name: string, fn: () => Promise<string>) {
    setBusy(name);
    setError(null);
    setMessage(null);
    try {
      setMessage(await fn());
    } catch (err) {
      setError(err);
    } finally {
      setBusy(null);
      onChanged();
    }
  }

  const stale = error instanceof ApiError && error.code !== null && STALE_CODES.has(error.code);
  return (
    <div className="space-y-4">
      {approvable && a && (
        <div className="space-y-3">
          <p className="text-body text-text">
            {needsReview ? "The checks were inconclusive. Review the evidence before you decide." : "Your advertisement passed every check. Approve it to make it available for download."}
          </p>
          {needsReview && (
            <label className="flex items-start gap-3 text-body text-amber-900">
              <input type="checkbox" checked={acknowledge} onChange={(e) => setAcknowledge(e.target.checked)} className="mt-1 size-4 accent-[var(--color-brand)]" />
              I have reviewed the inconclusive evidence and accept the uncertainty.
            </label>
          )}
          <div className="flex flex-wrap gap-3">
            <Button
              variant="primary"
              busy={busy === "approve"}
              disabled={needsReview && !acknowledge}
              icon={<CheckCircle2 className="size-4" aria-hidden />}
              onClick={() =>
                act("approve", async () => {
                  const r = await api.approve(status.campaign_id, { artifact_id: a.id, artifact_sha256: a.sha256, acknowledge_uncertainty: needsReview && acknowledge, note: "" });
                  return r.campaign_status === "approved" || r.campaign_status === "released" ? "Approved. Ready to download." : `Approved (${r.campaign_status}).`;
                })
              }
            >
              Approve advertisement
            </Button>
            <Button variant="danger" onClick={() => setRejecting((v) => !v)} icon={<XCircle className="size-4" aria-hidden />} aria-expanded={rejecting}>
              Reject
            </Button>
          </div>
          {rejecting && (
            <div className="space-y-3 rounded-lg border border-line p-4">
              <label htmlFor="reject-reason" className="block text-label font-medium">
                Why are you rejecting it? (at least 3 characters; kept on record)
              </label>
              <textarea id="reject-reason" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} rows={3} className="w-full rounded-lg border border-line-strong px-3.5 py-2.5 text-body" />
              <Button
                variant="danger"
                busy={busy === "reject"}
                disabled={reason.trim().length < 3}
                onClick={() =>
                  act("reject", async () => {
                    const r = await api.reject(status.campaign_id, reason.trim(), a.id);
                    setRejecting(false);
                    return r.campaign_status === "human_rejected" ? "Rejected. Your reason has been recorded." : `Rejected (${r.campaign_status}).`;
                  })
                }
              >
                Confirm rejection
              </Button>
            </div>
          )}
        </div>
      )}

      {a && !approvable && ["failed", "pending_verification"].includes(a.verification_status) && !status.release.eligible && (
        <Notice>
          {a.verification_status === "failed"
            ? "This video failed verification, so it cannot be approved."
            : "You can approve the video once SENTINEL has checked it."}
        </Notice>
      )}

      {(status.release.eligible || status.release.released) && a && (
        <a
          href={status.release.url ?? urls.release(a.id)}
          download={`macny-${a.id.slice(0, 8)}.mp4`}
          className="inline-flex min-h-12 items-center gap-2 rounded-lg bg-brand px-5 text-body font-semibold text-white hover:bg-brand-hover"
        >
          <Download className="size-5" aria-hidden /> Download video
        </a>
      )}

      {stoppable && (
        <div className={a || approvable ? "border-t border-line pt-4" : undefined}>
          {!confirmStop ? (
            <Button variant="danger" onClick={() => setConfirmStop(true)} icon={<Square className="size-4" aria-hidden />}>
              Stop campaign
            </Button>
          ) : (
            <div className="flex flex-wrap items-center gap-3">
              <span className="text-body">Stop all outstanding work? Completed evidence is kept.</span>
              <Button
                variant="danger"
                busy={busy === "cancel"}
                onClick={() =>
                  act("cancel", async () => {
                    const r = await api.cancel(status.campaign_id, "stopped from the judge interface");
                    setConfirmStop(false);
                    return r.already_cancelled ? "Already cancelled; nothing changed." : `Cancelled (was ${r.previous_status.replace(/_/g, " ")}).`;
                  })
                }
              >
                Yes, stop
              </Button>
              <Button variant="ghost" onClick={() => setConfirmStop(false)}>
                Keep running
              </Button>
            </div>
          )}
        </div>
      )}

      {!approvable && !stoppable && !status.release.eligible && !status.release.released && !message && <p className="text-body text-muted">{IDLE_TEXT[status.status] ?? "No action is needed from you right now."}</p>}
      {message && (
        <p role="status" className="text-body font-medium text-emerald-800">
          {message}
        </p>
      )}
      <ErrorNotice error={error} title={stale ? "The campaign changed since this page loaded; it has been refreshed. Review and try again." : "Action refused"} />
    </div>
  );
}
