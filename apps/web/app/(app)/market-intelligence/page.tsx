"use client";

import Link from "next/link";
import { useApi } from "@/lib/api";
import { Empty, ErrorNote, PageHeader, money } from "@/components/ui";

type TradeMarket = {
  marketplace: string;
  trade_slug: string;
  trade_name: string;
  opportunities: number;
  estimated_value_low: string;
  estimated_value_high: string;
  companies: number;
  companies_researched: number;
};

export default function MarketIntelligencePage() {
  const { data, error, loading } = useApi<TradeMarket[]>("/v1/market/trades");
  const any = data?.some((r) => r.opportunities > 0);
  return (
    <>
      <PageHeader
        title="Market intelligence"
        sub="Inferred demand against known supply, by category in each marketplace. Where many packages meet few known companies, the company list is the gap."
      />
      <ErrorNote message={error} />
      <div className="card overflow-x-auto">
        {loading && <Empty>Loading…</Empty>}
        {data && !any && (
          <Empty>
            No opportunities yet. Queue “market intelligence” on the <Link href="/agents" className="text-brand underline">Agents</Link> page.
          </Empty>
        )}
        {data && any && (
          <table className="w-full">
            <thead className="border-b border-line">
              <tr>
                <th className="th">Category</th><th className="th">Marketplace</th><th className="th text-right">Open packages</th>
                <th className="th text-right">Estimated total (inferred)</th>
                <th className="th text-right">Known companies</th><th className="th text-right">Researched</th>
                <th className="th text-right">Packages per company</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {data.filter((r) => r.opportunities > 0 || r.companies > 0).map((r) => (
                <tr key={`${r.marketplace}:${r.trade_slug}`}>
                  <td className="td font-medium">
                    <Link href="/opportunities" className="text-brand-dark underline">{r.trade_name}</Link>
                  </td>
                  <td className="td text-ink-soft">{{ trade: "Subcontracting", material: "Materials", equipment: "Equipment" }[r.marketplace] ?? r.marketplace}</td>
                  <td className="td text-right tabular-nums">{r.opportunities}</td>
                  <td className="td whitespace-nowrap text-right tabular-nums">
                    {Number(r.estimated_value_high) ? `${money(r.estimated_value_low)} – ${money(r.estimated_value_high)}` : "Not estimated"}
                  </td>
                  <td className={`td text-right tabular-nums ${r.opportunities && !r.companies ? "font-semibold text-bad" : ""}`}>{r.companies}</td>
                  <td className="td text-right tabular-nums">{r.companies_researched}</td>
                  <td className="td text-right tabular-nums">
                    {r.companies ? (r.opportunities / r.companies).toFixed(1) : r.opportunities ? "No companies" : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      <p className="mt-3 text-xs text-ink-faint">
        Totals add up rule-of-thumb package estimates based on applicants’ declared project values. They indicate
        scale only and must not be quoted externally. “Known companies” counts firms we hold that trade for, mostly
        inferred from public tender history.
      </p>
    </>
  );
}
