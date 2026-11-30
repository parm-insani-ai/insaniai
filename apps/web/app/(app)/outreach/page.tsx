"use client";

import Link from "next/link";
import { useState } from "react";
import { post, useApi } from "@/lib/api";
import type { Communication, Page } from "@/lib/types";
import { Badge, Empty, ErrorNote, PageHeader, human, when } from "@/components/ui";

function Message({ m, onDone }: { m: Communication; onDone: () => void }) {
  const [open, setOpen] = useState(m.status === "approved");
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [outcome, setOutcome] = useState("interested");
  const [note, setNote] = useState("");

  async function act(path: string, body?: unknown) {
    try {
      await post(`/v1/communications/${m.id}/${path}`, body);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Request failed");
    }
    onDone();
  }

  return (
    <div className="card p-4">
      <button className="flex w-full flex-wrap items-center justify-between gap-2 text-left" onClick={() => setOpen(!open)}>
        <div>
          <div className="font-semibold">{m.company_name || m.to_email}</div>
          <div className="text-sm text-ink-soft">{m.subject}</div>
        </div>
        <div className="flex items-center gap-2 text-xs text-ink-faint">
          {m.reply_outcome && <Badge value={m.reply_outcome} />}
          <Badge value={m.status} />
          <span>{when(m.sent_at ?? m.created_at)}</span>
        </div>
      </button>
      {open && (
        <div className="mt-3 border-t border-line pt-3">
          <div className="mb-2 text-xs text-ink-faint">
            To {m.to_email} · about <Link className="text-brand underline" href={`/opportunities/${m.opportunity_id}`}>{m.opportunity_title}</Link> ·
            drafted by {m.drafted_by === "model" ? "AI" : "template"}{m.sent_method ? ` · sent ${m.sent_method === "manual" ? "by you" : "by the system"}` : ""}
          </div>
          <pre className="whitespace-pre-wrap rounded-md bg-paper p-3 font-sans text-sm">{m.full_text}</pre>
          {m.status === "pending_approval" && (
            <p className="mt-2 text-sm text-ink-soft">Waiting in <Link href="/approvals" className="text-brand underline">Approvals</Link>.</p>
          )}
          {m.status === "approved" && (
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <button
                className="btn"
                onClick={async () => {
                  await navigator.clipboard.writeText(`Subject: ${m.subject}\n\n${m.full_text}`);
                  setCopied(true);
                }}
              >
                {copied ? "Copied" : "Copy subject and message"}
              </button>
              <button className="btn btn-primary" onClick={() => act("mark-sent")}>I sent it — mark as sent</button>
              <span className="text-xs text-ink-faint">Send it to {m.to_email} from your own email, unchanged.</span>
            </div>
          )}
          {m.status === "sent" && !m.reply_outcome && (
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <select className="input w-44" value={outcome} onChange={(e) => setOutcome(e.target.value)} aria-label="Reply outcome">
                <option value="interested">Interested</option>
                <option value="not_interested">Not interested</option>
                <option value="unsubscribe">Asked to stop emails</option>
                <option value="other">Other</option>
              </select>
              <input className="input max-w-sm" placeholder="What they said (optional)" value={note} maxLength={5000} onChange={(e) => setNote(e.target.value)} />
              <button className="btn" onClick={() => act("reply", { outcome, note })}>Record reply</button>
            </div>
          )}
          {m.reply_note && <p className="mt-2 text-sm text-ink-soft">Reply: {m.reply_note}</p>}
          <div className="mt-2"><ErrorNote message={error} /></div>
        </div>
      )}
    </div>
  );
}

export default function OutreachPage() {
  const [status, setStatus] = useState("");
  const { data, error, loading, reload } = useApi<Page<Communication>>(
    `/v1/communications?limit=100${status ? `&status=${status}` : ""}`,
  );
  return (
    <>
      <PageHeader title="Outreach" sub="Every message here was drafted for your approval. The system has not sent any of them.">
        <select className="input w-48" value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status">
          <option value="">All messages</option>
          {["pending_approval", "approved", "sent", "rejected", "withdrawn"].map((s) => <option key={s} value={s}>{human(s)}</option>)}
        </select>
      </PageHeader>
      <ErrorNote message={error} />
      <div className="space-y-2">
        {loading && <div className="card"><Empty>Loading…</Empty></div>}
        {data?.items.length === 0 && (
          <div className="card">
            <Empty>No messages. Open an opportunity and use “Draft outreach” beside a ranked company.</Empty>
          </div>
        )}
        {data?.items.map((m) => <Message key={`${m.id}${m.status}`} m={m} onDone={reload} />)}
      </div>
    </>
  );
}
