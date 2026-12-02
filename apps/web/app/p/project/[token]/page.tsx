"use client";

import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { publicApi } from "@/lib/api";
import { PublicPage } from "@/components/PublicPage";
import { ErrorNote } from "@/components/ui";

type Package = { opportunity_id: string; need: string; kind: string; firms_available: number; firms_interested: number; your_answer: string; answered_by: string };
type View = { project: { name: string; address: string; type: string; storeys: number | null; units: number | null; stage: string };
  choices: Record<string, string>; packages: Package[] };

const KINDS: [string, string][] = [["trade", "Subcontract trades"], ["material", "Materials"], ["equipment", "Equipment hire"]];
const SHORT: Record<string, string> = { authorized: "Get quotes", need_only: "Need it, not yet", not_needed: "Not needed" };

export default function ProjectBriefPage() {
  const { token } = useParams<{ token: string }>();
  const [view, setView] = useState<View | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [name, setName] = useState("");
  const [note, setNote] = useState("");

  const load = () => publicApi<View>(`/v1/public/portal/project?token=${token}`).then(setView).catch((e) => setError(e.message));
  useEffect(() => { void load(); }, [token]); // eslint-disable-line react-hooks/exhaustive-deps

  async function send() {
    try {
      const r = await publicApi<{ recorded: number; requests_drafted: number }>("/v1/public/portal/project", { token, name, answers, note });
      setError(null);
      setAnswers({});
      setDone(`Thank you. ${r.recorded} answer(s) recorded.${r.requests_drafted ? ` We are preparing ${r.requests_drafted} request(s) for quotes; you will see and approve each one before any contractor does.` : ""}`);
      await load();
    } catch (e) {
      setDone(null);
      setError(e instanceof Error ? e.message : "Something went wrong");
    }
  }

  const p = view?.project;
  return (
    <PublicPage>
      <ErrorNote message={error} />
      {view && p && (
        <>
          <h1 className="text-lg font-semibold">{p.name}</h1>
          <p className="text-sm text-ink-soft">{[p.address, p.type, p.storeys && `${p.storeys} storey${p.storeys === 1 ? "" : "s"}`, p.units && `${p.units} unit${p.units === 1 ? "" : "s"}`].filter(Boolean).join(" · ")}</p>
          <p className="mt-4 text-sm">
            From the public record of this project we have worked out what it is likely to need, and lined up local firms for
            each item. We have assumed nothing. Tell us which you want prices on and we will prepare each request for your
            approval, collect sealed quotes, and lay them side by side for you. There is no cost to ask.
          </p>

          {KINDS.map(([kind, label]) => {
            const items = view.packages.filter((x) => x.kind === kind);
            if (!items.length) return null;
            return (
              <div key={kind} className="card mt-5 divide-y divide-line">
                <div className="px-4 py-2 text-xs font-semibold uppercase tracking-wide text-ink-faint">{label}</div>
                {items.map((x) => (
                  <div key={x.opportunity_id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
                    <div>
                      <div className="font-medium">{x.need}</div>
                      <div className="text-xs text-ink-soft">
                        {x.firms_available ? `${x.firms_available} local firm(s) we can approach` : "We are still finding firms for this"}
                        {x.firms_interested ? ` · ${x.firms_interested} already interested` : ""}
                      </div>
                    </div>
                    {x.your_answer ? (
                      <span className="text-sm text-brand-dark">{SHORT[x.your_answer]}{x.answered_by ? ` (${x.answered_by})` : ""}</span>
                    ) : (
                      <div className="flex gap-1">
                        {Object.keys(SHORT).map((k) => (
                          <button key={k} title={view.choices[k]}
                            className={`btn ${answers[x.opportunity_id] === k ? "btn-primary" : ""}`}
                            onClick={() => setAnswers({ ...answers, [x.opportunity_id]: k })}>{SHORT[k]}</button>
                        ))}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            );
          })}

          <div className="card mt-5 space-y-3 p-5">
            <label className="block"><span className="label">Your full name</span><input className="input" value={name} onChange={(e) => setName(e.target.value)} maxLength={255} /></label>
            <label className="block"><span className="label">Anything we should know (optional)</span><textarea className="input h-20" value={note} onChange={(e) => setNote(e.target.value)} maxLength={4000} /></label>
            <button className="btn btn-primary" disabled={name.trim().length < 2 || Object.keys(answers).length === 0} onClick={send}>
              Send {Object.keys(answers).length || ""} answer{Object.keys(answers).length === 1 ? "" : "s"}
            </button>
            {done && <div role="status" className="rounded-md bg-brand-tint px-3 py-2 text-sm text-brand-dark">{done}</div>}
            <p className="text-xs text-ink-faint">You can answer some items now and the rest later. Nothing here commits you to accept any quote.</p>
          </div>
        </>
      )}
    </PublicPage>
  );
}
