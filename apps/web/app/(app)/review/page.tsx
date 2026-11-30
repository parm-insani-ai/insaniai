"use client";

import { useState } from "react";
import { post, useApi } from "@/lib/api";
import type { Duplicate, DuplicateSide, Page } from "@/lib/types";
import { Badge, Empty, ErrorNote, PageHeader, when } from "@/components/ui";

function Side({ side, onKeep, busy }: { side: DuplicateSide; onKeep: () => void; busy: boolean }) {
  return (
    <div className="rounded-md border border-line p-3">
      <div className="font-medium">{side.name}</div>
      <div className="mt-0.5 text-sm text-ink-soft">{side.detail}</div>
      <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-ink-faint">
        <Badge value={side.confidence} />
        <span>{side.evidence_count} evidence row{side.evidence_count === 1 ? "" : "s"}</span>
        <span>added {when(side.created_at)}</span>
      </div>
      <button className="btn mt-3" disabled={busy} onClick={onKeep}>Keep this one, merge the other into it</button>
    </div>
  );
}

function Pair({ d, onDone }: { d: Duplicate; onDone: () => void }) {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function act(path: string, body?: unknown) {
    setBusy(true);
    try {
      await post(`/v1/duplicates/${d.id}/${path}`, body);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Request failed");
    }
    setBusy(false);
    onDone();
  }

  return (
    <div className="card p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="text-sm">
          <span className="font-semibold capitalize">{d.entity_type}</span>
          <span className="text-ink-soft"> · {d.reason} · match {Math.round(Number(d.score) * 100)}%</span>
        </div>
        <button className="btn" disabled={busy} onClick={() => act("dismiss")}>Not the same — dismiss</button>
      </div>
      <div className="grid gap-3 md:grid-cols-2">
        <Side side={d.a} busy={busy} onKeep={() => act("merge", { keep: d.a.id })} />
        <Side side={d.b} busy={busy} onKeep={() => act("merge", { keep: d.b.id })} />
      </div>
      <div className="mt-2"><ErrorNote message={error} /></div>
    </div>
  );
}

export default function ReviewPage() {
  const { data, error, loading, reload } = useApi<Page<Duplicate>>("/v1/duplicates?limit=50");
  const [bulk, setBulk] = useState<string | null>(null);
  const [bulkError, setBulkError] = useState<string | null>(null);

  async function mergeExact() {
    setBulk("Working…");
    try {
      const r = await post<{ merged: number; skipped: number }>("/v1/duplicates/merge-exact");
      setBulk(`Merged ${r.merged} pair(s)${r.skipped ? `, ${r.skipped} could not be merged automatically` : ""}.`);
      setBulkError(null);
    } catch (e) {
      setBulk(null);
      setBulkError(e instanceof Error ? e.message : "Request failed");
    }
    await reload();
  }
  return (
    <>
      <PageHeader
        title="Data review"
        sub="Records that may describe the same thing. Nothing is merged without your decision."
      >
        <button className="btn" onClick={mergeExact} title="Company pairs whose names differ only by words like Construction, Contracting or Ltd">
          Merge all 100% company name matches
        </button>
      </PageHeader>
      <ErrorNote message={error ?? bulkError} />
      {bulk && <div role="status" className="mb-4 rounded-md bg-brand-tint px-3 py-2 text-sm text-brand-dark">{bulk}</div>}
      <div className="space-y-3">
        {loading && <div className="card"><Empty>Loading…</Empty></div>}
        {data?.items.length === 0 && (
          <div className="card"><Empty>No possible duplicates waiting.</Empty></div>
        )}
        {data?.items.map((d) => <Pair key={d.id} d={d} onDone={reload} />)}
        {data && data.total > data.items.length && (
          <p className="text-xs text-ink-faint">Showing {data.items.length} of {data.total}. Resolve these to see more.</p>
        )}
      </div>
      <p className="mt-4 text-xs text-ink-faint">
        Merging keeps the chosen record’s values, moves the other record’s evidence onto it, and remembers the
        decision so discovery does not recreate the merged record. Dismissed pairs are not raised again.
      </p>
    </>
  );
}
