import { ArrowRight } from "lucide-react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { Agent } from "../api/types";
import { Badge, ErrorNotice, Loading, Mono, Notice, PageHeader, Section, Table } from "../components/ui";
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
          <th>Identity fingerprint</th>
          <th />
        </tr>
      </thead>
      <tbody>
        {agents.map((a) => (
          <tr key={a.id}>
            <td>
              <Link to={`/agents/${a.handle}`} className="font-medium hover:underline">
                {a.handle}
              </Link>
              <p className="text-xs text-muted">{a.display_name}</p>
            </td>
            <td className="text-muted">{humanize(a.role)}</td>
            <td className="text-muted">{a.owner.name}</td>
            <td>
              <Badge tone={a.status === "active" ? (a.available ? "success" : "neutral") : "warning"}>
                {a.status}
                {a.status === "active" && !a.available ? " · busy" : ""}
              </Badge>
            </td>
            <td className="text-right font-mono">{a.reputation.toFixed(1)}</td>
            <td>
              <Mono>{a.key_fingerprint}</Mono>
            </td>
            <td className="text-right">
              <Link to={`/agents/${a.handle}`} className="inline-flex items-center gap-1 text-brand hover:underline" aria-label={`Open ${a.handle} profile`}>
                Profile <ArrowRight className="size-3.5" aria-hidden />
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
