import { ArrowRight } from "lucide-react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { Agent } from "../api/types";
import { Badge, ErrorNotice, Loading, Notice, PageHeader, Section, Table } from "../components/ui";
import { humanize } from "../lib/format";
import { useAsync } from "../lib/hooks";

function AgentTable({ agents, caption }: { agents: Agent[]; caption: string }) {
  return (
    <Table caption={caption}>
      <thead>
        <tr>
          <th>Agent</th>
          <th>Role</th>
          <th>Owner</th>
          <th>Status</th>
          <th className="text-right">Reputation</th>
          <th>Capabilities</th>
          <th />
        </tr>
      </thead>
      <tbody>
        {agents.map((a) => (
          <tr key={a.id}>
            <td>
              <Link to={`/agents/${a.handle}`} className="text-sub font-semibold text-brand hover:underline">
                {a.handle}
              </Link>
              <p className="text-label text-muted">{a.display_name}</p>
              {a.is_test_agent && <p className="mt-1 text-label font-semibold text-amber-800">⚑ Test agent</p>}
            </td>
            <td className="text-muted">{humanize(a.role)}</td>
            <td className="text-muted">{a.owner.name}</td>
            <td>
              <Badge tone={a.status === "active" ? "neutral" : "warning"}>
                {a.status}
                {a.status === "active" && !a.available ? " · busy" : ""}
              </Badge>
            </td>
            <td className="text-right font-mono">{a.reputation.toFixed(1)}</td>
            <td>
              <div className="flex max-w-[22rem] flex-wrap gap-1">
                {a.capabilities.slice(0, 4).map((c) => (
                  <span key={c} className="rounded bg-stone-100 px-1.5 py-0.5 font-mono text-meta text-stone-700">
                    {c}
                  </span>
                ))}
                {a.capabilities.length > 4 && <span className="text-meta text-muted">+{a.capabilities.length - 4} more</span>}
              </div>
            </td>
            <td className="text-right">
              <Link to={`/agents/${a.handle}`} className="inline-flex min-h-11 items-center gap-1 px-2 font-medium text-brand hover:underline" aria-label={`Open ${a.handle} profile`}>
                Profile <ArrowRight className="size-4" aria-hidden />
              </Link>
            </td>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}

export default function Workforce() {
  const { data, error, loading } = useAsync(() => api.agents(true), []);
  const production = data?.filter((a) => !a.is_test_agent) ?? [];
  const synthetic = data?.filter((a) => a.is_test_agent) ?? [];
  return (
    <>
      <PageHeader
        title="AI Workforce"
        description="Independent agents with their own Ed25519 identities, owners, permissions and evidence-backed reputation. Scores start at 50 and change only through recorded evidence."
      />
      {loading && !data && <Loading />}
      <ErrorNotice error={error} />
      {data && (
        <div className="space-y-6">
          <Section title="Production agents" description="Eligible for normal discovery.">
            <AgentTable agents={production} caption="Production agents" />
          </Section>
          <Section title="Synthetic scenario agents" description="Adversarial or low-quality test agents. Excluded from normal discovery; used only in Trust Centre demonstrations.">
            <AgentTable agents={synthetic} caption="Synthetic scenario agents" />
          </Section>
          <Notice>Private keys never leave the backend. Only public keys and their fingerprints are shown.</Notice>
        </div>
      )}
    </>
  );
}
