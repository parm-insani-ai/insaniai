"use client";

import type { ReactNode } from "react";

const TONES: Record<string, string> = {
  good: "bg-brand-tint text-brand-dark",
  warn: "bg-warn-tint text-warn",
  bad: "bg-bad-tint text-bad",
  plain: "bg-paper text-ink-soft border border-line",
};

const STATUS_TONE: Record<string, keyof typeof TONES> = {
  succeeded: "good", approved: "good", researched: "good", no_match: "warn", error: "bad",
  sent: "good", granted: "good", issued: "good", buyer_approved: "good", awaiting_buyer: "warn", closed: "plain", submitted: "good", declined: "bad", opened: "plain", invited: "plain", draft: "plain", collected: "good", earned: "good", invoiced: "warn", agreed: "warn", interested: "good", pending_approval: "warn", suppressed: "bad", withdrawn: "bad", none: "plain", verified: "good", confirmed: "good", active_participant: "good",
  queued: "plain", running: "warn", pending: "warn", blocked_awaiting_approval: "warn",
  inferred: "warn", estimated: "warn", reported: "plain",
  failed: "bad", rejected: "bad", expired: "bad", budget_exceeded: "bad", cancelled: "bad",
};

export const human = (s: string) => (s ? s.replace(/_/g, " ") : "—");

export function Badge({ value, tone }: { value: string; tone?: keyof typeof TONES }) {
  const t = tone ?? STATUS_TONE[value] ?? "plain";
  return (
    <span className={`inline-block whitespace-nowrap rounded px-2 py-0.5 text-xs font-medium ${TONES[t]}`}>
      {human(value)}
    </span>
  );
}

export function PageHeader({ title, sub, children }: { title: string; sub?: string; children?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-xl font-semibold">{title}</h1>
        {sub && <p className="mt-0.5 text-sm text-ink-soft">{sub}</p>}
      </div>
      <div className="flex items-center gap-2">{children}</div>
    </div>
  );
}

export function ErrorNote({ message }: { message: string | null | undefined }) {
  if (!message) return null;
  return (
    <div role="alert" className="mb-4 rounded-md border border-bad/30 bg-bad-tint px-3 py-2 text-sm text-bad">
      {message}
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="px-4 py-10 text-center text-sm text-ink-faint">{children}</div>;
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <div className="label">{label}</div>
      <div className="text-sm">{children}</div>
    </div>
  );
}

export function Drawer({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  return (
    <div className="fixed inset-0 z-20 flex justify-end bg-ink/30" onClick={onClose}>
      <aside
        className="h-full w-full max-w-xl overflow-y-auto bg-white p-6 shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mb-5 flex items-start justify-between gap-4">
          <h2 className="text-lg font-semibold">{title}</h2>
          <button className="btn" onClick={onClose}>Close</button>
        </div>
        {children}
      </aside>
    </div>
  );
}

export const when = (iso: string | null | undefined) =>
  iso ? new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "—";

export function Pager({
  offset, limit, total, onChange,
}: { offset: number; limit: number; total: number; onChange: (offset: number) => void }) {
  if (total <= limit) return null;
  return (
    <div className="flex items-center justify-between border-t border-line px-4 py-2 text-sm text-ink-soft">
      <span>
        {offset + 1}–{Math.min(offset + limit, total)} of {total}
      </span>
      <span className="flex gap-2">
        <button className="btn" disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - limit))}>
          Previous
        </button>
        <button className="btn" disabled={offset + limit >= total} onClick={() => onChange(offset + limit)}>
          Next
        </button>
      </span>
    </div>
  );
}

export const money = (v: string | number | null | undefined) =>
  v == null
    ? null
    : Number(v).toLocaleString("en-CA", {
        style: "currency",
        currency: "CAD",
        // Whole dollars for estimates; exact cents whenever the amount has any.
        minimumFractionDigits: Number(v) % 1 ? 2 : 0,
        maximumFractionDigits: 2,
      });
