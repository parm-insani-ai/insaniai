"use client";

import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { publicApi } from "@/lib/api";
import type { PublicRfq } from "@/lib/procurement";
import { PublicPage, RfqBody } from "@/components/PublicPage";
import { ErrorNote } from "@/components/ui";

type View = PublicRfq & { status: string; approved_at: string | null; approved_by: string };

export default function BuyerApprovalPage() {
  const { token } = useParams<{ token: string }>();
  const [view, setView] = useState<View | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [note, setNote] = useState("");
  const [done, setDone] = useState<string | null>(null);

  const load = () => publicApi<View>(`/v1/public/procurement/buyer?token=${token}`).then(setView).catch((e) => setError(e.message));
  useEffect(() => { void load(); }, [token]); // eslint-disable-line react-hooks/exhaustive-deps

  async function send(path: string, message: string) {
    try {
      await publicApi(`/v1/public/procurement/buyer/${path}`, { token, name, note });
      setError(null);
      setDone(message);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong");
    }
  }

  return (
    <PublicPage>
      <ErrorNote message={error} />
      {view && (
        <>
          <p className="mb-4 text-sm text-ink-soft">
            Please review this request for quotes. If you approve it, it will be sent to the invited contractors
            exactly as shown. Approving does not commit you to accept any bid.
          </p>
          <RfqBody r={view} token={token} />
          {done && <div role="status" className="mt-4 rounded-md bg-brand-tint px-3 py-2 text-sm text-brand-dark">{done}</div>}
          {view.approved_at ? (
            <p className="mt-4 text-sm">Approved by <strong>{view.approved_by}</strong>. Nothing more is needed from you here.</p>
          ) : view.status === "awaiting_buyer" ? (
            <div className="card mt-4 space-y-3 p-5">
              <label className="block"><span className="label">Your full name</span><input className="input" value={name} onChange={(e) => setName(e.target.value)} maxLength={255} /></label>
              <button className="btn btn-primary" disabled={name.trim().length < 2} onClick={() => send("approve", "Thank you. Your approval is recorded.")}>Approve this request</button>
              <div className="border-t border-line pt-3">
                <label className="block"><span className="label">Or say what should change</span><textarea className="input h-20" value={note} onChange={(e) => setNote(e.target.value)} maxLength={4000} /></label>
                <button className="btn mt-2" disabled={name.trim().length < 2 || note.trim().length < 5} onClick={() => send("request-changes", "Thank you. Your changes have been passed on; you will receive a new link.")}>Request changes</button>
              </div>
            </div>
          ) : (
            !done && <p className="mt-4 text-sm text-ink-soft">This request is being revised. You will receive a new link.</p>
          )}
        </>
      )}
    </PublicPage>
  );
}
