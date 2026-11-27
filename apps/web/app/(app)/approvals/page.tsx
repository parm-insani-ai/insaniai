"use client";

import { useState } from "react";
import { post, useApi } from "@/lib/api";
import type { Approval, Page } from "@/lib/types";
import { Badge, Empty, ErrorNote, PageHeader, when } from "@/components/ui";

function Json({ value }: { value: unknown }) {
  return (
    <pre className="overflow-x-auto rounded-md bg-paper p-3 text-xs text-ink-soft">
      {JSON.stringify(value, null, 2)}
    </pre>
  );
}

function Card({ a, onDone }: { a: Approval; onDone: () => void }) {
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function decide(decision: "approve" | "reject") {
    setBusy(true);
    try {
      await post(`/v1/approvals/${a.id}/${decision}`, { note });
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Request failed");
    }
    setBusy(false);
    onDone();
  }

  return (
    <div className="card p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="font-semibold">{a.category}</div>
        <div className="flex items-center gap-2 text-xs text-ink-faint">
          <span>Requested {when(a.created_at)}</span>
          <Badge value={a.status} />
        </div>
      </div>
      <div className="mt-3 grid gap-3 md:grid-cols-2">
        <div><div className="label">Proposed action</div><Json value={a.proposed_action_json} /></div>
        <div><div className="label">Supporting evidence</div><Json value={a.supporting_evidence_json} /></div>
      </div>
      {a.risk_flags_json.length > 0 && (
        <div className="mt-3 rounded-md bg-warn-tint px-3 py-2 text-sm text-warn">
          Risk flags: {a.risk_flags_json.map(String).join(", ")}
        </div>
      )}
      {a.status === "pending" ? (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <input
            className="input max-w-sm"
            placeholder="Note (optional)"
            maxLength={2000}
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
          <button className="btn btn-primary" disabled={busy} onClick={() => decide("approve")}>Approve</button>
          <button className="btn btn-danger" disabled={busy} onClick={() => decide("reject")}>Reject</button>
          <span className="text-xs text-ink-faint">Expires {when(a.expires_at)}</span>
        </div>
      ) : (
        a.operator_note && <div className="mt-3 text-sm text-ink-soft">Note: {a.operator_note}</div>
      )}
      <div className="mt-2"><ErrorNote message={error} /></div>
    </div>
  );
}

export default function ApprovalsPage() {
  const [filter, setFilter] = useState("pending");
  const { data, error, loading, reload } = useApi<Page<Approval>>(
    `/v1/approvals?limit=100${filter ? `&status=${filter}` : ""}`,
    5000,
  );
  return (
    <>
      <PageHeader title="Approvals" sub="Nothing consequential leaves the system without a decision here.">
        <select className="input w-40" value={filter} onChange={(e) => setFilter(e.target.value)}>
          <option value="pending">Pending</option>
          <option value="">All</option>
          <option value="approved">Approved</option>
          <option value="rejected">Rejected</option>
          <option value="expired">Expired</option>
        </select>
      </PageHeader>
      <ErrorNote message={error} />
      <div className="space-y-3">
        {loading && <div className="card"><Empty>Loading…</Empty></div>}
        {data?.items.length === 0 && (
          <div className="card">
            <Empty>
              Nothing here. To exercise the approval gate, queue the “diagnostic” agent from Agents.
            </Empty>
          </div>
        )}
        {data?.items.map((a) => <Card key={a.id} a={a} onDone={reload} />)}
      </div>
    </>
  );
}
