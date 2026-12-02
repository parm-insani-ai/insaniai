"use client";

import { useEffect, useState, type FormEvent } from "react";
import { api, post, useApi } from "@/lib/api";
import type { Development, Page } from "@/lib/types";
import { Badge, Drawer, Empty, ErrorNote, Field, PageHeader, Pager, human, money, when } from "@/components/ui";
import { EvidenceList } from "@/components/EvidenceList";
import { DevelopmentMap } from "@/components/DevelopmentMap";

const LIMIT = 50;
const MAP_LIMIT = 1000;

function BuyerBrief({ devId }: { devId: string }) {
  const state = useApi<{ buyer: string; packages: number; answered: number; authorized: number }>(`/v1/developments/${devId}/buyer-brief`);
  const [q, setQ] = useState("");
  const found = useApi<Page<{ id: string; legal_name: string }>>(q.length >= 2 ? `/v1/companies?limit=6&q=${encodeURIComponent(q)}` : null);
  const [url, setUrl] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function create(buyer_company_id: string) {
    try {
      const out = await post<{ token: string }>(`/v1/developments/${devId}/buyer-brief`, { buyer_company_id });
      setUrl(`${window.location.origin}/p/project/${out.token}`);
      setCopied(false);
      setError(null);
      setQ("");
      await state.reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not create the brief");
    }
  }

  async function addAndCreate() {
    try {
      const company = await post<{ id: string }>("/v1/companies", { legal_name: q.trim() });
      await create(company.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not add the company");
    }
  }

  return (
    <div className="mt-4 rounded-md border border-line p-3 text-sm">
      <div><strong>Developer’s project brief</strong> <span className="text-ink-soft">— one link showing every package with the firms we can bring; they tick what they want quotes on.</span></div>
      <ErrorNote message={error} />
      {state.data?.buyer && (
        <p className="mt-2 text-ink-soft">
          Developer: <strong>{state.data.buyer}</strong> · answered {state.data.answered} of {state.data.packages} package(s), {state.data.authorized} authorized for quotes.
        </p>
      )}
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <input className="input w-64" placeholder={state.data?.buyer ? "Change the developer…" : "Who is the developer? Type a name"} value={q} onChange={(e) => setQ(e.target.value)} />
        {found.data?.items.map((c) => <button key={c.id} className="btn" onClick={() => create(c.id)}>{c.legal_name}</button>)}
        {q.trim().length >= 3 && found.data && !found.data.items.some((c) => c.legal_name.toLowerCase() === q.trim().toLowerCase()) && (
          <button className="btn" onClick={addAndCreate}>Add “{q.trim()}” as a new company</button>
        )}
      </div>
      {url && (
        <div className="mt-2 rounded-md bg-brand-tint p-3">
          <div className="break-all font-mono text-xs">{url}</div>
          <button className="btn mt-2" onClick={async () => { await navigator.clipboard.writeText(url); setCopied(true); }}>{copied ? "Copied" : "Copy link"}</button>
          <span className="ml-2 text-xs text-ink-soft">Valid for 60 days. Send it to the developer yourself.</span>
        </div>
      )}
    </div>
  );
}

export default function DevelopmentsPage() {
  const [q, setQ] = useState("");
  const [order, setOrder] = useState("value");
  const [minValue, setMinValue] = useState("");
  const [offset, setOffset] = useState(0);
  const [view, setView] = useState<"table" | "map">("table");
  const [open, setOpen] = useState<Development | null>(null);
  const [adding, setAdding] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [generated, setGenerated] = useState<string | null>(null);
  useEffect(() => {
    const wanted = new URLSearchParams(window.location.search).get("open");
    if (wanted) api<Development>(`/v1/developments/${wanted}`).then(setOpen).catch(() => {});
  }, []);

  const filters = `q=${encodeURIComponent(q)}&order=${order}${minValue ? `&min_value=${Number(minValue) || 0}` : ""}`;
  useEffect(() => setOffset(0), [filters]);
  const { data, error, loading, reload } = useApi<Page<Development>>(
    `/v1/developments?limit=${LIMIT}&offset=${offset}&${filters}`,
  );

  // The map shows every located development that matches the filters, not one page.
  const [mapItems, setMapItems] = useState<Development[] | null>(null);
  const [mapError, setMapError] = useState<string | null>(null);
  useEffect(() => {
    if (view !== "map") return;
    let cancelled = false;
    setMapItems(null);
    (async () => {
      const all: Development[] = [];
      for (let o = 0; o < MAP_LIMIT; o += 200) {
        const page = await api<Page<Development>>(
          `/v1/developments?limit=200&offset=${o}&has_location=true&${filters}`,
        );
        all.push(...page.items);
        if (all.length >= page.total) break;
      }
      if (!cancelled) setMapItems(all);
    })().catch((e) => !cancelled && setMapError(e instanceof Error ? e.message : "Could not load map data"));
    return () => {
      cancelled = true;
    };
  }, [view, filters]);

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
        <input className="input w-48" placeholder="Search name or address" value={q} onChange={(e) => setQ(e.target.value)} />
        <input
          className="input w-36"
          placeholder="Min value ($)"
          inputMode="numeric"
          value={minValue}
          onChange={(e) => setMinValue(e.target.value.replace(/[^0-9]/g, ""))}
        />
        <select className="input w-36" value={order} onChange={(e) => setOrder(e.target.value)} aria-label="Sort">
          <option value="value">Highest value</option>
          <option value="recent">Newest</option>
          <option value="name">Name</option>
        </select>
        <div className="flex">
          <button className={`btn rounded-r-none ${view === "table" ? "btn-primary" : ""}`} onClick={() => setView("table")}>Table</button>
          <button className={`btn rounded-l-none border-l-0 ${view === "map" ? "btn-primary" : ""}`} onClick={() => setView("map")}>Map</button>
        </div>
        <button className="btn" onClick={() => setAdding(true)}>Add</button>
      </PageHeader>
      <ErrorNote message={error ?? mapError} />

      {view === "map" ? (
        mapItems ? (
          <>
            <DevelopmentMap items={mapItems} onSelect={setOpen} />
            {data && mapItems.length < data.total && (
              <p className="mt-1 text-xs text-ink-faint">
                {data.total - mapItems.length} matching record(s) have no coordinates and are not on the map.
              </p>
            )}
          </>
        ) : (
          <div className="card"><Empty>Loading map…</Empty></div>
        )
      ) : (
        <div className="card overflow-x-auto">
          {loading && <Empty>Loading…</Empty>}
          {data?.items.length === 0 && <Empty>No developments match. Run development discovery from Agents, or add one.</Empty>}
          {!!data?.items.length && (
            <table className="w-full">
              <thead className="border-b border-line">
                <tr>
                  <th className="th">Name</th><th className="th">Type</th><th className="th text-right">Declared value</th>
                  <th className="th text-right">Units</th><th className="th">Status</th><th className="th">Confidence</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {data.items.map((d) => (
                  <tr key={d.id} className="cursor-pointer hover:bg-paper" onClick={() => setOpen(d)}>
                    <td className="td">
                      <div className="font-medium">{d.name}</div>
                      <div className="text-xs text-ink-faint">{d.address || "Address unknown"}</div>
                    </td>
                    <td className="td text-ink-soft">{human(d.development_type)}</td>
                    <td className="td text-right tabular-nums">{money(d.estimated_project_value_high) ?? "Unknown"}</td>
                    <td className="td text-right tabular-nums">{d.residential_units ?? "—"}</td>
                    <td className="td"><Badge value={d.status} tone="plain" /></td>
                    <td className="td"><Badge value={d.confidence} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {data && <Pager offset={offset} limit={LIMIT} total={data.total} onChange={setOffset} />}
        </div>
      )}

      {open && (
        <Drawer title={open.name} onClose={() => setOpen(null)}>
          <div className="grid grid-cols-2 gap-4">
            <Field label="Address">{open.address || "Unknown"}</Field>
            <Field label="Type">{human(open.development_type)}</Field>
            <Field label="Status">{human(open.status)}</Field>
            <Field label="Confidence"><Badge value={open.confidence} /></Field>
            <Field label="Units">{open.residential_units ?? "Unknown"}</Field>
            <Field label="Floors">{open.floors ?? "Unknown"}</Field>
            <Field label="Declared value">
              {open.estimated_project_value_low == null
                ? "Unknown"
                : open.estimated_project_value_low === open.estimated_project_value_high
                  ? money(open.estimated_project_value_high)
                  : `${money(open.estimated_project_value_low)} – ${money(open.estimated_project_value_high)}`}
            </Field>
            <Field label="Planning">{open.planning_application_status ? human(open.planning_application_status) : "Unknown"}</Field>
            <Field label="Building permit">{open.building_permit_status || "Unknown"}</Field>
            <Field label="Last verified">{when(open.last_verified_at)}</Field>
          </div>
          <div className="mt-4 flex flex-wrap items-center gap-3 rounded-md border border-line p-3 text-sm">
            <a className="btn" href={`/opportunities?development=${open.id}`}>View its opportunities</a>
            <button
              className="btn"
              disabled={generated === open.id}
              onClick={async () => {
                try {
                  await post(`/v1/developments/${open.id}/opportunities`);
                  setGenerated(open.id);
                } catch (e) {
                  setFormError(e instanceof Error ? e.message : "Could not queue");
                }
              }}
            >
              {generated === open.id ? "Queued — see Agents" : "Work out trade opportunities"}
            </button>
          </div>
          <BuyerBrief devId={open.id} />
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
