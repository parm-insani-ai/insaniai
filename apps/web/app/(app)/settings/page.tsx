"use client";

import { useState, type FormEvent } from "react";
import { api, patch, post, useApi } from "@/lib/api";
import type { Overview, SenderProfile, User, Weights } from "@/lib/types";
import { Badge, Empty, ErrorNote, Field, PageHeader, human } from "@/components/ui";

const ROLES = ["admin", "operator", "business_dev", "procurement", "read_only"];

type AuditEntry = { at: string; action: string; actor: string; entity_type: string; note: string };

function AuditLog() {
  const [filter, setFilter] = useState("");
  const { data, error } = useApi<{ total: number; items: AuditEntry[] }>(
    `/v1/audit-log?limit=50${filter ? `&action=${encodeURIComponent(filter)}` : ""}`,
  );
  return (
    <div className="card overflow-x-auto">
      <div className="flex items-center gap-2 border-b border-line p-3">
        <select className="input w-56" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Activity filter">
          <option value="">Everything</option>
          <option value="approval.">Approvals</option>
          <option value="communication.">Outreach messages</option>
          <option value="consent.">Consent and unsubscribes</option>
          <option value="procurement.">Requests for quotes</option>
          <option value="fee.">Fees</option>
          <option value="user.">Users</option>
          <option value="company.merged">Merges</option>
        </select>
        <span className="text-xs text-ink-faint">{data ? `${data.total} entries; newest 50 shown. Entries cannot be edited or deleted.` : ""}</span>
      </div>
      <ErrorNote message={error} />
      <table className="w-full">
        <tbody className="divide-y divide-line">
          {data?.items.map((e, i) => (
            <tr key={i}>
              <td className="td whitespace-nowrap text-ink-soft">{new Date(e.at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}</td>
              <td className="td">{e.actor}</td>
              <td className="td font-medium">{e.action}</td>
              <td className="td text-ink-soft">{e.note}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

type Autopilot = { enabled: boolean; research_dollars_per_day: number; min_project_value: number };

function AutopilotEditor({ canEdit }: { canEdit: boolean }) {
  const { data, error, reload } = useApi<Autopilot>("/v1/settings/autopilot");
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  if (!data) return <ErrorNote message={error} />;
  return (
    <form
      className="card p-4"
      key={JSON.stringify(data)}
      onSubmit={async (e) => {
        e.preventDefault();
        const f = new FormData(e.currentTarget);
        try {
          await api("/v1/settings/autopilot", { method: "PUT", body: JSON.stringify({
            enabled: f.get("enabled") === "on",
            research_dollars_per_day: Number(f.get("research_dollars_per_day")) || 0,
            min_project_value: Number(f.get("min_project_value")) || 0,
          }) });
          setSaveError(null);
          setSaved(true);
          await reload();
        } catch (err) {
          setSaved(false);
          setSaveError(err instanceof Error ? err.message : "Could not save");
        }
      }}
    >
      <ErrorNote message={saveError} />
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" name="enabled" defaultChecked={data.enabled} disabled={!canEdit} />
        Run every day: refresh projects and companies, merge exact duplicates, work out and rank opportunities
      </label>
      <div className="mt-3 grid gap-3 md:grid-cols-2">
        <label className="block"><span className="label">Research budget per day ($, 0 = none)</span><input name="research_dollars_per_day" className="input" inputMode="decimal" defaultValue={data.research_dollars_per_day} disabled={!canEdit} /></label>
        <label className="block"><span className="label">Work out opportunities for projects worth at least ($)</span><input name="min_project_value" className="input" inputMode="numeric" defaultValue={data.min_project_value} disabled={!canEdit} /></label>
      </div>
      <p className="mt-3 text-xs text-ink-faint">
        Autopilot never contacts anyone and never approves anything. It needs the agent worker window to be running.
        Research spends real money (about $0.40 per company) and only runs if an AI key is set.
      </p>
      {canEdit && <div className="mt-3"><button className="btn btn-primary">Save autopilot settings</button>{saved && <span className="ml-2 text-xs text-brand-dark">Saved</span>}</div>}
    </form>
  );
}

function SenderEditor({ canEdit }: { canEdit: boolean }) {
  const { data, error, reload } = useApi<SenderProfile>("/v1/settings/sender-profile");
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  if (!data) return <ErrorNote message={error} />;

  async function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    try {
      await api("/v1/settings/sender-profile", { method: "PUT", body: JSON.stringify(Object.fromEntries(new FormData(e.currentTarget))) });
      setSaveError(null);
      setSaved(true);
      await reload();
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : "Could not save");
    }
  }

  return (
    <form onSubmit={save} className="card p-4" key={JSON.stringify(data)}>
      <ErrorNote message={saveError} />
      <div className="grid gap-3 md:grid-cols-2">
        <label className="block"><span className="label">Legal business name</span><input name="legal_name" className="input" defaultValue={data.legal_name} disabled={!canEdit} maxLength={255} /></label>
        <label className="block"><span className="label">Reply email</span><input name="reply_email" type="email" className="input" defaultValue={data.reply_email} disabled={!canEdit} /></label>
        <label className="block"><span className="label">Mailing address</span><input name="mailing_address" className="input" defaultValue={data.mailing_address} disabled={!canEdit} maxLength={500} /></label>
        <label className="block"><span className="label">Phone (optional)</span><input name="phone" className="input" defaultValue={data.phone} disabled={!canEdit} maxLength={64} /></label>
      </div>
      <p className="mt-3 text-xs text-ink-faint">
        Canadian anti-spam law requires every commercial email to say who sent it and give a mailing address, so
        these are added to the end of every message. No outreach can be drafted until the first three are filled in.
      </p>
      <p className="mt-1 text-xs text-ink-faint">
        Sending: {data.email_provider === "mock" || !data.external_actions_enabled
          ? "the system does not send email. Approved messages are sent by you from your own email, then marked as sent."
          : `ON. Approving a message sends it immediately through ${data.email_provider.toUpperCase()}.`}
      </p>
      {!data.unsubscribe_link_public && (
        <p className="mt-1 text-xs text-warn">
          This server is not reachable from the internet, so messages offer unsubscribing by reply only (no
          one-click link). You must act on any “unsubscribe” reply yourself: record it under Outreach.
        </p>
      )}
      {canEdit && (
        <div className="mt-3 flex items-center gap-2">
          <button className="btn btn-primary">Save sender details</button>
          {!data.complete && <span className="text-xs text-warn">Incomplete</span>}
          {saved && data.complete && <span className="text-xs text-brand-dark">Saved</span>}
        </div>
      )}
    </form>
  );
}

function WeightsEditor({ canEdit }: { canEdit: boolean }) {
  const { data, error, reload } = useApi<Weights>("/v1/settings/matching-weights");
  const [draft, setDraft] = useState<Record<string, string> | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  if (!data) return <ErrorNote message={error} />;
  const values = draft ?? Object.fromEntries(Object.entries(data.weights).map(([k, v]) => [k, String(v)]));
  const total = Object.values(values).reduce((sum, v) => sum + (Number(v) || 0), 0);

  async function save(weights: Record<string, number>) {
    try {
      await api("/v1/settings/matching-weights", { method: "PUT", body: JSON.stringify({ weights }) });
      setDraft(null);
      setSaveError(null);
      setNote("Saved. Run “opportunity matching” on the Agents page to re-rank existing opportunities.");
      await reload();
    } catch (e) {
      setSaveError(e instanceof Error ? e.message : "Could not save");
    }
  }

  return (
    <div className="card p-4">
      <ErrorNote message={saveError} />
      <div className="grid grid-cols-2 gap-3 md:grid-cols-6">
        {Object.keys(data.defaults).map((k) => (
          <label key={k} className="block">
            <span className="label">{data.labels[k]}</span>
            <input
              className="input"
              inputMode="numeric"
              disabled={!canEdit}
              value={values[k]}
              onChange={(e) => setDraft({ ...values, [k]: e.target.value.replace(/[^0-9]/g, "").slice(0, 3) })}
            />
            <span className="text-xs text-ink-faint">
              {total ? Math.round(((Number(values[k]) || 0) / total) * 100) : 0}% · default {data.defaults[k]}
            </span>
          </label>
        ))}
      </div>
      <p className="mt-3 text-xs text-ink-faint">
        Each company gets 0–1 on every factor; the score is the weighted average. A factor we have no data for
        counts as zero, and “evidence” on each match shows how much of the score rests on known facts.
      </p>
      {canEdit && (
        <div className="mt-3 flex items-center gap-2">
          <button
            className="btn btn-primary"
            disabled={!draft}
            onClick={() => save(Object.fromEntries(Object.entries(values).map(([k, v]) => [k, Number(v) || 0])))}
          >
            Save weights
          </button>
          <button className="btn" onClick={() => save({})}>Reset to defaults</button>
          {note && <span className="text-xs text-brand-dark">{note}</span>}
        </div>
      )}
    </div>
  );
}

export default function SettingsPage() {
  const me = useApi<User>("/v1/auth/me");
  const overview = useApi<Overview>("/v1/overview");
  const isAdmin = me.data?.role === "admin";
  const users = useApi<User[]>(isAdmin ? "/v1/users" : null);
  const [error, setError] = useState<string | null>(null);
  const [passwordNote, setPasswordNote] = useState<string | null>(null);

  async function change(id: string, body: unknown) {
    try {
      await patch(`/v1/users/${id}`, body);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not save");
    }
    await users.reload();
  }

  async function add(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    try {
      await post("/v1/users", Object.fromEntries(new FormData(form)));
      form.reset();
      setError(null);
      await users.reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create user");
    }
  }

  const o = overview.data;
  return (
    <>
      <PageHeader title="Settings" />
      <ErrorNote message={error ?? users.error} />

      <h2 className="mb-2 text-sm font-semibold">Data sources</h2>
      <div className="card grid grid-cols-2 gap-4 p-4 md:grid-cols-3">
        <Field label="Default development source">{o ? human(o.development_source) : "…"}</Field>
        <Field label="Default business source">{o ? human(o.business_source) : "…"}</Field>
        <Field label="External actions">Disabled</Field>
        <Field label="AI research">
          {o ? (o.research_configured ? `Ready (${o.research_model})` : "No AI key on the server") : "…"}
        </Field>
      </div>
      <p className="mt-2 text-xs text-ink-faint">
        Defaults are set on the server (apps/api/.env). A discovery run can name its source on the Agents page.
      </p>

      <h2 className="mb-2 mt-8 text-sm font-semibold">Autopilot</h2>
      <AutopilotEditor canEdit={isAdmin} />

      <h2 className="mb-2 mt-8 text-sm font-semibold">Outreach sender details</h2>
      <SenderEditor canEdit={isAdmin} />

      <h2 className="mb-2 mt-8 text-sm font-semibold">Match ranking weights</h2>
      <WeightsEditor canEdit={isAdmin} />

      {isAdmin && (
        <>
          <h2 className="mb-2 mt-8 text-sm font-semibold">Activity log</h2>
          <AuditLog />
        </>
      )}

      <h2 className="mb-2 mt-8 text-sm font-semibold">Your password</h2>
      <form
        className="card grid items-end gap-3 p-4 md:grid-cols-3"
        onSubmit={async (e) => {
          e.preventDefault();
          const form = e.currentTarget;
          try {
            await post("/v1/auth/change-password", Object.fromEntries(new FormData(form)));
            form.reset();
            setError(null);
            setPasswordNote("Password changed. Other devices have been signed out.");
          } catch (err) {
            setPasswordNote(null);
            setError(err instanceof Error ? err.message : "Could not change password");
          }
        }}
      >
        <label className="block"><span className="label">Current password</span><input name="current_password" type="password" className="input" required autoComplete="current-password" /></label>
        <label className="block"><span className="label">New password (12+)</span><input name="new_password" type="password" className="input" required minLength={12} autoComplete="new-password" /></label>
        <div><button className="btn">Change password</button>{passwordNote && <span className="ml-2 text-xs text-brand-dark">{passwordNote}</span>}</div>
      </form>

      <h2 className="mb-2 mt-8 text-sm font-semibold">Users</h2>
      {!isAdmin && me.data && <div className="card"><Empty>Only an administrator can manage users.</Empty></div>}
      {isAdmin && (
        <>
          <div className="card overflow-x-auto">
            <table className="w-full">
              <thead className="border-b border-line">
                <tr><th className="th">Name</th><th className="th">Email</th><th className="th">Role</th><th className="th">Status</th><th className="th" /></tr>
              </thead>
              <tbody className="divide-y divide-line">
                {users.data?.map((u) => {
                  const self = u.id === me.data?.id;
                  return (
                    <tr key={u.id}>
                      <td className="td font-medium">{u.name}{self && <span className="text-ink-faint"> (you)</span>}</td>
                      <td className="td text-ink-soft">{u.email}</td>
                      <td className="td">
                        <select
                          className="input w-40"
                          value={u.role}
                          disabled={self}
                          aria-label={`Role for ${u.name}`}
                          onChange={(e) => change(u.id, { role: e.target.value })}
                        >
                          {ROLES.map((r) => <option key={r} value={r}>{human(r)}</option>)}
                        </select>
                      </td>
                      <td className="td"><Badge value={u.is_active ? "active" : "deactivated"} tone={u.is_active ? "good" : "bad"} /></td>
                      <td className="td text-right">
                        {!self && (
                          <button
                            className="btn mr-2"
                            onClick={async () => {
                              const pw = window.prompt(`New password for ${u.name} (12 or more characters). This also unlocks the account and signs them out.`);
                              if (!pw) return;
                              try {
                                await post(`/v1/users/${u.id}/reset-password`, { new_password: pw });
                                setError(null);
                                setPasswordNote(`Password reset for ${u.name}.`);
                              } catch (err) {
                                setError(err instanceof Error ? err.message : "Could not reset");
                              }
                            }}
                          >
                            Reset password
                          </button>
                        )}
                        {!self && (
                          <button className={`btn ${u.is_active ? "btn-danger" : ""}`} onClick={() => change(u.id, { is_active: !u.is_active })}>
                            {u.is_active ? "Deactivate" : "Reactivate"}
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <form onSubmit={add} className="card mt-3 grid items-end gap-3 p-4 md:grid-cols-5">
            <label className="block"><span className="label">Name</span><input name="name" className="input" required maxLength={255} /></label>
            <label className="block"><span className="label">Email</span><input name="email" type="email" className="input" required /></label>
            <label className="block"><span className="label">Password (12+)</span><input name="password" type="password" className="input" required minLength={12} autoComplete="new-password" /></label>
            <label className="block">
              <span className="label">Role</span>
              <select name="role" className="input" defaultValue="operator">
                {ROLES.map((r) => <option key={r} value={r}>{human(r)}</option>)}
              </select>
            </label>
            <button className="btn btn-primary">Add user</button>
          </form>
        </>
      )}
    </>
  );
}
