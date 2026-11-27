"use client";

import { useState, type FormEvent } from "react";
import { post, useApi } from "@/lib/api";
import type { Development, Page } from "@/lib/types";
import { Badge, Drawer, Empty, ErrorNote, Field, PageHeader, human, when } from "@/components/ui";
import { EvidenceList } from "@/components/EvidenceList";

const money = (v: string | null) =>
  v == null ? null : Number(v).toLocaleString("en-CA", { style: "currency", currency: "CAD", maximumFractionDigits: 0 });

export default function DevelopmentsPage() {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<Development | null>(null);
  const [adding, setAdding] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const { data, error, loading, reload } = useApi<Page<Development>>(
    `/v1/developments?limit=200&q=${encodeURIComponent(q)}`,
  );

  async function add(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = Object.fromEntries(new FormData(e.currentTarget));
    try {
      await post("/v1/developments", f);
      setAdding(false);
      setFormError(null);
      await reload();
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Could not save");
    }
  }

  return (
    <>
      <PageHeader title="Developments" sub={data ? `${data.total} record${data.total === 1 ? "" : "s"}` : undefined}>
        <input className="input w-56" placeholder="Search name or address" value={q} onChange={(e) => setQ(e.target.value)} />
        <button className="btn btn-primary" onClick={() => setAdding(true)}>Add</button>
      </PageHeader>
      <ErrorNote message={error} />
      <div className="card overflow-x-auto">
        {loading && <Empty>Loading…</Empty>}
        {data?.items.length === 0 && <Empty>No developments. Run development discovery from Agents, or add one.</Empty>}
        {!!data?.items.length && (
          <table className="w-full">
            <thead className="border-b border-line">
              <tr>
                <th className="th">Name</th><th className="th">Address</th><th className="th">Type</th>
                <th className="th">Status</th><th className="th">Confidence</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {data.items.map((d) => (
                <tr key={d.id} className="cursor-pointer hover:bg-paper" onClick={() => setOpen(d)}>
                  <td className="td font-medium">{d.name}</td>
                  <td className="td text-ink-soft">{d.address || "—"}</td>
                  <td className="td text-ink-soft">{human(d.development_type)}</td>
                  <td className="td"><Badge value={d.status} tone="plain" /></td>
                  <td className="td"><Badge value={d.confidence} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {open && (
        <Drawer title={open.name} onClose={() => setOpen(null)}>
          <div className="grid grid-cols-2 gap-4">
            <Field label="Address">{open.address || "—"}</Field>
            <Field label="Type">{human(open.development_type)}</Field>
            <Field label="Status">{human(open.status)}</Field>
            <Field label="Confidence"><Badge value={open.confidence} /></Field>
            <Field label="Units">{open.residential_units ?? "Unknown"}</Field>
            <Field label="Floors">{open.floors ?? "Unknown"}</Field>
            <Field label="Estimated value">
              {open.estimated_project_value_low
                ? `${money(open.estimated_project_value_low)} – ${money(open.estimated_project_value_high)}`
                : "Unknown"}
            </Field>
            <Field label="Planning">{human(open.planning_application_status)}</Field>
            <Field label="Building permit">{human(open.building_permit_status)}</Field>
            <Field label="Last verified">{when(open.last_verified_at)}</Field>
          </div>
          <EvidenceList entityType="development" entityId={open.id} />
        </Drawer>
      )}

      {adding && (
        <Drawer title="Add development" onClose={() => setAdding(false)}>
          <form onSubmit={add} className="space-y-4">
            <ErrorNote message={formError} />
            <label className="block"><span className="label">Name</span><input name="name" className="input" required maxLength={500} /></label>
            <label className="block"><span className="label">Address</span><input name="address" className="input" maxLength={500} /></label>
            <label className="block"><span className="label">Type</span><input name="development_type" className="input" maxLength={100} placeholder="e.g. residential" /></label>
            <p className="text-xs text-ink-faint">Records entered by hand have no source, so they are stored as “inferred”.</p>
            <button className="btn btn-primary">Save</button>
          </form>
        </Drawer>
      )}
    </>
  );
}
