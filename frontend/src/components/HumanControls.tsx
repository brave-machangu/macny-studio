import { CheckCircle2, Download, Square, XCircle } from "lucide-react";
import { useState } from "react";
import { api, ApiError, urls } from "../api/client";
import type { CampaignStatusSnapshot } from "../api/types";
import { shortHash } from "../lib/format";
import { Button, ErrorNotice, Mono, Notice } from "./ui";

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
          <p className="text-sm text-text">
            Approve the verified advertisement with fingerprint <Mono title={a.sha256}>{shortHash(a.sha256, 16)}</Mono>. The
            decision is bound to this artifact ID and SHA-256.
          </p>
          {needsReview && (
            <label className="flex items-start gap-2 text-sm text-amber-900">
              <input type="checkbox" checked={acknowledge} onChange={(e) => setAcknowledge(e.target.checked)} className="mt-0.5 accent-[var(--color-brand)]" />
              I have reviewed the inconclusive evidence and accept the uncertainty.
            </label>
          )}
          <div className="flex flex-wrap gap-2">
            <Button
              variant="primary"
              busy={busy === "approve"}
              disabled={needsReview && !acknowledge}
              icon={<CheckCircle2 className="size-4" aria-hidden />}
              onClick={() =>
                act("approve", async () => {
                  const r = await api.approve(status.campaign_id, { artifact_id: a.id, artifact_sha256: a.sha256, acknowledge_uncertainty: needsReview && acknowledge, note: "" });
                  return `Approved. Campaign is now ${r.campaign_status}.`;
                })
              }
            >
              Approve verified advertisement
            </Button>
            <Button variant="danger" onClick={() => setRejecting((v) => !v)} icon={<XCircle className="size-4" aria-hidden />} aria-expanded={rejecting}>
              Reject…
            </Button>
          </div>
          {rejecting && (
            <div className="space-y-2 rounded-md border border-line p-3">
              <label htmlFor="reject-reason" className="block text-xs font-medium">
                Reason (recorded in the ledger, at least 3 characters)
              </label>
              <textarea id="reject-reason" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} rows={2} className="w-full rounded-md border border-line-strong px-2 py-1.5 text-sm" />
              <Button
                variant="danger"
                busy={busy === "reject"}
                disabled={reason.trim().length < 3}
                onClick={() =>
                  act("reject", async () => {
                    const r = await api.reject(status.campaign_id, reason.trim(), a.id);
                    setRejecting(false);
                    return `Rejected. Campaign is now ${r.campaign_status}.`;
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
            ? "This artifact failed verification and cannot be approved."
            : "Approval becomes available only after SENTINEL verifies the video."}
        </Notice>
      )}

      {(status.release.eligible || status.release.released) && a && (
        <a
          href={status.release.url ?? urls.release(a.id)}
          download={`macny-${a.id.slice(0, 8)}.mp4`}
          className="inline-flex items-center gap-2 rounded-md bg-brand px-3 py-1.5 text-sm font-medium text-white hover:bg-brand-hover"
        >
          <Download className="size-4" aria-hidden /> Download approved advertisement
        </a>
      )}

      {can("cancel") && (
        <div className="border-t border-line pt-3">
          {!confirmStop ? (
            <Button variant="danger" onClick={() => setConfirmStop(true)} icon={<Square className="size-4" aria-hidden />}>
              Stop campaign
            </Button>
          ) : (
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm">Stop all outstanding work? Completed evidence is kept.</span>
              <Button
                variant="danger"
                busy={busy === "cancel"}
                onClick={() =>
                  act("cancel", async () => {
                    const r = await api.cancel(status.campaign_id, "stopped from the judge interface");
                    setConfirmStop(false);
                    return r.already_cancelled ? "Already cancelled; nothing changed." : `Cancelled (was ${r.previous_status}).`;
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

      {!approvable && !can("cancel") && !status.release.eligible && !a && <p className="text-sm text-muted">No human action is available in this state.</p>}
      {message && (
        <p role="status" className="text-sm text-emerald-800">
          {message}
        </p>
      )}
      <ErrorNotice error={error} title={stale ? "The campaign changed since this page loaded; it has been refreshed. Review and try again." : "Action refused"} />
    </div>
  );
}
