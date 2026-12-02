import type { ReactNode } from "react";
import { API } from "@/lib/api";
import type { FileInfo, PublicRfq } from "@/lib/procurement";

/** Frame for pages opened from a secure link by people with no account. */
export function PublicPage({ children }: { children: ReactNode }) {
  return (
    <div className="mx-auto max-w-2xl px-4 py-10">
      <div className="mb-6 text-lg font-semibold tracking-tight">mardana<span className="text-brand">.</span></div>
      {children}
      <p className="mt-10 text-xs text-ink-faint">This page was opened from a private link. Do not forward it.</p>
    </div>
  );
}

export function FileLinks({ files, token }: { files: FileInfo[]; token: string }) {
  if (!files.length) return null;
  return (
    <ul className="space-y-1 text-sm">
      {files.map((f) => (
        <li key={f.id}>
          <a className="text-brand underline" href={`${API}/v1/public/procurement/attachments/${f.id}?token=${encodeURIComponent(token)}`}>
            {f.filename}
          </a>
          <span className="ml-2 text-xs text-ink-faint">{Math.max(1, Math.round(f.size_bytes / 1024))} KB</span>
        </li>
      ))}
    </ul>
  );
}

export function RfqBody({ r, token }: { r: PublicRfq; token: string }) {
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
      {r.attachments.length > 0 && (
        <>
          <h2 className="label mt-5">Documents</h2>
          <FileLinks files={r.attachments} token={token} />
        </>
      )}
      <h2 className="label mt-5">Bids close</h2>
      <p className="text-sm font-medium">{closes}</p>
    </div>
  );
}
