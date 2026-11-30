import type { ReactNode } from "react";
import type { PublicRfq } from "@/lib/procurement";

/** Frame for pages opened from a secure link by people with no account. */
export function PublicPage({ children }: { children: ReactNode }) {
  return (
    <div className="mx-auto max-w-2xl px-4 py-10">
      <div className="mb-6 text-lg font-semibold tracking-tight">insani<span className="text-brand">.</span></div>
      {children}
      <p className="mt-10 text-xs text-ink-faint">This page was opened from a private link. Do not forward it.</p>
    </div>
  );
}

export function RfqBody({ r }: { r: PublicRfq }) {
  const closes = r.submission_deadline
    ? new Date(r.submission_deadline).toLocaleString(undefined, { dateStyle: "full", timeStyle: "short" })
    : "not set";
  return (
    <div className="card p-5">
      <h1 className="text-lg font-semibold">{r.title}</h1>
      <p className="mt-1 text-sm text-ink-soft">{r.trade} · {r.project_name}{r.project_address ? ` · ${r.project_address}` : ""}</p>
      <h2 className="label mt-5">Scope of work</h2>
      <p className="whitespace-pre-wrap text-sm">{r.scope_summary}</p>
      <h2 className="label mt-5">What every bid must include</h2>
      <p className="whitespace-pre-wrap text-sm">{r.requirements_text}</p>
      <h2 className="label mt-5">Bids close</h2>
      <p className="text-sm font-medium">{closes}</p>
    </div>
  );
}
