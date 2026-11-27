"use client";

import Link from "next/link";
import { useApi } from "@/lib/api";
import type { AgentRun, Overview, Page } from "@/lib/types";
import { Badge, Empty, ErrorNote, PageHeader, human, when } from "@/components/ui";

function Stat({ label, value, href, tone }: { label: string; value: number; href: string; tone?: string }) {
  return (
    <Link href={href} className="card block p-4 hover:border-brand">
      <div className="label">{label}</div>
      <div className={`text-2xl font-semibold tabular-nums ${tone ?? ""}`}>{value}</div>
    </Link>
  );
}

export default function OverviewPage() {
  const { data: o, error } = useApi<Overview>("/v1/overview", 5000);
  const runs = useApi<Page<AgentRun>>("/v1/agent-runs?limit=8", 5000);

  return (
    <>
      <PageHeader title="Overview" sub="Halifax Regional Municipality" />
      <ErrorNote message={error} />
      {o && (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          <Stat label="Developments" value={o.developments} href="/developments" />
          <Stat label="Companies" value={o.companies} href="/companies" />
          <Stat label="Active participants" value={o.active_participants} href="/companies" />
          <Stat label="Opportunities" value={o.opportunities} href="/opportunities" />
          <Stat
            label="Pending approvals"
            value={o.pending_approvals}
            href="/approvals"
            tone={o.pending_approvals ? "text-warn" : ""}
          />
          <Stat
            label="Possible duplicates"
            value={o.pending_duplicates}
            href="/review"
            tone={o.pending_duplicates ? "text-warn" : ""}
          />
          <Stat label="Runs queued" value={o.agent_runs_queued} href="/agents" />
          <Stat
            label="Runs failed"
            value={o.agent_runs_failed}
            href="/agents"
            tone={o.agent_runs_failed ? "text-bad" : ""}
          />
        </div>
      )}
      {o && o.developments === 0 && o.companies === 0 && (
        <div className="card mt-5 p-4 text-sm text-ink-soft">
          Nothing discovered yet. Open <Link href="/agents" className="text-brand underline">Agents</Link> and
          run development discovery from Halifax building permits. Real companies are added by import on
          the Companies page. The agent worker must be running for queued runs to start.
        </div>
      )}

      <h2 className="mb-2 mt-8 text-sm font-semibold">Recent agent runs</h2>
      <div className="card overflow-x-auto">
        {runs.data?.items.length === 0 && <Empty>No agent runs yet.</Empty>}
        {!!runs.data?.items.length && (
          <table className="w-full">
            <tbody className="divide-y divide-line">
              {runs.data.items.map((r) => (
                <tr key={r.id}>
                  <td className="td font-medium">{human(r.agent)}</td>
                  <td className="td"><Badge value={r.status} /></td>
                  <td className="td text-ink-soft">{when(r.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </>
  );
}
