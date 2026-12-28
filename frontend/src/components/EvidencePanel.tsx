import { CheckCircle2, CircleAlert, XCircle } from "lucide-react";
import type { Verification } from "../api/types";
import { display, formatMs, humanize, shortHash } from "../lib/format";
import { Badge, Empty, KeyValue, Notice, Table } from "./ui";

const FACT_LABELS: Record<string, string> = {
  business: "Business",
  product: "Product",
  discount: "Discount",
  sale_price: "Sale price",
  original_price: "Original price",
  dates: "Dates",
  cta: "Call to action",
  location: "Location",
  website: "Website",
};

function verdictTone(v: string) {
  return v === "pass" ? ("success" as const) : v === "fail" ? ("danger" as const) : ("warning" as const);
}

function FactStatus({ status }: { status: string }) {
  if (status === "confirmed")
    return (
      <span className="inline-flex items-center gap-1 text-emerald-800">
        <CheckCircle2 className="size-4" aria-hidden /> Confirmed
      </span>
    );
  if (status === "missing")
    return (
      <span className="inline-flex items-center gap-1 text-red-700">
        <XCircle className="size-4" aria-hidden /> Missing
      </span>
    );
  return (
    <span className="inline-flex items-center gap-1 text-amber-800">
      <CircleAlert className="size-4" aria-hidden /> {humanize(status)}
    </span>
  );
}

function short(value: unknown): string {
  const s = display(value);
  return /^[0-9a-f]{40,}$/.test(s) ? shortHash(s, 16) : s;
}

export function EvidencePanel({ verification }: { verification: Verification | null }) {
  if (!verification) {
    return <Empty title="No verification yet">SENTINEL's evidence appears here after it inspects the submitted video.</Empty>;
  }
  const r = verification.record;
  const facts = r.facts;
  const sampling = r.sampling;
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start gap-4">
        <div className="min-w-0 flex-1">
          <div className="mb-2 flex flex-wrap items-center gap-3">
            <Badge tone={verdictTone(r.verdict)}>{r.verdict === "pass" ? "Passed" : r.verdict === "fail" ? "Failed" : "Inconclusive"}</Badge>
            <span className="text-label text-muted">Category: {humanize(r.category)}</span>
          </div>
          <p className="text-lead text-text">{r.explanation}</p>
          {r.reasons?.length > 0 && (
            <ul className="mt-2 list-inside list-disc text-body text-muted">
              {r.reasons.map((x) => (
                <li key={x}>{x}</li>
              ))}
            </ul>
          )}
        </div>
        <KeyValue
          items={[
            ["Lowest OCR confidence", verification.ocr_min_confidence !== null ? `${verification.ocr_min_confidence.toFixed(1)} / 100` : "—"],
            ["Frames inspected", sampling ? `${sampling.frames_inspected} of ${sampling.video_frames}` : "—"],
            ["Verification time", formatMs(verification.duration_ms)],
            ["Verifier", r.verifier?.handle ?? "SENTINEL"],
          ]}
        />
      </div>

      <Notice tone="warning">
        <strong>Sampled frames, not every frame.</strong>{" "}
        {sampling?.limitation ?? "Only sampled frames were inspected."} SENTINEL reads the actual pixels with Tesseract OCR and
        compares them with the locked brief; it never relies on the producer's own description.
      </Notice>

      <div>
        <h3 className="mb-3 text-sub font-semibold text-text">Commercial facts: brief vs what is on screen</h3>
        {facts ? (
          <Table caption="Required facts">
            <thead>
              <tr>
                <th>Fact</th>
                <th>Approved value</th>
                <th>Found on screen?</th>
                <th>OCR confidence</th>
                <th>Seen at (s)</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(facts.required).map(([k, f]) => (
                <tr key={k}>
                  <td className="whitespace-nowrap">
                    {FACT_LABELS[k] ?? humanize(k)}
                    {f.critical && <span className="ml-2 text-meta text-muted">critical</span>}
                  </td>
                  <td>{f.expected}</td>
                  <td>
                    <FactStatus status={f.status} />
                  </td>
                  <td className="font-mono text-meta">{f.confidence !== null ? f.confidence.toFixed(1) : "—"}</td>
                  <td className="font-mono text-meta">{f.frames.length ? f.frames.join(", ") : "—"}</td>
                </tr>
              ))}
            </tbody>
          </Table>
        ) : (
          <p className="text-body text-faint">No fact evidence recorded (verification stopped before OCR).</p>
        )}
      </div>

      {facts && (facts.contradictions.length > 0 || facts.partial_reads.length > 0) && <Contradictions facts={facts} />}

      <details className="rounded-lg border border-line">
        <summary className="flex min-h-12 cursor-pointer items-center px-4 text-body font-medium text-text">
          Technical evidence: OCR readings, sampling plan and integrity checks
        </summary>
        <div className="space-y-6 border-t border-line p-4">
      {facts && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
          <div>
            <h3 className="mb-3 text-sub font-semibold text-text">Values extracted by OCR</h3>
            <Table caption="Extracted values">
              <thead>
                <tr>
                  <th>Reading</th>
                  <th>Frames</th>
                  <th>Best confidence</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(facts.extracted).map(([k, v]) => (
                  <tr key={k}>
                    <td className="font-mono text-meta">{k}</td>
                    <td>{v.frames}</td>
                    <td className="font-mono text-meta">{v.max_confidence.toFixed(1)}</td>
                  </tr>
                ))}
              </tbody>
            </Table>
          </div>
          {facts.contradictions.length === 0 && facts.partial_reads.length === 0 && (
            <div>
              <h3 className="mb-3 text-sub font-semibold text-text">Contradictions</h3>
              <p className="text-body text-emerald-800">No value on screen contradicts the brief.</p>
            </div>
          )}
        </div>
      )}

      {sampling && (
        <div>
          <h3 className="mb-3 text-sub font-semibold text-text">Sampling plan</h3>
          <p className="mb-2 text-body text-muted">
            {sampling.frames_inspected} frames of {sampling.video_frames} were inspected. Source: {sampling.source}.
          </p>
          <div className="flex flex-wrap gap-1" aria-label="Sampled timestamps in seconds">
            {sampling.timestamps.map((t) => (
              <span key={t} className="rounded bg-stone-100 px-1.5 py-0.5 font-mono text-meta text-stone-700">
                {t}s
              </span>
            ))}
          </div>
        </div>
      )}

      <div>
        <h3 className="mb-3 text-sub font-semibold text-text">Integrity, identity and technical checks</h3>
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          {Object.entries(r.checks).map(([group, checks]) => (
            <div key={group}>
              <p className="mb-2 text-body font-semibold text-text">
                {humanize(group)}{" "}
                <span className="text-muted">
                  ({checks.filter((c) => c.ok).length}/{checks.length} ok)
                </span>
              </p>
              <ul className="space-y-1 text-label">
                {checks.map((c) => (
                  <li key={c.check} className="flex gap-1.5">
                    {c.ok ? <CheckCircle2 className="mt-1 size-4 shrink-0 text-emerald-700" aria-label="ok" /> : <XCircle className="mt-1 size-4 shrink-0 text-red-700" aria-label="failed" />}
                    <span className="min-w-0 break-words">
                      {humanize(c.check)} <span className="font-mono text-meta text-muted">{short(c.actual)}</span>
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      </div>
        </div>
      </details>
    </div>
  );
}

function Contradictions({ facts }: { facts: NonNullable<Verification["record"]["facts"]> }) {
  return (
    <div className="space-y-3">
            <h3 className="text-sub font-semibold text-text">Contradictions and partial reads</h3>
            {facts.contradictions.length === 0 ? (
              <p className="text-body text-emerald-800">No value on screen contradicts the brief.</p>
            ) : (
              <ul className="space-y-1 text-body">
                {facts.contradictions.map((c, i) => (
                  <li key={i} className={c.confirmed ? "text-red-800" : "text-amber-800"}>
                    {c.confirmed ? "Confirmed contradiction" : "Possible contradiction"}: shows <strong>{c.value}</strong> ({c.kind}),
                    approved {c.expected.join(", ") || "none"}
                    {c.max_confidence !== undefined && <span className="text-muted"> · confidence {c.max_confidence.toFixed(1)}</span>}
                  </li>
                ))}
              </ul>
            )}
            {facts.partial_reads.length > 0 && (
              <div className="text-body text-muted">
                {facts.partial_reads.map((p, i) => (
                  <p key={i}>
                    Partial read “{p.value}” is a fragment of the approved “{p.partial_of}” (OCR dropped a glyph); it is not treated
                    as a contradiction.
                  </p>
                ))}
              </div>
            )}
    </div>
  );
}
