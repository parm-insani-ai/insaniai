"use client";

import Link from "next/link";
import { useState } from "react";
import { post, useApi } from "@/lib/api";
import { Empty, ErrorNote, PageHeader } from "@/components/ui";

type Action = { priority: number; kind: string; title: string; why: string; href: string; count: number; company_ids?: string[] };
type Today = {
  actions: Action[];
  autopilot: { enabled: boolean; research_dollars_per_day: number; min_project_value: number };
  links_work_for_outsiders: boolean;
};

const GROUPS: [number[], string][] = [
  [[1, 2], "Needs you now"],
  [[3, 4], "Keep things moving"],
  [[5, 6], "Grow both sides"],
  [[7], "Housekeeping"],
];

export default function TodayPage() {
  const { data, error, loading, reload } = useApi<Today>("/v1/today", 20000);
  const [note, setNote] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [spend, setSpend] = useState("4");

  async function queue(agent: string, inputs: unknown, message: string) {
    try {
      await post("/v1/agent-runs", { agent, inputs });
      setActionError(null);
      setNote(message);
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "Request failed");
    }
    await reload();
  }

  return (
    <>
      <PageHeader title="Today" sub="What to do next, most valuable first. The list rebuilds itself from the current state." >
        <button className="btn btn-primary" onClick={() => queue("autopilot", {}, "Autopilot queued. It refreshes projects and companies, ranks, and reports back here. See Agents for progress.")}>
          Run autopilot now
        </button>
      </PageHeader>
      <ErrorNote message={error ?? actionError} />
      {note && <div role="status" className="mb-4 rounded-md bg-brand-tint px-3 py-2 text-sm text-brand-dark">{note}</div>}

      {data && (
        <div className="card mb-5 flex flex-wrap items-center justify-between gap-2 p-4 text-sm">
          <span>
            Daily autopilot is <strong>{data.autopilot.enabled ? "on" : "off"}</strong>
            {data.autopilot.enabled && ` · research budget $${data.autopilot.research_dollars_per_day}/day · projects of $${Number(data.autopilot.min_project_value).toLocaleString()}+`}.
            It contacts nobody.
          </span>
          <Link href="/settings" className="text-brand underline">Change in Settings</Link>
        </div>
      )}
      {data && !data.links_work_for_outsiders && (
        <div className="mb-5 rounded-md border border-warn/30 bg-warn-tint px-3 py-2 text-sm text-warn">
          Company pages and project briefs open only on this computer for now. Outside parties can use them once Mardana is
          hosted at a public address.
        </div>
      )}

      {loading && <div className="card"><Empty>Loading…</Empty></div>}
      {data?.actions.length === 0 && (
        <div className="card"><Empty>Nothing is waiting. Run the autopilot to look for new projects and companies.</Empty></div>
      )}
      {GROUPS.map(([priorities, label]) => {
        const items = data?.actions.filter((a) => priorities.includes(a.priority)) ?? [];
        if (!items.length) return null;
        return (
          <section key={label} className="mb-6">
            <h2 className="mb-2 text-sm font-semibold">{label}</h2>
            <div className="card divide-y divide-line">
              {items.map((a, i) => (
                <div key={`${a.kind}${i}`} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
                  <div className="min-w-0">
                    <div className="font-medium">{a.title}</div>
                    <div className="text-sm text-ink-soft">{a.why}</div>
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    {a.kind === "research" && (
                      <>
                        <span className="text-xs text-ink-faint">up to $</span>
                        <input className="input w-16" inputMode="decimal" aria-label="Research budget" value={spend}
                          onChange={(e) => setSpend(e.target.value.replace(/[^0-9.]/g, "").slice(0, 5))} />
                        <button className="btn" onClick={() => queue("research_companies", { company_ids: a.company_ids, max_dollars: Math.max(0.5, Number(spend) || 4) },
                          "Research queued (about $0.40 per company). Results appear on each company.")}>
                          Research them
                        </button>
                      </>
                    )}
                    {a.kind !== "research" && <Link href={a.href} className="btn">Open</Link>}
                  </div>
                </div>
              ))}
            </div>
          </section>
        );
      })}
    </>
  );
}
