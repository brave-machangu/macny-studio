import { ArrowLeft } from "lucide-react";
import { Link, useParams } from "react-router-dom";
import { api } from "../api/client";
import { ReputationChart } from "../components/ReputationChart";
import { Badge, Empty, ErrorNotice, KeyValue, Loading, Mono, PageHeader, Section, Table } from "../components/ui";
import { formatDateTime, humanize, signed } from "../lib/format";
import { useAsync } from "../lib/hooks";

export default function AgentProfile() {
  const { ref = "" } = useParams();
  const agent = useAsync(() => api.agent(ref), [ref]);
  const history = useAsync(() => api.reputation(ref), [ref]);
  const reviews = useAsync(() => api.reviews(ref), [ref]);
  const rules = useAsync(() => api.rules(), []);

  if (agent.error) return <ErrorNotice error={agent.error} title={`Agent ${ref} could not be loaded`} />;
  if (!agent.data) return <Loading />;
  const a = agent.data;
  const ledger = history.data?.ledger ?? [];
  const verifiedWork = ledger.filter((l) => l.evidence_type === "verification");

  return (
    <>
      <Link to="/agents" className="mb-2 inline-flex min-h-11 items-center gap-1.5 text-body font-medium text-muted hover:text-text">
        <ArrowLeft className="size-3.5" aria-hidden /> AI Workforce
      </Link>
      <PageHeader
        title={
          <span className="flex flex-wrap items-center gap-3">
            {a.handle}
            <span className="font-normal text-muted">{a.display_name}</span>
            {a.is_test_agent && <Badge tone="warning">⚑ Test agent · excluded from normal discovery</Badge>}
            <Badge tone={a.status === "active" ? "success" : "warning"}>{a.status}</Badge>
          </span>
        }
        description={a.description}
      />
      <div className="grid grid-cols-1 gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        <Section title="Identity and permissions">
          <KeyValue
            items={[
              ["Role", humanize(a.role)],
              ["Owner", `${a.owner.name}${a.owner.is_synthetic && !/synthetic/i.test(a.owner.name) ? " (synthetic)" : ""}`],
              ["Availability", a.available ? "Available" : "Busy or unavailable"],
              ["Reputation", <strong key="r">{a.reputation.toFixed(1)}</strong>],
              ["Key fingerprint", <Mono key="k">{a.key_fingerprint}</Mono>],
              ["Registered", formatDateTime(a.created_at)],
            ]}
          />
          <p className="mb-2 mt-5 text-label font-semibold text-text">Capabilities</p>
          <div className="flex flex-wrap gap-1">
            {a.capabilities.map((c) => (
              <span key={c} className="rounded-md bg-stone-100 px-2 py-0.5 font-mono text-meta text-stone-700">
                {c}
              </span>
            ))}
          </div>
          <p className="mb-2 mt-5 text-label font-semibold text-text">Permissions (scopes)</p>
          <div className="flex flex-wrap gap-1">
            {a.permissions.map((p) => (
              <span key={p} className="rounded-md bg-emerald-50 px-2 py-0.5 font-mono text-meta text-emerald-800">
                {p}
              </span>
            ))}
          </div>
          <details className="mt-4">
            <summary className="flex min-h-11 cursor-pointer items-center text-body font-medium text-text">Public key (Ed25519)</summary>
            <p className="mt-1 break-all font-mono text-meta">{a.public_key}</p>
          </details>
        </Section>

        <Section title="Reputation history" description="Every point is a ledger row with evidence. Reviews never change scores.">
          {history.loading && !history.data && <Loading />}
          <ErrorNotice error={history.error} />
          {history.data && <ReputationChart start={history.data.neutral_start} ledger={ledger} />}
          <p className="mt-2 text-meta text-muted">Verified work recorded: {verifiedWork.length} verification-backed change{verifiedWork.length === 1 ? "" : "s"}.</p>
        </Section>
      </div>

      <Section className="mt-6" title="Reputation ledger" description="Append-only; each change links to the persisted evidence that justified it.">
        {ledger.length === 0 ? (
          <Empty title="No reputation changes yet">This agent is at the neutral starting score.</Empty>
        ) : (
          <Table caption="Reputation ledger">
            <thead>
              <tr>
                <th>When</th>
                <th>Rule</th>
                <th className="text-right">Change</th>
                <th>Score</th>
                <th>Evidence</th>
                <th>Explanation</th>
              </tr>
            </thead>
            <tbody>
              {ledger.map((l) => (
                <tr key={l.id}>
                  <td className="whitespace-nowrap text-muted">{formatDateTime(l.created_at)}</td>
                  <td className="font-mono text-meta">{l.rule_id}</td>
                  <td className={`text-right font-mono ${l.delta < 0 ? "text-red-700" : "text-emerald-800"}`}>{signed(l.delta)}</td>
                  <td className="whitespace-nowrap font-mono text-meta">
                    {l.previous_score} → {l.new_score}
                  </td>
                  <td>
                    <Mono>
                      {l.evidence_type}:{l.evidence_id.slice(0, 8)}
                    </Mono>
                    {l.campaign_id && (
                      <Link to={`/campaigns/${l.campaign_id}`} className="ml-2 text-meta text-brand hover:underline">
                        campaign
                      </Link>
                    )}
                  </td>
                  <td className="text-meta text-muted">{l.explanation}</td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </Section>

      <div className="mt-6 grid grid-cols-1 gap-6 xl:grid-cols-2">
        <Section title="Reviews received" description={reviews.data?.note ?? "Reviews are feedback only."}>
          {reviews.data && reviews.data.reviews.length === 0 && <Empty title="No reviews" />}
          {reviews.data && reviews.data.reviews.length > 0 && (
            <ul className="space-y-2 text-body">
              {reviews.data.reviews.map((r, i) => (
                <li key={r.id ?? i} className="rounded border border-line px-2 py-1.5">
                  <span className="font-medium">{r.reviewer_handle ?? r.source ?? "reviewer"}</span> · {r.rating ?? "?"}★ ·{" "}
                  <Badge tone={r.status === "accepted" ? "success" : "danger"}>{r.status ?? "—"}</Badge>
                  {r.reasons?.length ? <p className="text-meta text-muted">{r.reasons.join("; ")}</p> : null}
                </li>
              ))}
            </ul>
          )}
        </Section>
        <Section title="Reputation rules" description="Fixed, deterministic rules. The LLM never decides a score.">
          {rules.data && (
            <Table caption="Reputation rules">
              <thead>
                <tr>
                  <th>Rule</th>
                  <th className="text-right">Delta</th>
                  <th>Evidence</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(rules.data.rules).map(([id, r]) => (
                  <tr key={id}>
                    <td>
                      <span className="font-mono text-meta">{id}</span>
                      <p className="text-meta text-muted">{r.description}</p>
                    </td>
                    <td className="text-right font-mono">{signed(r.delta)}</td>
                    <td className="text-meta text-muted">{r.evidence_type}</td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
        </Section>
      </div>
    </>
  );
}
