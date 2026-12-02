"use client";

import Link from "next/link";
import { useApi } from "@/lib/api";
import { Badge, Empty, ErrorNote, PageHeader, money, when } from "@/components/ui";

type Revenue = {
  awarded_value: string; agreed_not_yet_earned: string; earned: string; invoiced: string; collected: string;
  records: { opportunity_id: string; title: string; awarded_value: string; state: string; fee_amount: string;
    earned_at: string | null; invoiced_at: string | null; collected_at: string | null }[];
};

export default function RevenuePage() {
  const { data, error, loading } = useApi<Revenue>("/v1/revenue");
  const tiles: [string, string | undefined][] = [
    ["Contract value awarded", data?.awarded_value], ["Fees agreed, not yet earned", data?.agreed_not_yet_earned],
    ["Fees earned", data?.earned], ["Fees invoiced", data?.invoiced], ["Fees collected", data?.collected],
  ];
  return (
    <>
      <PageHeader title="Revenue" sub="A fee counts under each step it has reached. These are records you entered; Mardana does not invoice or take payment." />
      <ErrorNote message={error} />
      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        {tiles.map(([label, value]) => (
          <div key={label} className="card p-4">
            <div className="label">{label}</div>
            <div className="text-xl font-semibold tabular-nums">{value == null ? "…" : money(value)}</div>
          </div>
        ))}
      </div>
      <div className="card mt-5 overflow-x-auto">
        {loading && <Empty>Loading…</Empty>}
        {data?.records.length === 0 && <Empty>No fee agreements yet. They are recorded on a request for quotes after its award.</Empty>}
        {!!data?.records.length && (
          <table className="w-full">
            <thead className="border-b border-line">
              <tr><th className="th">Opportunity</th><th className="th text-right">Awarded</th><th className="th text-right">Fee</th><th className="th">Status</th><th className="th">Earned</th><th className="th">Invoiced</th><th className="th">Collected</th></tr>
            </thead>
            <tbody className="divide-y divide-line">
              {data.records.map((r) => (
                <tr key={r.opportunity_id}>
                  <td className="td font-medium"><Link className="text-brand-dark underline" href={`/opportunities/${r.opportunity_id}`}>{r.title}</Link></td>
                  <td className="td text-right tabular-nums">{money(r.awarded_value)}</td>
                  <td className="td text-right tabular-nums">{money(r.fee_amount)}</td>
                  <td className="td"><Badge value={r.state} /></td>
                  <td className="td text-ink-soft">{when(r.earned_at)}</td>
                  <td className="td text-ink-soft">{when(r.invoiced_at)}</td>
                  <td className="td text-ink-soft">{when(r.collected_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </>
  );
}
