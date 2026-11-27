"use client";

import { useApi } from "@/lib/api";
import type { Evidence } from "@/lib/types";
import { Badge, Empty, ErrorNote, human } from "./ui";

export function EvidenceList({ entityType, entityId }: { entityType: string; entityId: string }) {
  const { data, error, loading } = useApi<Evidence[]>(
    `/v1/evidence?entity_type=${entityType}&entity_id=${entityId}`,
  );
  return (
    <section className="mt-6">
      <h3 className="mb-2 text-sm font-semibold">Evidence</h3>
      <ErrorNote message={error} />
      <div className="card divide-y divide-line">
        {loading && <Empty>Loading…</Empty>}
        {data?.length === 0 && (
          <Empty>No sourced evidence. Entered by an operator, so it stays at “inferred”.</Empty>
        )}
        {data?.map((e, i) => (
          <div key={i} className="px-4 py-2.5 text-sm">
            <div className="flex items-center justify-between gap-3">
              <span className="font-medium">{human(e.field_name)}</span>
              <Badge value={e.confidence} />
            </div>
            <div className="mt-0.5 break-words text-ink-soft">{e.extracted_value}</div>
            <div className="mt-0.5 break-all text-xs text-ink-faint">
              {e.publisher ? `${e.publisher} · ` : ""}
              {e.source_url}
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
