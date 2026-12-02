"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { api, hasSession, logout, useApi } from "@/lib/api";
import type { Overview, User } from "@/lib/types";
import { human } from "./ui";

export const NAV: { href: string; label: string; phase?: number }[] = [
  { href: "/today", label: "Today" },
  { href: "/", label: "Overview" },
  { href: "/developments", label: "Developments" },
  { href: "/companies", label: "Companies" },
  { href: "/review", label: "Data review" },
  { href: "/market-intelligence", label: "Market intelligence" },
  { href: "/opportunities", label: "Opportunities" },
  { href: "/outreach", label: "Outreach" },
  { href: "/subcontracting", label: "Subcontracting" },
  { href: "/materials", label: "Materials" },
  { href: "/equipment", label: "Equipment" },
  { href: "/procurement", label: "Procurement" },
  { href: "/approvals", label: "Approvals" },
  { href: "/agents", label: "Agents" },
  { href: "/revenue", label: "Revenue" },
  { href: "/settings", label: "Settings" },
];

export function Shell({ children }: { children: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const [user, setUser] = useState<User | null>(null);
  const overview = useApi<Overview>(user ? "/v1/overview" : null, 10000);
  const ops = useApi<{ alerts: { level: string; code: string; message: string }[] }>(user ? "/v1/ops/status" : null, 30000);

  useEffect(() => {
    if (!hasSession()) {
      router.replace("/login");
      return;
    }
    api<User>("/v1/auth/me")
      .then(setUser)
      .catch(() => router.replace("/login"));
  }, [router]);

  if (!user) return <div className="p-10 text-sm text-ink-faint">Loading…</div>;
  const o = overview.data;

  return (
    <div className="flex min-h-screen">
      <nav className="sticky top-0 flex h-screen w-56 shrink-0 flex-col border-r border-line bg-white">
        <div className="px-5 py-4 text-lg font-semibold tracking-tight">
          mardana<span className="text-brand">.</span>
        </div>
        <ul className="flex-1 overflow-y-auto px-2 pb-4">
          {NAV.map((n) => {
            const active = n.href === "/" ? pathname === "/" : pathname.startsWith(n.href);
            return (
              <li key={n.href}>
                <Link
                  href={n.href}
                  className={`flex items-center justify-between rounded-md px-3 py-1.5 text-sm ${
                    active ? "bg-brand-tint font-medium text-brand-dark" : "text-ink-soft hover:bg-paper"
                  }`}
                >
                  <span>{n.label}</span>
                  {n.href === "/review" && !!o?.pending_duplicates && (
                    <span className="rounded-full bg-warn-tint px-1.5 text-xs font-semibold text-warn">
                      {o.pending_duplicates}
                    </span>
                  )}
                  {n.href === "/approvals" && !!o?.pending_approvals && (
                    <span className="rounded-full bg-warn-tint px-1.5 text-xs font-semibold text-warn">
                      {o.pending_approvals}
                    </span>
                  )}
                  {n.phase && <span className="text-[10px] uppercase text-ink-faint">soon</span>}
                </Link>
              </li>
            );
          })}
        </ul>
        <div className="border-t border-line px-4 py-3 text-xs">
          <div className="truncate font-medium">{user.name}</div>
          <div className="truncate text-ink-faint">{human(user.role)}</div>
          <button
            className="mt-2 text-ink-soft underline"
            onClick={async () => {
              await logout();
              router.replace("/login");
            }}
          >
            Sign out
          </button>
        </div>
      </nav>
      <div className="min-w-0 flex-1">
        {o?.has_mock_data && (
          <div className="border-b border-warn/20 bg-warn-tint px-6 py-1.5 text-xs font-medium text-warn">
            MOCK DATA PRESENT — records whose name starts with “MOCK” are fictional seed records, not real
            Halifax projects or businesses. External actions are disabled.
          </div>
        )}
        {ops.data?.alerts.map((a) => (
          <div
            key={a.code}
            role="alert"
            className={`border-b px-6 py-1.5 text-xs font-medium ${a.level === "critical" ? "border-bad/20 bg-bad-tint text-bad" : "border-warn/20 bg-warn-tint text-warn"}`}
          >
            {a.message}
          </div>
        ))}
        {o?.agents_paused && (
          <div className="border-b border-bad/20 bg-bad-tint px-6 py-1.5 text-xs font-medium text-bad">
            Agents are paused. No queued runs will start until an admin resumes them: open Agents and click
            “Resume agents”.
          </div>
        )}
        <main className="mx-auto max-w-6xl px-6 py-6">{children}</main>
        {!!o?.attributions.length && (
          <footer className="mx-auto flex max-w-6xl flex-col gap-1 px-6 pb-6 text-xs text-ink-faint">
            {o.attributions.map((a) => (
              <a key={a.url} href={a.url} target="_blank" rel="noreferrer" className="underline">
                {a.text}
              </a>
            ))}
          </footer>
        )}
      </div>
    </div>
  );
}
