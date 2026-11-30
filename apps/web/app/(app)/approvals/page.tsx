"use client";

import { useState } from "react";
import { patch, post, useApi } from "@/lib/api";
import type { Approval, Communication, Page } from "@/lib/types";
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
  const [editing, setEditing] = useState(false);
  const isMessage = a.category === "communication.email.send";
  const draft = useApi<Communication>(isMessage && editing && a.target_id ? `/v1/communications/${a.target_id}` : null);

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
        <div className="font-semibold">
          {isMessage ? "Outreach email"
            : a.category === "procurement.issue_rfq" ? "Issue request for quotes to suppliers"
            : a.category === "procurement.record_award" ? "Record the buyer’s award decision"
            : a.category}
        </div>
        <div className="flex items-center gap-2 text-xs text-ink-faint">
          <span>Requested {when(a.created_at)}</span>
          <Badge value={a.status} />
        </div>
      </div>
      {isMessage ? (
        <div className="mt-3">
          <div className="text-sm"><span className="text-ink-faint">To</span> {String(a.proposed_action_json.to)}</div>
          {editing && !draft.data ? (
            <p className="mt-2 text-sm text-ink-faint">{draft.error ?? "Loading message…"}</p>
          ) : editing ? (
            <form
              className="mt-2 space-y-2"
              onSubmit={async (e) => {
                e.preventDefault();
                const f = Object.fromEntries(new FormData(e.currentTarget));
                try {
                  await patch(`/v1/communications/${a.target_id}`, f);
                  setEditing(false);
                  setError(null);
                } catch (err) {
                  setError(err instanceof Error ? err.message : "Could not save");
                }
                onDone();
              }}
            >
              <input name="subject" className="input" defaultValue={draft.data?.subject} required maxLength={500} />
              <textarea name="body" className="input h-40" defaultValue={draft.data?.body} required maxLength={5000} />
              <p className="text-xs text-ink-faint">The statement of what this message is, your sender details and the unsubscribe link are added after this text and cannot be removed.</p>
              <button className="btn btn-primary">Save changes</button>{" "}
              <button type="button" className="btn" onClick={() => setEditing(false)}>Cancel</button>
            </form>
          ) : (
            <>
              <div className="mt-1 text-sm font-medium">{String(a.proposed_action_json.subject)}</div>
              <pre className="mt-2 whitespace-pre-wrap rounded-md bg-paper p-3 font-sans text-sm">{String(a.proposed_action_json.body)}</pre>
            </>
          )}
          <div className="mt-2 text-xs text-ink-soft">
            Basis for contacting them: {String(a.supporting_evidence_json.consent_basis ?? "").replace(/_/g, " ")}
            {a.supporting_evidence_json.consent_source_url ? ` (${String(a.supporting_evidence_json.consent_source_url)})` : ""}
            {a.supporting_evidence_json.consent_note ? ` — ${String(a.supporting_evidence_json.consent_note)}` : ""}.
            Drafted by {a.supporting_evidence_json.drafted_by === "model" ? "AI" : "template"}. Approving does not send it:
            you send it yourself from Outreach, or the system does if an email provider is enabled.
          </div>
        </div>
      ) : (
        <div className="mt-3 grid gap-3 md:grid-cols-2">
          <div><div className="label">Proposed action</div><Json value={a.proposed_action_json} /></div>
          <div><div className="label">Supporting evidence</div><Json value={a.supporting_evidence_json} /></div>
        </div>
      )}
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
          {isMessage && !editing && <button className="btn" onClick={() => setEditing(true)}>Edit message</button>}
          <button className="btn btn-primary" disabled={busy || editing} onClick={() => decide("approve")}>Approve</button>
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
