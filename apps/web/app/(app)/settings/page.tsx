"use client";

import { useState, type FormEvent } from "react";
import { patch, post, useApi } from "@/lib/api";
import type { Overview, User } from "@/lib/types";
import { Badge, Empty, ErrorNote, Field, PageHeader, human } from "@/components/ui";

const ROLES = ["admin", "operator", "business_dev", "procurement", "read_only"];

export default function SettingsPage() {
  const me = useApi<User>("/v1/auth/me");
  const overview = useApi<Overview>("/v1/overview");
  const isAdmin = me.data?.role === "admin";
  const users = useApi<User[]>(isAdmin ? "/v1/users" : null);
  const [error, setError] = useState<string | null>(null);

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
