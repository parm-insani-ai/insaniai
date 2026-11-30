"use client";

import Link from "next/link";
import { useApi } from "@/lib/api";
import { Badge, Empty, ErrorNote, PageHeader, human, when } from "@/components/ui";

type Row = { id: string; title: string; status: string; submission_deadline: string | null; opportunity_stage: string; bids_received: number };

export default function ProcurementPage() {
  const { data, error, loading } = useApi<Row[]>("/v1/procurement-events");
  return (
    <>
      <PageHeader title="Procurement" sub="Requests for quotes. Each needs the buyer’s sign-off and your approval before suppliers can bid." />
      <ErrorNote message={error} />
      <div className="card overflow-x-auto">
        {loading && <Empty>Loading…</Empty>}
        {data?.length === 0 && (
          <Empty>
            No requests yet. A request starts from an opportunity once its buyer has authorized it:
            open the opportunity and use “Start request for quotes”.
          </Empty>
        )}
        {!!data?.length && (
          <table className="w-full">
            <thead className="border-b border-line">
              <tr><th className="th">Request</th><th className="th">Status</th><th className="th">Closes</th><th className="th text-right">Bids in</th><th className="th">Opportunity stage</th></tr>
            </thead>
            <tbody className="divide-y divide-line">
              {data.map((e) => (
                <tr key={e.id} className="hover:bg-paper">
                  <td className="td font-medium"><Link className="text-brand-dark underline" href={`/procurement/${e.id}`}>{e.title}</Link></td>
                  <td className="td"><Badge value={e.status} /></td>
                  <td className="td text-ink-soft">{when(e.submission_deadline)}</td>
                  <td className="td text-right tabular-nums">{e.bids_received}</td>
                  <td className="td text-ink-soft">{human(e.opportunity_stage)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </>
  );
}
