"use client";

import { useState } from "react";
import { patch, useApi } from "@/lib/api";
import type { Company, Page } from "@/lib/types";
import { Badge, Drawer, Empty, ErrorNote, Field, PageHeader, human } from "@/components/ui";
import { EvidenceList } from "@/components/EvidenceList";

const STATUSES = ["discovered", "researched", "contacted", "interested", "qualified", "active_participant", "inactive", "do_not_contact"];

function Detail({ id, onClose, onChanged }: { id: string; onClose: () => void; onChanged: () => void }) {
  const { data: c, error, reload } = useApi<Company>(`/v1/companies/${id}`);
  const [saveError, setSaveError] = useState<string | null>(null);

  async function setStatus(participation_status: string) {
    try {
      await patch(`/v1/companies/${id}`, { participation_status });
      setSaveError(null);
      await reload();
      onChanged();
    } catch (e) {
      setSaveError(e instanceof Error ? e.message : "Could not save");
    }
  }

  return (
    <Drawer title={c?.legal_name ?? "Company"} onClose={onClose}>
      <ErrorNote message={error ?? saveError} />
      {c && (
        <>
          <div className="grid grid-cols-2 gap-4">
            <Field label="Operating name">{c.operating_name || "—"}</Field>
            <Field label="Location">{[c.city, c.province].filter(Boolean).join(", ") || "—"}</Field>
            <Field label="Website">{c.website || "—"}</Field>
            <Field label="Public email">{c.public_email || "—"}</Field>
            <Field label="Public phone">{c.public_phone || "—"}</Field>
            <Field label="Data confidence"><Badge value={c.verification_status} /></Field>
            <Field label="Participation status">
              <select className="input" value={c.participation_status} onChange={(e) => setStatus(e.target.value)}>
                {[...new Set([c.participation_status, ...STATUSES])].map((s) => (
                  <option key={s} value={s}>{human(s)}</option>
                ))}
              </select>
            </Field>
            <Field label="Capabilities (unverified)">
              <div className="flex flex-wrap gap-1">
                {c.capabilities?.length
                  ? c.capabilities.map((k) => <Badge key={k.id} value={k.name} tone="plain" />)
                  : "—"}
              </div>
            </Field>
          </div>
          <EvidenceList entityType="company" entityId={c.id} />
        </>
      )}
    </Drawer>
  );
}

export default function CompaniesPage() {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const { data, error, loading, reload } = useApi<Page<Company>>(
    `/v1/companies?limit=200&q=${encodeURIComponent(q)}`,
  );
  return (
    <>
      <PageHeader title="Companies" sub={data ? `${data.total} record${data.total === 1 ? "" : "s"}` : undefined}>
        <input className="input w-56" placeholder="Search name" value={q} onChange={(e) => setQ(e.target.value)} />
      </PageHeader>
      <ErrorNote message={error} />
      <div className="card overflow-x-auto">
        {loading && <Empty>Loading…</Empty>}
        {data?.items.length === 0 && <Empty>No companies. Run business discovery from Agents.</Empty>}
        {!!data?.items.length && (
          <table className="w-full">
            <thead className="border-b border-line">
              <tr>
                <th className="th">Legal name</th><th className="th">City</th>
                <th className="th">Participation</th><th className="th">Confidence</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {data.items.map((c) => (
                <tr key={c.id} className="cursor-pointer hover:bg-paper" onClick={() => setOpen(c.id)}>
                  <td className="td font-medium">{c.legal_name}</td>
                  <td className="td text-ink-soft">{c.city || "—"}</td>
                  <td className="td"><Badge value={c.participation_status} /></td>
                  <td className="td"><Badge value={c.verification_status} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      {open && <Detail id={open} onClose={() => setOpen(null)} onChanged={reload} />}
    </>
  );
}
