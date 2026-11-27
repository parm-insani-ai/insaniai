"use client";

import { notFound, useParams } from "next/navigation";
import { NAV } from "@/components/Shell";
import { PageHeader } from "@/components/ui";

/** Honest placeholder for navigation items whose phase has not been built. */
export default function NotBuiltYet() {
  const { section } = useParams<{ section: string }>();
  const item = NAV.find((n) => n.href === `/${section}` && n.phase);
  if (!item) notFound();
  return (
    <>
      <PageHeader title={item.label} />
      <div className="card p-6 text-sm text-ink-soft">
        Not built yet. This section is scheduled for <strong>Phase {item.phase}</strong> of the roadmap
        (see docs/ROADMAP.md). Nothing on this page is simulated.
      </div>
    </>
  );
}
