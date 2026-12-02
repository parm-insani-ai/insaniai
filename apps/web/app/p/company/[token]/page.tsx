"use client";

import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { publicApi } from "@/lib/api";
import { PublicPage } from "@/components/PublicPage";
import { ErrorNote } from "@/components/ui";

type Project = { opportunity_id: string; need: string; kind: string; confirmed_by_owner: boolean; name: string; address: string;
  type: string; storeys: number | null; units: number | null; stage: string; your_answer: string };
type View = { company: string; profile_confirmed: boolean; categories: { id: string; name: string; kind: string; yours: boolean }[]; projects: Project[] };

const KINDS: [string, string][] = [["trade", "Work we do"], ["material", "Materials we supply"], ["equipment", "Equipment we hire out"]];

export default function CompanyPage() {
  const { token } = useParams<{ token: string }>();
  const [view, setView] = useState<View | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [mine, setMine] = useState<Set<string> | null>(null);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [mayEmail, setMayEmail] = useState(false);

  const load = () =>
    publicApi<View>(`/v1/public/portal/company?token=${token}`)
      .then((v) => {
        setView(v);
        setAnswers(Object.fromEntries(v.projects.filter((p) => p.your_answer).map((p) => [p.opportunity_id, p.your_answer])));
      })
      .catch((e) => setError(e.message));
  useEffect(() => { void load(); }, [token]); // eslint-disable-line react-hooks/exhaustive-deps

  async function send() {
    try {
      await publicApi("/v1/public/portal/company", {
        token, name, interests: answers, category_ids: mine ? [...mine] : null, email: email || null, may_email: mayEmail,
      });
      setError(null);
      setDone("Thank you. Your answers are saved; you can come back to this page and change them.");
      setMine(null);
      await load();
    } catch (e) {
      setDone(null);
      setError(e instanceof Error ? e.message : "Something went wrong");
    }
  }

  const chosen = mine ?? new Set(view?.categories.filter((c) => c.yours).map((c) => c.id));
  return (
    <PublicPage>
      <ErrorNote message={error} />
      {view && (
        <>
          <h1 className="text-lg font-semibold">Halifax projects that may suit {view.company}</h1>
          <p className="mt-1 text-sm text-ink-soft">
            These come from public municipal records, matched to the kind of work we believe you do. They are early leads, not
            tenders: unless marked “confirmed by the owner”, nobody has asked for prices yet. Tell us which interest you and
            we will come back only about those.
          </p>

          <div className="mt-5 space-y-2">
            {view.projects.length === 0 && <div className="card p-4 text-sm text-ink-soft">Nothing matches right now. Check what we have you down for below.</div>}
            {view.projects.map((p) => (
              <div key={p.opportunity_id} className="card p-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <div className="font-medium">{p.need} <span className="font-normal text-ink-soft">· {p.name}</span></div>
                    <div className="text-sm text-ink-soft">
                      {[p.address, p.type, p.storeys && `${p.storeys} storey${p.storeys === 1 ? "" : "s"}`, p.units && `${p.units} unit${p.units === 1 ? "" : "s"}`, `permit stage: ${p.stage}`].filter(Boolean).join(" · ")}
                    </div>
                    {p.confirmed_by_owner && <div className="mt-1 text-xs font-medium text-brand-dark">Confirmed by the owner</div>}
                  </div>
                  <div className="flex shrink-0 gap-2">
                    <button className={`btn ${answers[p.opportunity_id] === "interested" ? "btn-primary" : ""}`}
                      onClick={() => setAnswers({ ...answers, [p.opportunity_id]: "interested" })}>Interested</button>
                    <button className={`btn ${answers[p.opportunity_id] === "not_interested" ? "border-ink bg-ink text-white" : ""}`}
                      onClick={() => setAnswers({ ...answers, [p.opportunity_id]: "not_interested" })}>Not for us</button>
                  </div>
                </div>
              </div>
            ))}
          </div>

          <div className="card mt-5 p-5">
            <h2 className="text-sm font-semibold">Is this what you do?</h2>
            <p className="mt-1 text-xs text-ink-faint">
              {view.profile_confirmed ? "You confirmed this list. Change it any time." : "We worked this out from public records, so it may be wrong. Tick what applies and we will only match you to those."}
            </p>
            {KINDS.map(([kind, label]) => (
              <div key={kind} className="mt-3">
                <div className="label">{label}</div>
                <div className="flex flex-wrap gap-x-4 gap-y-1">
                  {view.categories.filter((c) => c.kind === kind).map((c) => (
                    <label key={c.id} className="flex items-center gap-1 text-sm">
                      <input type="checkbox" checked={chosen.has(c.id)} onChange={(e) => {
                        const next = new Set(chosen);
                        if (e.target.checked) next.add(c.id); else next.delete(c.id);
                        setMine(next);
                      }} />
                      {c.name}
                    </label>
                  ))}
                </div>
              </div>
            ))}
          </div>

          <div className="card mt-5 space-y-3 p-5">
            <label className="block"><span className="label">Your name</span><input className="input" value={name} onChange={(e) => setName(e.target.value)} maxLength={255} /></label>
            <label className="block"><span className="label">Email for updates on the projects you chose (optional)</span><input className="input" type="email" value={email} onChange={(e) => setEmail(e.target.value)} /></label>
            <label className="flex items-start gap-2 text-sm">
              <input type="checkbox" className="mt-1" checked={mayEmail} onChange={(e) => setMayEmail(e.target.checked)} />
              <span>You may email me at this address about these projects. I can stop this at any time.</span>
            </label>
            <button className="btn btn-primary" disabled={name.trim().length < 2} onClick={send}>Save my answers</button>
            {done && <div role="status" className="rounded-md bg-brand-tint px-3 py-2 text-sm text-brand-dark">{done}</div>}
            <p className="text-xs text-ink-faint">There is no fee and no account. Nothing here commits you to anything.</p>
          </div>
        </>
      )}
    </PublicPage>
  );
}
