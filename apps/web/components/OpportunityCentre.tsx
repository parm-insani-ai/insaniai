"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { useApi } from "@/lib/api";
import type { Category, Opportunity, Page, StageCount } from "@/lib/types";
import { Badge, Empty, ErrorNote, PageHeader, Pager, human, money } from "@/components/ui";

const LIMIT = 50;
const BOARD_STAGES = [
  "discovered", "matched", "pending_verification", "buyer_contacted", "supplier_interest_confirmed",
  "demand_verified", "buyer_authorization_obtained", "procurement_preparation",
];
const PER_COLUMN = 12;

const range = (o: { estimated_value_low: string | null; estimated_value_high: string | null }) =>
  o.estimated_value_low == null ? "Value not estimated" : `${money(o.estimated_value_low)} – ${money(o.estimated_value_high)}`;

function Column({ stage, count, filters }: { stage: string; count: number; filters: string }) {
  const { data } = useApi<Page<Opportunity>>(
    count ? `/v1/opportunities?stage=${stage}&limit=${PER_COLUMN}&order=value${filters}` : null,
  );
  return (
    <div className="w-64 shrink-0">
      <div className="mb-2 flex items-center justify-between text-xs font-semibold uppercase tracking-wide text-ink-faint">
        <span>{human(stage)}</span>
        <span className="rounded-full bg-white px-2 py-0.5 tabular-nums text-ink-soft">{count}</span>
      </div>
      <div className="space-y-2">
        {data?.items.map((o) => (
          <Link key={o.id} href={`/opportunities/${o.id}`} className="card block p-3 text-sm hover:border-brand">
            <div className="font-medium">{o.trade_name}{o.marketplace !== "trade" && <span className="ml-1 text-xs font-normal text-ink-faint">{o.marketplace}</span>}</div>
            <div className="text-xs text-ink-soft">{o.development_name}</div>
            <div className="mt-1 text-xs tabular-nums text-ink-faint">{range(o)}</div>
            {o.top_match_name && (
              <div className="mt-1 truncate text-xs text-brand-dark">
                Top: {o.top_match_name} ({Math.round(Number(o.top_match_score) * 100)})
              </div>
            )}
          </Link>
        ))}
        {count > PER_COLUMN && <div className="px-1 text-xs text-ink-faint">+ {count - PER_COLUMN} more, by value. Use the table to see all.</div>}
        {count === 0 && <div className="rounded-lg border border-dashed border-line p-3 text-xs text-ink-faint">None</div>}
      </div>
    </div>
  );
}

const MARKETPLACES: Record<string, { title: string; noun: string }> = {
  trade: { title: "Subcontracting", noun: "trade packages" },
  material: { title: "Materials", noun: "material supply packages" },
  equipment: { title: "Equipment", noun: "equipment hire needs" },
};

function Opportunities({ marketplace }: { marketplace?: string }) {
  const development = useSearchParams().get("development") ?? "";
  const [view, setView] = useState<"board" | "table">(development ? "table" : "board");
  const [trade, setTrade] = useState("");
  const [stage, setStage] = useState("");
  const [q, setQ] = useState("");
  const [offset, setOffset] = useState(0);
  const cats = useApi<Category[]>(`/v1/categories${marketplace ? `?category_type=${marketplace}` : ""}`);
  const filters = `${marketplace ? `&marketplace=${marketplace}` : ""}${trade ? `&trade=${trade}` : ""}${development ? `&development_id=${development}` : ""}${q ? `&q=${encodeURIComponent(q)}` : ""}`;
  useEffect(() => setOffset(0), [filters, stage]);
  const stages = useApi<StageCount[]>(`/v1/opportunity-stages?${[marketplace && `marketplace=${marketplace}`, trade && `trade=${trade}`].filter(Boolean).join("&")}`);
  const table = useApi<Page<Opportunity>>(
    view === "table" ? `/v1/opportunities?limit=${LIMIT}&offset=${offset}${stage ? `&stage=${stage}` : ""}${filters}` : null,
  );
  const counts = Object.fromEntries((stages.data ?? []).map((s) => [s.stage, s.count]));
  const total = (stages.data ?? []).reduce((n, s) => n + s.count, 0);
  const other = (stages.data ?? []).filter((s) => !BOARD_STAGES.includes(s.stage) && s.count > 0);

  return (
    <>
      <PageHeader
        title={marketplace ? MARKETPLACES[marketplace].title : "Opportunities"}
        sub={`Inferred ${marketplace ? MARKETPLACES[marketplace].noun : "packages across all three marketplaces"}, not tenders. Nothing here has been confirmed by a buyer unless its stage says so.`}
      >
        <input className="input w-44" placeholder="Search title" value={q} onChange={(e) => setQ(e.target.value)} />
        <select className="input w-44" value={trade} onChange={(e) => setTrade(e.target.value)} aria-label="Trade">
          <option value="">All categories</option>
          {cats.data?.map((c) => (
            <option key={c.id} value={c.slug}>{c.name}{marketplace ? "" : ` (${c.category_type})`}</option>
          ))}
        </select>
        <div className="flex">
          <button className={`btn rounded-r-none ${view === "board" ? "btn-primary" : ""}`} onClick={() => setView("board")}>Board</button>
          <button className={`btn rounded-l-none border-l-0 ${view === "table" ? "btn-primary" : ""}`} onClick={() => setView("table")}>Table</button>
        </div>
      </PageHeader>
      <ErrorNote message={stages.error ?? table.error} />
      {development && (
        <p className="mb-3 text-sm text-ink-soft">
          Showing one development. <Link href="/opportunities" className="text-brand underline">Show all</Link>
        </p>
      )}
      {stages.data && total === 0 && (
        <div className="card p-4 text-sm text-ink-soft">
          No opportunities yet. Open <Link href="/agents" className="text-brand underline">Agents</Link> and queue
          “market intelligence”. It works out which trade packages each large project will need and ranks
          companies for each.
        </div>
      )}

      {view === "board" && total > 0 && (
        <>
          <div className="flex gap-3 overflow-x-auto pb-4">
            {BOARD_STAGES.map((s) => <Column key={`${s}${filters}`} stage={s} count={counts[s] ?? 0} filters={filters} />)}
          </div>
          {other.length > 0 && (
            <p className="text-xs text-ink-faint">
              Other stages: {other.map((s) => `${human(s.stage)} (${s.count})`).join(", ")}. See the table.
            </p>
          )}
        </>
      )}

      {view === "table" && (
        <>
          <select className="input mb-3 w-56" value={stage} onChange={(e) => setStage(e.target.value)} aria-label="Stage">
            <option value="">All stages</option>
            {stages.data?.filter((s) => s.count > 0).map((s) => (
              <option key={s.stage} value={s.stage}>{human(s.stage)} ({s.count})</option>
            ))}
          </select>
          <div className="card overflow-x-auto">
            {table.loading && <Empty>Loading…</Empty>}
            {table.data?.items.length === 0 && <Empty>No opportunities match.</Empty>}
            {!!table.data?.items.length && (
              <table className="w-full">
                <thead className="border-b border-line">
                  <tr>
                    <th className="th">Trade package</th><th className="th">Project</th>
                    <th className="th text-right">Estimated package</th><th className="th">Stage</th><th className="th">Top-ranked company</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {table.data.items.map((o) => (
                    <tr key={o.id} className="hover:bg-paper">
                      <td className="td font-medium">
                        <Link href={`/opportunities/${o.id}`} className="text-brand-dark underline">{o.trade_name}</Link>
                        {o.marketplace !== "trade" && <span className="ml-1 text-xs font-normal text-ink-faint">{o.marketplace}</span>}
                      </td>
                      <td className="td text-ink-soft">{o.development_name}</td>
                      <td className="td whitespace-nowrap text-right tabular-nums">{range(o)}</td>
                      <td className="td"><Badge value={o.stage} tone="plain" /></td>
                      <td className="td text-ink-soft">
                        {o.top_match_name ? `${o.top_match_name} (${Math.round(Number(o.top_match_score) * 100)})` : "No known company"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {table.data && <Pager offset={offset} limit={LIMIT} total={table.data.total} onChange={setOffset} />}
          </div>
        </>
      )}
    </>
  );
}

/** The opportunity command centre; `marketplace` narrows it to one of the three. */
export function OpportunityCentre({ marketplace }: { marketplace?: "trade" | "material" | "equipment" }) {
  return (
    <Suspense fallback={<div className="text-sm text-ink-faint">Loading…</div>}>
      <Opportunities marketplace={marketplace} />
    </Suspense>
  );
}
