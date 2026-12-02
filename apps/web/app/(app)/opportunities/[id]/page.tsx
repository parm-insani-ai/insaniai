"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { api, post, useApi } from "@/lib/api";
import type { Communication, Contact, Match, OpportunityDetail } from "@/lib/types";
import { Badge, Empty, ErrorNote, Field, human, money } from "@/components/ui";

const pct = (v: string | number | null) => (v == null ? "—" : `${Math.round(Number(v) * 100)}`);

function Bar({ value }: { value: number | null }) {
  return (
    <div className="h-1.5 w-full rounded bg-paper" title={value == null ? "Unknown" : `${Math.round(value * 100)} of 100`}>
      {value != null && <div className="h-1.5 rounded bg-brand" style={{ width: `${Math.round(value * 100)}%` }} />}
    </div>
  );
}

function MatchCard({ m, rank, d }: { m: Match; rank: number; d: OpportunityDetail }) {
  const [open, setOpen] = useState(rank === 1);
  const [drafted, setDrafted] = useState<string | null>(null);
  const [refusal, setRefusal] = useState<string | null>(null);

  async function draftOutreach() {
    setRefusal(null);
    try {
      const contacts = await api<Contact[]>(`/v1/companies/${m.company_id}/contacts`);
      const usable = contacts.find((c) => !c.blocked_reason);
      if (!usable) {
        setRefusal(contacts[0]?.blocked_reason ?? "the company has no contact on record");
        return;
      }
      const made = await post<Communication>(`/v1/opportunities/${d.id}/outreach`, { contact_id: usable.id });
      setDrafted(made.note ? "Drafted (template) — see Approvals" : "Drafted — see Approvals");
    } catch (e) {
      setRefusal(e instanceof Error ? e.message.replace(/\.$/, "") : "the request failed");
    }
  }
  return (
    <div className="card p-4">
      <button className="flex w-full flex-wrap items-center justify-between gap-3 text-left" onClick={() => setOpen(!open)}>
        <div>
          <span className="mr-2 text-sm tabular-nums text-ink-faint">{rank}.</span>
          <span className="font-semibold">{m.company_name}</span>
          <span className="ml-2 text-sm text-ink-soft">{m.city || "Location unknown"}</span>
          {m.risk_flags.includes("Said it is interested") && (
            <span className="ml-2 rounded bg-brand-tint px-2 py-0.5 text-xs font-medium text-brand-dark">Said they want this</span>
          )}
        </div>
        <div className="flex items-center gap-4 text-sm">
          <span>Match <strong className="tabular-nums">{pct(m.score)}</strong></span>
          <span className={Number(m.evidence_completeness) < 0.5 ? "text-warn" : "text-ink-soft"}>
            Evidence <strong className="tabular-nums">{pct(m.evidence_completeness)}%</strong>
          </span>
        </div>
      </button>
      {open && (
        <div className="mt-3 border-t border-line pt-3">
          <p className="text-sm text-ink-soft">{m.explanation}</p>
          <div className="mt-3 grid grid-cols-2 gap-x-6 gap-y-2 md:grid-cols-3">
            {Object.keys(d.factor_labels).map((k) => (
              <div key={k}>
                <div className="flex justify-between text-xs text-ink-faint">
                  <span>{d.factor_labels[k]} · weight {d.weights[k]}</span>
                  <span>{m.features[k] == null ? "unknown" : pct(m.features[k])}</span>
                </div>
                <Bar value={m.features[k] ?? null} />
              </div>
            ))}
          </div>
          {refusal && (
            <p className="mt-3 rounded-md bg-warn-tint px-3 py-2 text-xs text-warn">
              No draft was created: {refusal}.{" "}
              <Link href={`/companies?open=${m.company_id}`} className="underline">Open the company</Link> to add a contact
              or record the basis for contacting it.
            </p>
          )}
          {m.missing.length > 0 && (
            <p className="mt-3 text-xs text-warn">Not known: {m.missing.join(" · ")}</p>
          )}
          <div className="mt-3 flex items-center gap-3 text-xs">
            <Link href={`/companies?open=${m.company_id}`} className="text-brand underline">Open company</Link>
            <button className="btn" onClick={draftOutreach} disabled={!!drafted}>{drafted ?? "Draft outreach"}</button>
            {m.research_status ? <Badge value={m.research_status} /> : <span className="text-ink-faint">Not researched on the web yet</span>}
            {m.recommended_next_action && <span className="text-ink-soft">{m.recommended_next_action}</span>}
          </div>
        </div>
      )}
    </div>
  );
}

function ProcurementBox({ d, onChange }: { d: OpportunityDetail; onChange: () => void }) {
  const event = useApi<{ id: string; status: string; buyer: string } | null>(`/v1/opportunities/${d.id}/procurement-event`);
  const [q, setQ] = useState("");
  const found = useApi<{ items: { id: string; legal_name: string }[] }>(q.length >= 2 ? `/v1/companies?limit=8&q=${encodeURIComponent(q)}` : null);
  const [error, setError] = useState<string | null>(null);
  const [buyer, setBuyer] = useState<string | null>(null);
  const canStart = ["buyer_authorization_obtained", "procurement_preparation"].includes(d.stage);
  const state = useApi<{ buyer: string; link_created: boolean; response: string; response_label: string; responder: string; note: string }>(`/v1/opportunities/${d.id}/buyer`);
  const [confirmUrl, setConfirmUrl] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  async function run(fn: () => Promise<unknown>) {
    try {
      await fn();
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Request failed");
    }
    await Promise.all([event.reload(), state.reload()]);
    onChange();
  }

  return (
    <div className="card mt-3 p-4 text-sm">
      <div className="mb-2 font-semibold">Request for quotes</div>
      <ErrorNote message={error} />
      {event.data ? (
        <p>
          <Badge value={event.data.status} /> for {event.data.buyer || "the buyer"}.{" "}
          <Link href={`/procurement/${event.data.id}`} className="text-brand underline">Open the request</Link>
        </p>
      ) : (
        <>
          <p className="text-ink-soft">
            A request for quotes can start once the buyer has confirmed the need and authorized it (stage “buyer
            authorization obtained”). Record who the buyer is, move the stage as each step really happens, then start.
          </p>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <input className="input w-64" placeholder="Find the buyer (developer) company" value={q} onChange={(e) => setQ(e.target.value)} />
            {found.data?.items.map((c) => (
              <button key={c.id} className="btn" onClick={() => run(async () => {
                await api(`/v1/opportunities/${d.id}/buyer`, { method: "PUT", body: JSON.stringify({ company_id: c.id }) });
                setBuyer(c.legal_name);
                setQ("");
              })}>
                Set buyer: {c.legal_name}
              </button>
            ))}
            {(buyer || state.data?.buyer) && <span className="text-brand-dark">Buyer: {buyer ?? state.data?.buyer}</span>}
          </div>
          {state.data?.response ? (
            <p className="mt-3 rounded-md bg-brand-tint px-3 py-2 text-brand-dark">
              {state.data.responder} answered on their confirmation page: “{state.data.response_label}”.
              {state.data.note && ` Note: ${state.data.note}`}
            </p>
          ) : state.data?.buyer ? (
            <div className="mt-3">
              <button className="btn" onClick={() => run(async () => {
                const out = await post<{ buyer_token: string }>(`/v1/opportunities/${d.id}/buyer-confirmation-link`);
                setConfirmUrl(`${window.location.origin}/p/confirm/${out.buyer_token}`);
                setCopied(false);
              })}>
                {state.data.link_created ? "Create a new confirmation link" : "Ask the buyer to confirm (create link)"}
              </button>
              <span className="ml-2 text-xs text-ink-faint">The buyer says on a private page whether they need this and whether you may collect quotes. Their answer moves the stage.</span>
              {confirmUrl && (
                <div className="mt-2 rounded-md bg-brand-tint p-3">
                  <div className="break-all font-mono text-xs">{confirmUrl}</div>
                  <button className="btn mt-2" onClick={async () => { await navigator.clipboard.writeText(confirmUrl); setCopied(true); }}>{copied ? "Copied" : "Copy link"}</button>
                  <span className="ml-2 text-xs text-ink-soft">Shown once. Send it to the buyer yourself.</span>
                </div>
              )}
            </div>
          ) : null}
          <button className="btn btn-primary mt-3" disabled={!canStart}
            onClick={() => run(() => post(`/v1/opportunities/${d.id}/procurement-event`))}>
            Start request for quotes
          </button>
          {!canStart && <span className="ml-2 text-xs text-ink-faint">Not available at stage “{human(d.stage)}”.</span>}
        </>
      )}
    </div>
  );
}

export default function OpportunityPage() {
  const { id } = useParams<{ id: string }>();
  const { data: d, error, reload } = useApi<OpportunityDetail>(`/v1/opportunities/${id}/detail`);
  const [actionError, setActionError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  async function act(path: string, body?: unknown, message?: string) {
    try {
      await post(path, body);
      setActionError(null);
      setNote(message ?? null);
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "Request failed");
    }
    await reload();
  }

  if (!d) return error ? <ErrorNote message={error} /> : <div className="text-sm text-ink-faint">Loading…</div>;
  const forward = d.allowed_next_stages.filter((s) => !["on_hold", "disqualified", "lost", "cancelled", "expired"].includes(s));
  return (
    <>
      <Link href="/opportunities" className="text-sm text-brand underline">← Opportunities</Link>
      <div className="mb-4 mt-2 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">{d.trade_name}</h1>
          <p className="text-sm text-ink-soft">
            {d.development_name} · {d.development_address || "Address unknown"} · project {human(d.development_status)}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Badge value={d.stage} tone="plain" />
          {forward.map((s) => (
            <button key={s} className="btn" onClick={() => act(`/v1/opportunities/${d.id}/transition`, { to_stage: s })}>
              Move to {human(s)}
            </button>
          ))}
          {d.allowed_next_stages.includes("cancelled") && (
            <button className="btn btn-danger" onClick={() => act(`/v1/opportunities/${d.id}/transition`, { to_stage: "cancelled" })}>Cancel</button>
          )}
        </div>
      </div>
      <ErrorNote message={actionError} />
      {note && <div role="status" className="mb-4 rounded-md bg-brand-tint px-3 py-2 text-sm text-brand-dark">{note}</div>}

      <div className="rounded-lg border border-warn/30 bg-warn-tint p-4 text-sm text-warn">
        <strong>Inferred requirement, not a tender.</strong> {d.requirement_description}
      </div>
      <div className="card mt-3 grid grid-cols-2 gap-4 p-4 md:grid-cols-4">
        <Field label="Estimated package">
          {d.estimated_value_low == null ? "Not estimated" : `${money(d.estimated_value_low)} – ${money(d.estimated_value_high)}`}
        </Field>
        <Field label="Basis"><Badge value={d.requirement_tier} /></Field>
        <Field label="Project"><Link className="text-brand underline" href={`/opportunities?development=${d.development_id}`}>All its packages</Link></Field>
        <Field label="Next step">{d.recommended_next_action || "—"}</Field>
      </div>

      <ProcurementBox d={d} onChange={reload} />

      <div className="mb-2 mt-8 flex items-center justify-between">
        <h2 className="text-sm font-semibold">Ranked companies ({d.matches.length})</h2>
        <div className="flex gap-2">
          <button
            className="btn"
            onClick={() => act("/v1/agent-runs", { agent: "business_development", inputs: { opportunity_id: d.id } },
              "Drafting for the top 3 queued. Results appear on the Agents page; drafts go to Approvals.")}
          >
            Draft outreach to top 3
          </button>
          <button
            className="btn"
            onClick={() => act(`/v1/opportunities/${d.id}/match`, undefined, "Re-ranking queued. Refresh in a few seconds.")}
          >
            Re-rank
          </button>
        </div>
      </div>
      <div className="space-y-2">
        {d.matches.length === 0 && (
          <div className="card"><Empty>No company with this trade is known yet. Research or import companies, then re-rank.</Empty></div>
        )}
        {d.matches.map((m, i) => <MatchCard key={m.company_id} m={m} rank={i + 1} d={d} />)}
      </div>
      <p className="mt-3 text-xs text-ink-faint">
        “Match” is the weighted score out of 100. “Evidence” is how much of that score rests on facts we hold;
        unknown factors count as zero. Weights are set in Settings. Ranking contacts nobody.
      </p>
    </>
  );
}
