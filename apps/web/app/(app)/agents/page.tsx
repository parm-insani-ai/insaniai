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
  if ("actions_waiting" in o) {
    const failed = Object.entries((o.steps_failed ?? {}) as Record<string, string>).map(([k, v]) => `${k}: ${v}`);
    return `${o.new_projects} new projects, ${o.new_companies} new companies, ${o.duplicates_merged} duplicates merged, ` +
      `${o.opportunities_created} new opportunities, ${o.opportunities_ranked} ranked, ${o.companies_researched} researched ` +
      `($${Number(o.research_dollars).toFixed(2)}). ${o.actions_waiting} action(s) on Today. Nobody was contacted.` +
      `${failed.length ? ` Problems: ${failed.join("; ")}` : ""}`;
  }
  if ("shortlisted" in o) return `${o.bids} bid(s) compared. ${o.summary}`;
  if ("companies_considered" in o) {
    const reasons = Object.entries((o.skipped_reasons ?? {}) as Record<string, string>).map(([c, r]) => `${c}: ${r}`);
    return `${o.drafted} draft(s) waiting in Approvals, ${o.skipped} skipped${reasons.length ? ` (${reasons.join("; ")})` : ""}. Nothing sent.`;
  }
  if ("opportunities_created" in o)
    return `${o.developments} developments considered, ${o.opportunities_created} opportunities created` +
      `${o.already_existed ? `, ${o.already_existed} already existed` : ""}` +
      `${o.skipped_unknown_type ? `, ${o.skipped_unknown_type} skipped (type unknown)` : ""}; ` +
      `${o.skipped_implausible_value ? `${o.skipped_implausible_value} skipped because the declared value looks like a typo; ` : ""}` +
      `${o.matched} ranked, ${o.without_candidates} with no known company. All inferred, none is a tender.`;
  if ("matches_stored" in o)
    return `${o.matched} of ${o.opportunities} opportunities ranked, ${o.without_candidates} with no known company`;
  if ("researched" in o)
    return `researched ${o.researched} of ${o.selected}, no confident match ${o.no_match}, errors ${o.errors}; ` +
      `${o.facts_stored} facts stored, ${o.facts_dropped} rejected by checks; about $${Number(o.estimated_dollars).toFixed(2)}` +
      `${o.model ? ` on ${o.model}` : ""}${o.stopped_early ? `. Stopped early: ${o.stopped_early}` : ""}` +
      `${Array.isArray(o.error_samples) && o.error_samples.length ? `. First error: ${o.error_samples[0]}` : ""}`;
  return "";
}

export default function AgentsPage() {
  const agents = useApi<AgentInfo[]>("/v1/agents", 3000);
  const runs = useApi<Page<AgentRun>>("/v1/agent-runs?limit=25", 3000);
  const overview = useApi<Overview>("/v1/overview", 3000);
  const [error, setError] = useState<string | null>(null);
  const [source, setSource] = useState("hrm_all");
  const [bizSource, setBizSource] = useState("ns_tenders");
  const [batch, setBatch] = useState("10");
  const [spend, setSpend] = useState("2");
  const [oppMinValue, setOppMinValue] = useState("10000000");
  const [markets, setMarkets] = useState<string[]>(["trade"]);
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

      <div className="grid gap-3 md:grid-cols-2">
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
                  <option value="ns_supply">NS material and equipment suppliers (live)</option>
                  <option value="mock">Mock data</option>
                </select>
                <span className="mt-1 block text-xs text-ink-faint">
                  Covers firms that won public construction work in the last 5 years. Firms that only do private
                  work are not in it; add those with Import on the Companies page.
                </span>
              </label>
            )}
            {a.name === "business_development" && (
              <p className="mt-3 text-xs text-ink-faint">
                Start this from an opportunity’s page (“Draft outreach to top 3”); it needs to know which one.
              </p>
            )}
            {a.name === "bid_evaluation" && (
              <p className="mt-3 text-xs text-ink-faint">Start this from a closed request on the Procurement page.</p>
            )}
            {a.name === "market_intelligence" && (
              <div className="mt-3">
                <label className="label" htmlFor="opp-min-value">Projects worth at least ($)</label>
                <input
                  id="opp-min-value"
                  className="input"
                  inputMode="numeric"
                  value={oppMinValue}
                  onChange={(e) => setOppMinValue(e.target.value.replace(/[^0-9]/g, ""))}
                />
                <span className="mt-1 block text-xs text-ink-faint">Projects of 50+ units are included too.</span>
                <span className="mt-2 flex flex-wrap gap-3 text-sm">
                  {[["trade", "Subcontract trades"], ["material", "Materials"], ["equipment", "Equipment hire"]].map(([k, label]) => (
                    <label key={k} className="flex items-center gap-1">
                      <input
                        type="checkbox"
                        checked={markets.includes(k)}
                        onChange={(e) => setMarkets(e.target.checked ? [...markets, k] : markets.filter((m) => m !== k))}
                      />
                      {label}
                    </label>
                  ))}
                </span>
                <span className="mt-1 block text-xs text-ink-faint">
                  Per project: about 17 trade, 9 material and 8 equipment opportunities.
                </span>
              </div>
            )}
            {a.name === "research_companies" && (
              <div className="mt-3">
                <label className="block">
                  <span className="label">Companies this run</span>
                  <input
                    className="input"
                    inputMode="numeric"
                    value={batch}
                    onChange={(e) => setBatch(e.target.value.replace(/[^0-9]/g, "").slice(0, 3))}
                  />
                </label>
                <label className="mt-2 block">
                  <span className="label">Spend up to ($)</span>
                  <input className="input" inputMode="decimal" value={spend} onChange={(e) => setSpend(e.target.value.replace(/[^0-9.]/g, "").slice(0, 6))} />
                </label>
                <p className="mt-1 text-xs text-ink-faint">
                  Takes companies not yet researched, most public awards first, at about $0.40 each. The run stops
                  before it would pass this amount (the server allows up to $25 per run).{" "}
                  {overview.data?.companies_researched ?? 0} researched so far.
                </p>
                {overview.data && !overview.data.research_configured && (
                  <p className="mt-1 text-xs text-bad">
                    No AI key on the server. Add ANTHROPIC_API_KEY to apps/api/.env and restart the backend and
                    worker, or runs will fail.
                  </p>
                )}
              </div>
            )}
            <button
              className="btn mt-3"
              disabled={a.name === "business_development" || a.name === "bid_evaluation"}
              onClick={() =>
                act("/v1/agent-runs", {
                  agent: a.name,
                  inputs:
                    a.name === "discovery_dev"
                      ? { source, min_value: Number(minValue) || 0 }
                      : a.name === "discovery_biz"
                        ? { source: bizSource }
                        : a.name === "market_intelligence"
                          ? { min_value: Number(oppMinValue) || 0, marketplaces: markets.length ? markets : ["trade"] }
                          : a.name === "research_companies"
                          ? { limit: Math.min(100, Math.max(1, Number(batch) || 10)), max_dollars: Math.max(0.5, Number(spend) || 2) }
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
