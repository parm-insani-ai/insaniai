"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useState, type FormEvent, type ReactNode } from "react";
import { api, download, patch, post, upload, useApi } from "@/lib/api";
import type { ProcurementEvent } from "@/lib/procurement";
import type { Company, Page } from "@/lib/types";
import { Badge, ErrorNote, Field, human, money, when } from "@/components/ui";

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="card mt-4 p-4">
      <h2 className="mb-3 text-sm font-semibold">{title}</h2>
      {children}
    </section>
  );
}

function CopyLink({ label, url }: { label: string; url: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="mt-2 rounded-md bg-brand-tint p-3 text-sm">
      <div className="font-medium text-brand-dark">{label}</div>
      <div className="mt-1 break-all font-mono text-xs">{url}</div>
      <button className="btn mt-2" onClick={async () => { await navigator.clipboard.writeText(url); setCopied(true); }}>
        {copied ? "Copied" : "Copy link"}
      </button>
      <span className="ml-2 text-xs text-ink-soft">Shown once. Send it yourself; creating a new link cancels this one.</span>
    </div>
  );
}

const localDeadline = (iso: string | null) => (iso ? new Date(new Date(iso).getTime() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16) : "");

export default function ProcurementEventPage() {
  const { id } = useParams<{ id: string }>();
  const { data: e, error, reload } = useApi<ProcurementEvent>(`/v1/procurement-events/${id}`, 8000);
  const [actionError, setActionError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [links, setLinks] = useState<Record<string, string>>({});
  const interested = useApi<Page<Company>>("/v1/companies?limit=200&participation_status=interested");
  const base = `/v1/procurement-events/${id}`;
  const origin = typeof window === "undefined" ? "" : window.location.origin;

  async function run<T>(fn: () => Promise<T>, message?: string): Promise<T | undefined> {
    try {
      const out = await fn();
      setActionError(null);
      setNote(message ?? null);
      await reload();
      return out;
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Request failed");
      await reload();
    }
  }

  if (!e) return error ? <ErrorNote message={error} /> : <div className="text-sm text-ink-faint">Loading…</div>;
  const editable = ["draft", "awaiting_buyer", "buyer_approved"].includes(e.status);
  const pastDeadline = !!e.submission_deadline && new Date(e.submission_deadline) < new Date();
  const invitedIds = new Set(e.invitations.map((i) => i.company_id));
  const candidates = (interested.data?.items ?? []).filter((c) => !invitedIds.has(c.id));

  async function save(ev: FormEvent<HTMLFormElement>) {
    ev.preventDefault();
    const f = Object.fromEntries(new FormData(ev.currentTarget)) as Record<string, string>;
    await run(() => patch(base, { title: f.title, scope_summary: f.scope_summary, requirements_text: f.requirements_text,
      submission_deadline: f.submission_deadline ? new Date(f.submission_deadline).toISOString() : null }), "Saved.");
  }

  return (
    <>
      <Link href="/procurement" className="text-sm text-brand underline">← Procurement</Link>
      <div className="mb-2 mt-2 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">{e.title}</h1>
          <p className="text-sm text-ink-soft">
            {e.trade} · {e.project_name} · buyer {e.buyer || "not set"} ·{" "}
            <Link className="text-brand underline" href={`/opportunities/${e.opportunity_id}`}>opportunity ({human(e.opportunity_stage)})</Link>
          </p>
        </div>
        <Badge value={e.status} />
      </div>
      <ErrorNote message={actionError} />
      {note && <div role="status" className="mb-3 rounded-md bg-brand-tint px-3 py-2 text-sm text-brand-dark">{note}</div>}

      <Section title="1. The request">
        {e.buyer_change_request && (
          <div className="mb-3 rounded-md bg-warn-tint px-3 py-2 text-sm text-warn">The buyer asked for changes — {e.buyer_change_request}</div>
        )}
        <form onSubmit={save} className="space-y-3" key={`${e.status}${e.scope_summary.length}`}>
          <label className="block"><span className="label">Title</span><input name="title" className="input" defaultValue={e.title} disabled={!editable} required maxLength={500} /></label>
          <label className="block"><span className="label">Scope of work</span><textarea name="scope_summary" className="input h-32" defaultValue={e.scope_summary} disabled={!editable} maxLength={20000} /></label>
          <label className="block"><span className="label">What every bid must include</span><textarea name="requirements_text" className="input h-24" defaultValue={e.requirements_text} disabled={!editable} maxLength={10000} /></label>
          <label className="block"><span className="label">Bids close</span><input name="submission_deadline" type="datetime-local" className="input w-64" defaultValue={localDeadline(e.submission_deadline)} disabled={!editable} /></label>
          {editable && <button className="btn btn-primary">Save</button>}
          {editable && e.buyer_approved_at && <span className="ml-2 text-xs text-warn">Saving a change cancels the buyer’s sign-off; they will need to approve again.</span>}
        </form>
        <div className="mt-4 border-t border-line pt-3">
          <div className="label">Documents (drawings, specifications)</div>
          {e.attachments.length === 0 && <p className="text-sm text-ink-faint">None attached.</p>}
          <ul className="space-y-1 text-sm">
            {e.attachments.map((f) => (
              <li key={f.id} className="flex items-center gap-3">
                <button className="text-brand underline" onClick={() => run(() => download(`/v1/attachments/${f.id}`, f.filename))}>{f.filename}</button>
                <span className="text-xs text-ink-faint">{Math.max(1, Math.round(f.size_bytes / 1024))} KB</span>
                {editable && <button className="text-xs text-bad underline" onClick={() => run(() => api(`${base}/attachments/${f.id}`, { method: "DELETE" }))}>Remove</button>}
              </li>
            ))}
          </ul>
          {editable && (
            <input
              type="file"
              className="mt-2 text-sm"
              accept=".pdf,.png,.jpg,.jpeg,.docx,.xlsx,.dwg"
              onChange={(ev) => {
                const file = ev.target.files?.[0];
                ev.target.value = "";
                if (file) void run(() => upload(`${base}/attachments`, file), "File attached.");
              }}
            />
          )}
          <p className="mt-1 text-xs text-ink-faint">PDF, PNG, JPG, DOCX, XLSX or DWG, up to 15 MB each. The buyer and every invited company can download these.</p>
        </div>
      </Section>

      <Section title="2. Buyer sign-off">
        {e.buyer_approved_at ? (
          <p className="text-sm">Approved by <strong>{e.buyer_approver_name}</strong> on {when(e.buyer_approved_at)}.</p>
        ) : (
          <>
            <p className="text-sm text-ink-soft">
              The buyer reads the request on a private page and approves it or asks for changes. No account is needed.
              {e.status === "awaiting_buyer" && " A link has been created and is waiting for them."}
            </p>
            <button className="btn mt-2" onClick={async () => {
              const out = await run(() => post<ProcurementEvent>(`${base}/buyer-link`));
              if (out?.buyer_token) setLinks((l) => ({ ...l, buyer: `${origin}/p/approve/${out.buyer_token}` }));
            }}>
              {e.status === "awaiting_buyer" ? "Create a new buyer link" : "Create buyer link"}
            </button>
            {links.buyer && <CopyLink label={`For ${e.buyer || "the buyer"}`} url={links.buyer} />}
          </>
        )}
      </Section>

      <Section title="3. Invited companies">
        {e.invitations.length === 0 && <p className="text-sm text-ink-soft">Nobody invited yet.</p>}
        <div className="divide-y divide-line">
          {e.invitations.map((i) => (
            <div key={i.id} className="py-2 text-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-medium">{i.company}</span>
                <span className="flex items-center gap-2">
                  <Badge value={i.status} />
                  {i.has_bid && <span className="text-xs text-ink-soft">{e.bids_sealed ? "bid in (sealed)" : money(i.total_price)}</span>}
                  {e.status === "issued" && (
                    <button className="btn" onClick={async () => {
                      const out = await run(() => post<ProcurementEvent>(`${base}/invitations/${i.id}/link`));
                      if (out?.supplier_token) setLinks((l) => ({ ...l, [i.id]: `${origin}/p/bid/${out.supplier_token}` }));
                    }}>Get bid link</button>
                  )}
                </span>
              </div>
              {links[i.id] && <CopyLink label={`For ${i.company}`} url={links[i.id]} />}
            </div>
          ))}
        </div>
        {editable && (
          <div className="mt-3">
            <div className="label">Add from companies marked “interested”</div>
            <div className="flex flex-wrap gap-2">
              {candidates.map((c) => (
                <button key={c.id} className="btn" onClick={() => run(() => post(`${base}/invitations`, { company_ids: [c.id] }))}>+ {c.legal_name}</button>
              ))}
              {candidates.length === 0 && <span className="text-xs text-ink-faint">No other interested companies. A company becomes “interested” when you log that reply under Outreach, or set it on the company’s page.</span>}
            </div>
          </div>
        )}
        {e.status === "buyer_approved" && (
          <button className="btn btn-primary mt-4" onClick={() => run(() => post(`${base}/issue`), "Sent to Approvals. Suppliers can bid once it is approved there.")}>
            Issue to suppliers (needs approval)
          </button>
        )}
      </Section>

      {(e.status === "issued" || e.status === "closed") && (
        <Section title="4. Questions from suppliers">
          {e.questions.length === 0 && <p className="text-sm text-ink-soft">None.</p>}
          {e.questions.map((q) => (
            <form key={q.id} className="mb-3 text-sm" onSubmit={(ev) => {
              ev.preventDefault();
              const f = Object.fromEntries(new FormData(ev.currentTarget)) as Record<string, string>;
              void run(() => post(`${base}/questions/${q.id}/answer`, { answer: f.answer, publish: f.publish === "on" }));
            }}>
              <div className="font-medium">{q.question}</div>
              <textarea name="answer" className="input mt-1 h-16" defaultValue={q.answer} required maxLength={4000} />
              <label className="mt-1 flex items-center gap-2 text-xs text-ink-soft">
                <input type="checkbox" name="publish" defaultChecked={q.published || !q.answer} /> Share the answer with every invited company (the asker is not named)
              </label>
              <button className="btn mt-1">{q.answer ? "Update answer" : "Answer"}</button>
            </form>
          ))}
        </Section>
      )}

      {e.status === "issued" && (
        <Section title="5. Close bidding">
          <p className="text-sm text-ink-soft">
            Bids are sealed: nobody, including you, can see amounts until the closing time ({when(e.submission_deadline)}) has passed.
          </p>
          <button className="btn mt-2" disabled={!pastDeadline} onClick={() => run(() => post(`${base}/close`))}>Close bidding and open bids</button>
        </Section>
      )}

      {e.status === "closed" && (
        <Section title="5. Compare bids">
          {!e.evaluation ? (
            <button className="btn btn-primary" onClick={() => run(() => post(`${base}/evaluate`), "Comparison queued; it appears here in a few seconds.")}>Compare bids</button>
          ) : (
            <>
              <p className="mb-3 text-sm">{e.evaluation.summary}</p>
              <div className="overflow-x-auto">
                <table className="w-full">
                  <thead className="border-b border-line">
                    <tr><th className="th">Company</th><th className="th text-right">Price</th><th className="th text-right">vs median</th><th className="th">Valid</th><th className="th">Flags and exclusions</th><th className="th" /></tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {e.evaluation.comparison.bids.map((b) => (
                      <tr key={b.bid_id} className={e.award?.winning_bid_id === b.bid_id ? "bg-brand-tint" : ""}>
                        <td className="td font-medium">{b.company}{!b.complete && <span className="ml-1 text-xs text-warn">(incomplete)</span>}</td>
                        <td className="td text-right tabular-nums">{money(b.total_price)}</td>
                        <td className="td text-right tabular-nums">{b.vs_median_pct == null ? "—" : `${b.vs_median_pct > 0 ? "+" : ""}${b.vs_median_pct}%`}</td>
                        <td className="td text-ink-soft">{b.validity_days ? `${b.validity_days} days` : "—"}</td>
                        <td className="td text-xs text-ink-soft">
                          {[...b.flags, b.exclusions && `Excludes: ${b.exclusions}`].filter(Boolean).join(" · ") || "None"}
                          {e.invitations.find((i) => i.bid_id === b.bid_id)?.bid_attachments.map((f) => (
                            <button key={f.id} className="ml-2 text-brand underline" onClick={() => run(() => download(`/v1/attachments/${f.id}`, f.filename))}>{f.filename}</button>
                          ))}
                        </td>
                        <td className="td text-right">
                          {!e.award && e.opportunity_stage === "evaluation_completed" && (
                            <button className="btn" onClick={() => {
                              const who = window.prompt(`Who at ${e.buyer || "the buyer"} decided to award to ${b.company}?`);
                              if (who) void run(() => post(`${base}/award`, { bid_id: b.bid_id, decided_by: who }), "Award sent to Approvals. It takes effect when approved there.");
                            }}>Buyer chose this</button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="mt-2 text-xs text-ink-faint">The buyer decides the award. Record their choice here; it takes effect after a second approval.</p>
            </>
          )}
        </Section>
      )}

      {e.award && (
        <Section title="6. Award and fee">
          <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
            <Field label="Awarded value">{money(e.award.awarded_value)}</Field>
            <Field label="Decided by">{e.award.decided_by}</Field>
            <Field label="Fee status">{e.fee ? <Badge value={e.fee.state} /> : "No agreement recorded"}</Field>
            <Field label="Fee">{e.fee?.earned_amount ? money(e.fee.earned_amount) : e.fee?.agreed_pct ? `${Number(e.fee.agreed_pct)}%` : e.fee?.agreed_fee ? money(e.fee.agreed_fee) : "—"}</Field>
          </div>
          {(!e.fee || e.fee.state === "agreed") && (
            <form className="mt-3 flex flex-wrap items-end gap-2" onSubmit={(ev) => {
              ev.preventDefault();
              const f = Object.fromEntries(new FormData(ev.currentTarget)) as Record<string, string>;
              void run(() => api(`/v1/opportunities/${e.opportunity_id}/fee-agreement`, { method: "PUT", body: JSON.stringify({ fee_model: "percentage", agreed_pct: f.pct, note: f.note }) }));
            }}>
              <label className="block"><span className="label">Agreed fee (% of award)</span><input name="pct" className="input w-28" inputMode="decimal" required defaultValue={e.fee?.agreed_pct ?? ""} /></label>
              <label className="block grow"><span className="label">Who agreed, and when</span><input name="note" className="input" required maxLength={4000} defaultValue={e.fee?.agreement_note ?? ""} /></label>
              <button className="btn">Record fee agreement</button>
            </form>
          )}
          <div className="mt-3 flex flex-wrap items-center gap-2">
            {e.fee?.state === "agreed" && <button className="btn btn-primary" onClick={() => run(() => post(`/v1/opportunities/${e.opportunity_id}/fee/earned`, {}))}>Mark fee earned</button>}
            {e.fee?.state === "earned" && <button className="btn btn-primary" onClick={() => run(() => post(`/v1/opportunities/${e.opportunity_id}/fee/invoiced`, {}))}>I invoiced it</button>}
            {e.fee?.state === "invoiced" && (
              <button className="btn btn-primary" onClick={() => {
                const ref = window.prompt("Payment reference (deposit or transfer number):");
                if (ref) void run(() => post(`/v1/opportunities/${e.opportunity_id}/fee/collected`, { reference: ref }));
              }}>Payment received</button>
            )}
            {e.fee?.collection_reference && <span className="text-sm text-ink-soft">Paid: {e.fee.collection_reference}</span>}
          </div>
          <p className="mt-2 text-xs text-ink-faint">Mardana records these steps. It does not create invoices or take payment.</p>
        </Section>
      )}
    </>
  );
}
