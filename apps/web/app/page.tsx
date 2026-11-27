/**
 * Phase 1 placeholder operator shell.
 *
 * Replaced in the next pass with a sidebar + 10 data-dense pages
 * (Overview, Opportunities, Developments, Companies, Contacts,
 * Marketplaces, Procurement, Communications, Transactions, Revenue,
 * Agents, Approvals, Settings).
 */
export default function Home() {
  const pages = [
    "Overview",
    "Opportunities",
    "Developments",
    "Companies",
    "Contacts",
    "Marketplaces",
    "Procurement",
    "Communications",
    "Transactions",
    "Revenue",
    "Agents",
    "Approvals",
    "Settings",
  ];

  return (
    <main style={{ maxWidth: 720, margin: "4rem auto", padding: "0 1.5rem" }}>
      <h1 style={{ fontSize: "1.6rem", fontWeight: 600, letterSpacing: "-0.02em" }}>
        Insani
      </h1>
      <p style={{ color: "#8a8f98", marginTop: "0.25rem" }}>
        Agentic construction commerce marketplace — operator console
      </p>

      <section style={{ marginTop: "2rem" }}>
        <h2 style={{ fontSize: "0.85rem", textTransform: "uppercase", color: "#8a8f98" }}>
          Phase 1
        </h2>
        <p>
          Backend scaffolding is in place at <code>apps/api</code>. The
          operator UI is not yet implemented. Planned navigation:
        </p>
        <ul>
          {pages.map((p) => (
            <li key={p} style={{ margin: "0.3rem 0" }}>
              {p}
            </li>
          ))}
        </ul>
        <p style={{ color: "#8a8f98", marginTop: "1rem" }}>
          See <code>docs/ROADMAP.md</code> for phase status.
        </p>
      </section>
    </main>
  );
}
