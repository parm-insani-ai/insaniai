"use client";

import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { publicApi } from "@/lib/api";
import { PublicPage } from "@/components/PublicPage";
import { ErrorNote } from "@/components/ui";

type View = { project_name: string; project_address: string; category: string; marketplace: string;
  choices: Record<string, string>; response: string; responder: string };

const WHAT: Record<string, string> = { trade: "a contractor for", material: "a supplier of", equipment: "to hire" };

export default function BuyerConfirmPage() {
  const { token } = useParams<{ token: string }>();
  const [view, setView] = useState<View | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [note, setNote] = useState("");
  const [choice, setChoice] = useState("");

  const load = () => publicApi<View>(`/v1/public/procurement/confirm?token=${token}`).then(setView).catch((e) => setError(e.message));
  useEffect(() => { void load(); }, [token]); // eslint-disable-line react-hooks/exhaustive-deps

  async function send() {
    try {
      await publicApi("/v1/public/procurement/confirm", { token, name, response: choice, note });
      setError(null);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong");
    }
  }

  return (
    <PublicPage>
      <ErrorNote message={error} />
      {view && (
        <div className="card p-5">
          <h1 className="text-lg font-semibold">A question about {view.project_name}</h1>
          {view.project_address && <p className="text-sm text-ink-soft">{view.project_address}</p>}
          <p className="mt-4 text-sm">
            Public municipal records suggest this project may need {WHAT[view.marketplace] ?? ""} <strong>{view.category.toLowerCase()}</strong>.
            We have not assumed that is right. Is it?
          </p>
          {view.response ? (
            <p role="status" className="mt-4 rounded-md bg-brand-tint px-3 py-2 text-sm text-brand-dark">
              Answer recorded{view.responder ? ` from ${view.responder}` : ""}: “{view.choices[view.response]}”. Thank you; nothing more is needed here.
            </p>
          ) : (
            <div className="mt-4 space-y-3">
              {Object.entries(view.choices).map(([k, text]) => (
                <label key={k} className="flex items-start gap-2 text-sm">
                  <input type="radio" name="choice" className="mt-1" checked={choice === k} onChange={() => setChoice(k)} /> {text}
                </label>
              ))}
              <label className="block"><span className="label">Your full name</span><input className="input" value={name} onChange={(e) => setName(e.target.value)} maxLength={255} /></label>
              <label className="block"><span className="label">Anything we should know (optional)</span><textarea className="input h-20" value={note} onChange={(e) => setNote(e.target.value)} maxLength={4000} /></label>
              <button className="btn btn-primary" disabled={!choice || name.trim().length < 2} onClick={send}>Send answer</button>
              <p className="text-xs text-ink-faint">Answering does not commit you to anything. If you allow quotes to be collected, you will be asked to approve the request before any contractor sees it.</p>
            </div>
          )}
        </div>
      )}
    </PublicPage>
  );
}
