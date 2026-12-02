"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { api, post, saveTokens } from "@/lib/api";
import type { Tokens } from "@/lib/types";
import { ErrorNote } from "@/components/ui";

export default function LoginPage() {
  const router = useRouter();
  const [setup, setSetup] = useState<boolean | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<{ needs_bootstrap: boolean }>("/v1/auth/status")
      .then((s) => setSetup(s.needs_bootstrap))
      .catch((e) => {
        setSetup(false);
        setError(e.message);
      });
  }, []);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>;
    setBusy(true);
    setError(null);
    try {
      const tokens = setup
        ? await post<Tokens>("/v1/auth/bootstrap", f)
        : await post<Tokens>("/v1/auth/login", { email: f.email, password: f.password });
      saveTokens(tokens);
      router.replace("/today");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign-in failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center px-4">
      <form onSubmit={submit} className="card w-full max-w-sm space-y-4 p-6">
        <div>
          <div className="text-xl font-semibold tracking-tight">
            mardana<span className="text-brand">.</span>
          </div>
          <p className="mt-1 text-sm text-ink-soft">
            {setup ? "First-time setup: create the administrator account." : "Operator sign-in"}
          </p>
        </div>
        <ErrorNote message={error} />
        {setup && (
          <>
            <label className="block">
              <span className="label">Organization name</span>
              <input name="organization_name" className="input" required maxLength={255} />
            </label>
            <label className="block">
              <span className="label">Your name</span>
              <input name="name" className="input" required maxLength={255} />
            </label>
          </>
        )}
        <label className="block">
          <span className="label">Email</span>
          <input name="email" type="email" className="input" required autoComplete="username" />
        </label>
        <label className="block">
          <span className="label">Password{setup ? " (12+ characters)" : ""}</span>
          <input
            name="password"
            type="password"
            className="input"
            required
            minLength={setup ? 12 : 1}
            autoComplete={setup ? "new-password" : "current-password"}
          />
        </label>
        <button className="btn btn-primary w-full" disabled={busy || setup === null}>
          {busy ? "Working…" : setup ? "Create administrator" : "Sign in"}
        </button>
      </form>
    </div>
  );
}
