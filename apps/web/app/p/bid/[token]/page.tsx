"use client";

import { useParams } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { publicApi, publicUpload } from "@/lib/api";
import type { FileInfo, PublicRfq } from "@/lib/procurement";
import { FileLinks, PublicPage, RfqBody } from "@/components/PublicPage";
import { ErrorNote, money } from "@/components/ui";

type Bid = { total_price: string; inclusions: string; exclusions: string; notes: string; validity_days: number | null;
  declarations: Record<string, boolean>; submitted_by: string; submitted_at: string };
type View = PublicRfq & { invited_company: string; open: boolean; invitation_status: string; declarations: Record<string, string>;
  your_bid: Bid | null; your_files: FileInfo[]; answers: { question: string; answer: string }[]; your_questions: { question: string; answer: string }[] };

export default function SupplierBidPage() {
  const { token } = useParams<{ token: string }>();
  const [view, setView] = useState<View | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [question, setQuestion] = useState("");

  const load = () => publicApi<View>(`/v1/public/procurement/bid?token=${token}`).then(setView).catch((e) => setError(e.message));
  useEffect(() => { void load(); }, [token]); // eslint-disable-line react-hooks/exhaustive-deps

  async function send(path: string, body: Record<string, unknown>, message: string) {
    try {
      await publicApi(`/v1/public/procurement/${path}`, { token, ...body });
      setError(null);
      setDone(message);
      await load();
    } catch (e) {
      setDone(null);
      setError(e instanceof Error ? e.message : "Something went wrong");
    }
  }

  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    void send("bid", {
      total_price: String(f.get("total_price")).replace(/[$,\s]/g, ""),
      inclusions: f.get("inclusions"), exclusions: f.get("exclusions"), notes: f.get("notes"),
      validity_days: f.get("validity_days") ? Number(f.get("validity_days")) : null,
      submitted_by: f.get("submitted_by"),
      declarations: Object.fromEntries(Object.keys(view?.declarations ?? {}).map((k) => [k, f.get(k) === "on"])),
    }, "Your bid is recorded. You can change it until the closing time.");
  }

  const b = view?.your_bid;
  return (
    <PublicPage>
      <ErrorNote message={error} />
      {view && (
        <>
          <p className="mb-4 text-sm text-ink-soft">
            Invitation to <strong>{view.invited_company}</strong>. Your bid is confidential: other invited companies cannot see it,
            and it stays sealed until bidding closes.
          </p>
          <RfqBody r={view} token={token} />

          {view.answers.length > 0 && (
            <div className="card mt-4 p-5">
              <h2 className="label">Answers shared with all bidders</h2>
              {view.answers.map((a, i) => <p key={i} className="mt-2 text-sm"><strong>{a.question}</strong><br />{a.answer}</p>)}
            </div>
          )}
          {done && <div role="status" className="mt-4 rounded-md bg-brand-tint px-3 py-2 text-sm text-brand-dark">{done}</div>}

          {!view.open ? (
            <div className="card mt-4 p-5 text-sm">
              Bidding has closed. {b ? `Your bid of ${money(b.total_price)} was received.` : "No bid was submitted on this invitation."}
            </div>
          ) : view.invitation_status === "declined" ? (
            <div className="card mt-4 p-5 text-sm">You declined this invitation. Thank you for letting us know.</div>
          ) : (
            <>
              <form onSubmit={submit} className="card mt-4 space-y-3 p-5" key={b?.submitted_at ?? "new"}>
                <h2 className="text-sm font-semibold">{b ? "Change your bid" : "Submit your bid"}</h2>
                <label className="block"><span className="label">Total price (CAD, before HST)</span><input name="total_price" className="input w-56" inputMode="decimal" required defaultValue={b?.total_price ?? ""} /></label>
                <label className="block"><span className="label">Included</span><textarea name="inclusions" className="input h-16" maxLength={5000} defaultValue={b?.inclusions ?? ""} /></label>
                <label className="block"><span className="label">Excluded</span><textarea name="exclusions" className="input h-16" maxLength={5000} defaultValue={b?.exclusions ?? ""} /></label>
                <label className="block"><span className="label">Price valid for (days)</span><input name="validity_days" className="input w-28" inputMode="numeric" defaultValue={b?.validity_days ?? 60} /></label>
                {Object.entries(view.declarations).map(([k, text]) => (
                  <label key={k} className="flex items-center gap-2 text-sm"><input type="checkbox" name={k} defaultChecked={b?.declarations?.[k]} /> {text}</label>
                ))}
                <label className="block"><span className="label">Notes</span><textarea name="notes" className="input h-16" maxLength={5000} defaultValue={b?.notes ?? ""} /></label>
                <label className="block"><span className="label">Your name</span><input name="submitted_by" className="input" required minLength={2} maxLength={255} defaultValue={b?.submitted_by ?? ""} /></label>
                <button className="btn btn-primary">{b ? "Update bid" : "Submit bid"}</button>
                {!b && <button type="button" className="btn ml-2" onClick={() => send("decline", {}, "")}>Decline this invitation</button>}
              </form>

              {b && (
                <div className="card mt-4 p-5">
                  <h2 className="text-sm font-semibold">Documents with your bid</h2>
                  <div className="mt-2"><FileLinks files={view.your_files} token={token} /></div>
                  <input
                    type="file"
                    className="mt-3 text-sm"
                    accept=".pdf,.png,.jpg,.jpeg,.docx,.xlsx,.dwg"
                    onChange={async (e) => {
                      const file = e.target.files?.[0];
                      e.target.value = "";
                      if (!file) return;
                      try {
                        await publicUpload("/v1/public/procurement/bid/attachments", token, file);
                        setError(null);
                        setDone("File attached.");
                        await load();
                      } catch (err) {
                        setDone(null);
                        setError(err instanceof Error ? err.message : "Upload failed");
                      }
                    }}
                  />
                  <p className="mt-2 text-xs text-ink-faint">PDF, PNG, JPG, DOCX, XLSX or DWG, up to 15 MB each. Sealed with your bid until bidding closes.</p>
                </div>
              )}

              <div className="card mt-4 p-5">
                <h2 className="text-sm font-semibold">Ask a question</h2>
                {view.your_questions.map((q, i) => <p key={i} className="mt-2 text-sm"><strong>{q.question}</strong><br />{q.answer || "Not answered yet."}</p>)}
                <textarea className="input mt-2 h-16" value={question} onChange={(e) => setQuestion(e.target.value)} maxLength={4000} />
                <button className="btn mt-2" disabled={question.trim().length < 5} onClick={async () => { await send("question", { question }, "Your question was sent."); setQuestion(""); }}>Send question</button>
                <p className="mt-2 text-xs text-ink-faint">Answers that affect every bidder are shared with all of them, without saying who asked.</p>
              </div>
            </>
          )}
        </>
      )}
    </PublicPage>
  );
}
