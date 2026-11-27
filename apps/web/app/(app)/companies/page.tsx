"use client";

import { useEffect, useState, type FormEvent } from "react";
import { patch, post, useApi } from "@/lib/api";
import { csvToCompanies, type CompanyRow } from "@/lib/csv";
import type { Company, ImportResult, Page } from "@/lib/types";
import { Badge, Drawer, Empty, ErrorNote, Field, PageHeader, Pager, human } from "@/components/ui";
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

function ImportDrawer({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const [parsed, setParsed] = useState<{ rows: CompanyRow[]; ignoredColumns: string[] } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ImportResult | null>(null);
  const [busy, setBusy] = useState(false);

  function read(text: string) {
    setResult(null);
    try {
      setParsed(csvToCompanies(text));
      setError(null);
    } catch (e) {
      setParsed(null);
      setError(e instanceof Error ? e.message : "Could not read the file");
    }
  }

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!parsed) return;
    const f = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>;
    setBusy(true);
    try {
      setResult(
        await post<ImportResult>("/v1/companies/import", {
          source_url: f.source_url || null,
          publisher: f.publisher || "",
          rows: parsed.rows,
        }),
      );
      setError(null);
      onDone();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Import failed");
    }
    setBusy(false);
  }

  return (
    <Drawer title="Import companies" onClose={onClose}>
      <form onSubmit={submit} className="space-y-4">
        <ErrorNote message={error} />
        <p className="text-sm text-ink-soft">
          A CSV file with a header row. Required column: <code>legal_name</code>. Optional:{" "}
          <code>operating_name, trades, website, city, province, public_email, public_phone</code>. Separate
          several trades with a semicolon.
        </p>
        <label className="block">
          <span className="label">CSV file</span>
          <input
            type="file"
            accept=".csv,text/csv"
            className="text-sm"
            onChange={async (e) => {
              const file = e.target.files?.[0];
              if (file) read(await file.text());
            }}
          />
        </label>
        <label className="block">
          <span className="label">…or paste CSV</span>
          <textarea name="csv" className="input h-28 font-mono text-xs" onChange={(e) => e.target.value.trim() && read(e.target.value)} />
        </label>
        {parsed && (
          <div className="rounded-md bg-paper px-3 py-2 text-sm">
            {parsed.rows.length} compan{parsed.rows.length === 1 ? "y" : "ies"} ready. First: {parsed.rows[0].legal_name}
            {parsed.ignoredColumns.length > 0 && (
              <div className="text-xs text-ink-faint">Ignored columns: {parsed.ignoredColumns.join(", ")}</div>
            )}
          </div>
        )}
        <label className="block">
          <span className="label">Where is this list from? (web address)</span>
          <input name="source_url" type="url" className="input" placeholder="https://…" maxLength={1000} />
        </label>
        <label className="block">
          <span className="label">Publisher</span>
          <input name="publisher" className="input" maxLength={255} placeholder="e.g. the association or directory name" />
        </label>
        <p className="text-xs text-ink-faint">
          With a source address, records are stored as “reported” with evidence. Without one they are stored as
          “inferred”. Only import lists you are permitted to use. Importing does not contact anyone.
        </p>
        <button className="btn btn-primary" disabled={!parsed || busy}>{busy ? "Importing…" : "Import"}</button>
        {result && (
          <div role="status" className="rounded-md bg-brand-tint px-3 py-2 text-sm text-brand-dark">
            Created {result.created}, updated {result.updated}, stored as “{result.confidence}”.
            {result.duplicates_flagged > 0 && ` ${result.duplicates_flagged} possible duplicate(s) sent to Data review.`}
            {result.unknown_trades.length > 0 && ` Trades not recognised and skipped: ${result.unknown_trades.join(", ")}.`}
          </div>
        )}
      </form>
    </Drawer>
  );
}

const LIMIT = 50;

export default function CompaniesPage() {
  const [q, setQ] = useState("");
  const [offset, setOffset] = useState(0);
  const [open, setOpen] = useState<string | null>(null);
  const [importing, setImporting] = useState(false);
  useEffect(() => setOffset(0), [q]);
  const { data, error, loading, reload } = useApi<Page<Company>>(
    `/v1/companies?limit=${LIMIT}&offset=${offset}&q=${encodeURIComponent(q)}`,
  );
  return (
    <>
      <PageHeader title="Companies" sub={data ? `${data.total} record${data.total === 1 ? "" : "s"}` : undefined}>
        <input className="input w-56" placeholder="Search name" value={q} onChange={(e) => setQ(e.target.value)} />
        <button className="btn btn-primary" onClick={() => setImporting(true)}>Import</button>
      </PageHeader>
      <ErrorNote message={error} />
      <div className="card overflow-x-auto">
        {loading && <Empty>Loading…</Empty>}
        {data?.items.length === 0 && <Empty>No companies match. Run business discovery from Agents, or import your own list.</Empty>}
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
        {data && <Pager offset={offset} limit={LIMIT} total={data.total} onChange={setOffset} />}
      </div>
      {importing && <ImportDrawer onClose={() => setImporting(false)} onDone={reload} />}
      {open && <Detail id={open} onClose={() => setOpen(null)} onChanged={reload} />}
    </>
  );
}
