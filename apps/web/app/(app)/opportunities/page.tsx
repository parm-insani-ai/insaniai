"use client";

import { useState, type FormEvent } from "react";
import { post, useApi } from "@/lib/api";
import type { Category, Development, Opportunity, Page } from "@/lib/types";
import { Badge, Drawer, Empty, ErrorNote, PageHeader, human, when } from "@/components/ui";

// Convenience only: the API enforces the real transition rules and prerequisites.
const NEXT: Record<string, string[]> = {
  discovered: ["researched"],
  researched: ["matched"],
  matched: ["pending_verification"],
  pending_verification: ["buyer_contacted", "supplier_interest_confirmed"],
  buyer_contacted: ["demand_verified"],
  supplier_interest_confirmed: ["demand_verified"],
  demand_verified: ["buyer_authorization_obtained"],
  buyer_authorization_obtained: ["procurement_preparation"],
  procurement_preparation: ["tender_issued"],
  tender_issued: ["bids_received"],
  bids_received: ["evaluation_completed"],
  evaluation_completed: ["award_pending"],
  award_pending: ["contract_awarded"],
  contract_awarded: ["fee_earned"],
  fee_earned: ["fee_invoiced"],
  fee_invoiced: ["revenue_collected"],
};

export default function OpportunitiesPage() {
  const { data, error, loading, reload } = useApi<Page<Opportunity>>("/v1/opportunities?limit=200");
  const [adding, setAdding] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const devs = useApi<Page<Development>>(adding ? "/v1/developments?limit=200" : null);
  const cats = useApi<Category[]>(adding ? "/v1/categories?category_type=trade" : null);

  async function move(id: string, to_stage: string) {
    try {
      await post(`/v1/opportunities/${id}/transition`, { to_stage });
      setActionError(null);
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "Transition refused");
    }
    await reload();
  }

  async function add(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    try {
      await post("/v1/opportunities", Object.fromEntries(new FormData(e.currentTarget)));
      setAdding(false);
      setActionError(null);
      await reload();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Could not save");
    }
  }

  return (
    <>
      <PageHeader
        title="Opportunities"
        sub="Inferred requirements until a buyer confirms them. Never presented externally as tenders."
      >
        <button className="btn btn-primary" onClick={() => setAdding(true)}>New</button>
      </PageHeader>
      <ErrorNote message={error ?? (adding ? null : actionError)} />
      <div className="card overflow-x-auto">
        {loading && <Empty>Loading…</Empty>}
        {data?.items.length === 0 && (
          <Empty>No opportunities yet. Automatic generation arrives with the matching agent (Phase 4).</Empty>
        )}
        {!!data?.items.length && (
          <table className="w-full">
            <thead className="border-b border-line">
              <tr>
                <th className="th">Title</th><th className="th">Stage</th><th className="th">Confidence</th>
                <th className="th">Created</th><th className="th">Move to</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {data.items.map((o) => (
                <tr key={o.id}>
                  <td className="td font-medium">{o.title}</td>
                  <td className="td"><Badge value={o.stage} tone="plain" /></td>
                  <td className="td"><Badge value={o.confidence} /></td>
                  <td className="td text-ink-soft">{when(o.created_at)}</td>
                  <td className="td">
                    <div className="flex flex-wrap gap-1">
                      {(NEXT[o.stage] ?? []).map((s) => (
                        <button key={s} className="btn" onClick={() => move(o.id, s)}>{human(s)}</button>
                      ))}
                      {NEXT[o.stage] && (
                        <button className="btn btn-danger" onClick={() => move(o.id, "cancelled")}>Cancel</button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {adding && (
        <Drawer title="New opportunity" onClose={() => setAdding(false)}>
          <form onSubmit={add} className="space-y-4">
            <ErrorNote message={actionError ?? devs.error ?? cats.error} />
            <label className="block">
              <span className="label">Development</span>
              <select name="development_id" className="input" required>
                {devs.data?.items.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
              </select>
            </label>
            <label className="block">
              <span className="label">Trade</span>
              <select name="category_slug" className="input" required>
                {cats.data?.map((c) => <option key={c.id} value={c.slug}>{c.name}</option>)}
              </select>
            </label>
            <label className="block">
              <span className="label">Title</span>
              <input name="title" className="input" required maxLength={500} />
            </label>
            <button className="btn btn-primary" disabled={!devs.data?.items.length}>Create</button>
            {devs.data?.items.length === 0 && (
              <p className="text-xs text-ink-faint">Add or discover a development first.</p>
            )}
          </form>
        </Drawer>
      )}
    </>
  );
}
