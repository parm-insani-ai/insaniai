"use client";

import { useState } from "react";
import { post, useApi } from "@/lib/api";
import type { AgentInfo, AgentRun, Overview, Page } from "@/lib/types";
import { Badge, Empty, ErrorNote, PageHeader, human, when } from "@/components/ui";

function summary(r: AgentRun) {
  if (r.error_message) return r.error_message;
  const o = r.outputs_json;
  if ("created" in o)
    return `fetched ${o.fetched}, created ${o.created}, updated ${o.updated}, rejected ${o.rejected}` +
      `${o.skipped ? `, skipped ${o.skipped} (${String(o.skipped_reason).toLowerCase()})` : ""}` +
      `${o.duplicates_flagged ? `, ${o.duplicates_flagged} possible duplicates` : ""} (source: ${String(o.data_source).replace(/_/g, " ")})`;
  if (o.awaiting_approval) return "Waiting for an operator decision in Approvals";
  return "";
}

export default function AgentsPage() {
  const agents = useApi<AgentInfo[]>("/v1/agents", 3000);
  const runs = useApi<Page<AgentRun>>("/v1/agent-runs?limit=25", 3000);
  const overview = useApi<Overview>("/v1/overview", 3000);
  const [error, setError] = useState<string | null>(null);
  const [source, setSource] = useState("hrm_all");
  const [bizSource, setBizSource] = useState("ns_tenders");
  const [minValue, setMinValue] = useState("1000000");

  async function act(path: string, body: unknown = {}) {
    try {
      await post(path, body);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Request failed");
    }
    await Promise.all([agents.reload(), runs.reload(), overview.reload()]);
  }

  const paused = overview.data?.agents_paused;
  return (
    <>
      <PageHeader title="Agents" sub="Runs are queued here and executed by the agent worker process.">
        {paused ? (
          <button className="btn btn-primary" onClick={() => act("/v1/agents/resume")}>Resume agents</button>
        ) : (
          <button className="btn btn-danger" onClick={() => act("/v1/agents/pause")}>Emergency stop</button>
        )}
      </PageHeader>
      <ErrorNote message={error ?? agents.error} />

      <div className="grid gap-3 md:grid-cols-3">
        {agents.data?.map((a) => (
          <div key={a.name} className="card flex flex-col p-4">
            <div className="flex items-center justify-between gap-2">
              <div className="font-semibold">{human(a.name)}</div>
              {a.last_status && <Badge value={a.last_status} />}
            </div>
            <p className="mt-1 flex-1 text-sm text-ink-soft">{a.description}</p>
            <div className="mt-2 text-xs text-ink-faint">Tools: {a.tools.join(", ") || "none"}</div>
            <div className="mt-1 text-xs text-ink-faint">
              {a.queued} queued · {a.running} running · last {when(a.last_run_at)}
            </div>
            {a.name === "discovery_dev" && (
              <div className="mt-3 grid grid-cols-2 gap-2">
                <label className="block">
                  <span className="label">Source</span>
                  <select className="input" value={source} onChange={(e) => setSource(e.target.value)}>
                    <option value="hrm_all">All Halifax sources (live)</option>
                    <option value="hrm_permits">Building permits (live)</option>
                    <option value="hrm_planning">Planning applications (live)</option>
                    <option value="hrm_subdivisions">Subdivisions (live)</option>
                    <option value="hrm_land_use">Land use approvals (live)</option>
                    <option value="mock">Mock data</option>
                  </select>
                </label>
                <label className="block">
                  <span className="label">Min permit value ($)</span>
                  <input
                    className="input"
                    inputMode="numeric"
                    disabled={source !== "hrm_permits" && source !== "hrm_all"}
                    value={minValue}
                    onChange={(e) => setMinValue(e.target.value.replace(/[^0-9]/g, ""))}
                  />
                </label>
              </div>
            )}
            {a.name === "discovery_biz" && (
              <label className="mt-3 block">
                <span className="label">Source</span>
                <select className="input" value={bizSource} onChange={(e) => setBizSource(e.target.value)}>
                  <option value="ns_tenders">NS public construction tender winners (live)</option>
                  <option value="mock">Mock data</option>
                </select>
                <span className="mt-1 block text-xs text-ink-faint">
                  Covers firms that won public construction work in the last 5 years. Firms that only do private
                  work are not in it; add those with Import on the Companies page.
                </span>
              </label>
            )}
            <button
              className="btn mt-3"
              onClick={() =>
                act("/v1/agent-runs", {
                  agent: a.name,
                  inputs:
                    a.name === "discovery_dev"
                      ? { source, min_value: Number(minValue) || 0 }
                      : a.name === "discovery_biz"
                        ? { source: bizSource }
                        : {},
                })
              }
            >
              Queue run
            </button>
          </div>
        ))}
      </div>

      <h2 className="mb-2 mt-8 text-sm font-semibold">Run history</h2>
      <div className="card overflow-x-auto">
        {runs.data?.items.length === 0 && <Empty>No runs yet.</Empty>}
        {!!runs.data?.items.length && (
          <table className="w-full">
            <thead className="border-b border-line">
              <tr>
                <th className="th">Agent</th><th className="th">Status</th><th className="th">Attempts</th>
                <th className="th">Queued</th><th className="th">Result</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {runs.data.items.map((r) => (
                <tr key={r.id}>
                  <td className="td font-medium">{human(r.agent)}</td>
                  <td className="td"><Badge value={r.status} /></td>
                  <td className="td tabular-nums">{r.attempts}</td>
                  <td className="td whitespace-nowrap text-ink-soft">{when(r.created_at)}</td>
                  <td className={`td ${r.error_message ? "text-bad" : "text-ink-soft"}`}>{summary(r)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </>
  );
}
