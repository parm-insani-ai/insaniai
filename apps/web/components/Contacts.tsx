"use client";

import { useState, type FormEvent } from "react";
import { post, useApi } from "@/lib/api";
import type { Contact, SenderProfile } from "@/lib/types";
import { Badge, Empty, ErrorNote, human, when } from "./ui";

function ConsentForm({ contact, bases, onDone }: { contact: Contact; bases: Record<string, string>; onDone: () => void }) {
  const [basis, setBasis] = useState("conspicuous_publication");
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>;
    try {
      await post(`/v1/contacts/${contact.id}/consent`, { basis, source_url: f.source_url ?? "", note: f.note ?? "", confirmed: f.confirmed === "on" });
      onDone();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save");
    }
  }

  return (
    <form onSubmit={submit} className="mt-3 space-y-3 rounded-md bg-paper p-3">
      <ErrorNote message={error} />
      <label className="block">
        <span className="label">Why may we email this address?</span>
        <select className="input" value={basis} onChange={(e) => setBasis(e.target.value)}>
          {Object.entries(bases).map(([k, text]) => <option key={k} value={k}>{text}</option>)}
        </select>
      </label>
      {basis === "conspicuous_publication" ? (
        <label className="block">
          <span className="label">Page where the address is published</span>
          <input name="source_url" type="url" className="input" required defaultValue={contact.source_url} placeholder="https://…" />
        </label>
      ) : (
        <label className="block">
          <span className="label">How and when</span>
          <input name="note" className="input" required maxLength={2000} placeholder="e.g. agreed by phone, 12 Nov 2026" />
        </label>
      )}
      <label className="flex items-start gap-2 text-xs text-ink-soft">
        <input type="checkbox" name="confirmed" required className="mt-0.5" />
        <span>
          I have checked this myself{basis === "conspicuous_publication" ? ", including that the page has no “no unsolicited email” notice" : ""}.
          Mardana records my answer; it does not judge whether it meets anti-spam law.
        </span>
      </label>
      <button className="btn btn-primary">Save and allow email</button>
    </form>
  );
}

/** A company's contacts, with the consent record that decides whether each may be emailed. */
export function Contacts({ companyId }: { companyId: string }) {
  const { data, error, reload } = useApi<Contact[]>(`/v1/companies/${companyId}/contacts`);
  const sender = useApi<SenderProfile>("/v1/settings/sender-profile");
  const [editing, setEditing] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  async function act(fn: () => Promise<unknown>) {
    try {
      await fn();
      setActionError(null);
      setEditing(null);
      setAdding(false);
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "Request failed");
    }
    await reload();
  }

  return (
    <section className="mt-6">
      <div className="mb-2 flex items-center justify-between">
        <h3 className="text-sm font-semibold">Contacts</h3>
        <button className="btn" onClick={() => setAdding(!adding)}>{adding ? "Cancel" : "Add contact"}</button>
      </div>
      <ErrorNote message={error ?? actionError} />
      {adding && (
        <form
          className="mb-3 grid gap-2 rounded-md bg-paper p-3 md:grid-cols-2"
          onSubmit={(e) => {
            e.preventDefault();
            const body = Object.fromEntries(new FormData(e.currentTarget));
            void act(() => post(`/v1/companies/${companyId}/contacts`, body));
          }}
        >
          <input name="full_name" className="input" placeholder="Name or “General office”" required maxLength={255} />
          <input name="email" type="email" className="input" placeholder="Email" required />
          <input name="role_title" className="input" placeholder="Role (optional)" maxLength={255} />
          <button className="btn btn-primary">Save contact</button>
        </form>
      )}
      <div className="card divide-y divide-line">
        {data?.length === 0 && <Empty>No contacts. Research the company to find its general mailbox, or add one.</Empty>}
        {data?.map((c) => (
          <div key={c.id} className="px-4 py-3 text-sm">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <span className="font-medium">{c.full_name}</span>
                <span className="text-ink-soft"> · {c.email || "no email"}</span>
              </div>
              <Badge value={c.consent_status} />
            </div>
            <div className={`mt-1 text-xs ${c.blocked_reason ? "text-warn" : "text-brand-dark"}`}>
              {c.blocked_reason || `May be emailed: ${human(c.consent_basis)}${c.consent_expires_at ? `, until ${when(c.consent_expires_at)}` : ""}`}
            </div>
            <div className="mt-2 flex gap-2">
              {c.consent_status !== "suppressed" && (
                <button className="btn" onClick={() => setEditing(editing === c.id ? null : c.id)}>
                  {c.consent_status === "granted" ? "Change basis" : "Record basis for contact"}
                </button>
              )}
              {c.consent_status !== "suppressed" && (
                <button
                  className="btn btn-danger"
                  onClick={() => window.confirm("Stop all email to this address? This cannot be undone here.") && act(() => post(`/v1/contacts/${c.id}/suppress`, {}))}
                >
                  Do not email
                </button>
              )}
            </div>
            {editing === c.id && sender.data && (
              <ConsentForm contact={c} bases={sender.data.consent_bases} onDone={() => act(async () => {})} />
            )}
          </div>
        ))}
      </div>
    </section>
  );
}
