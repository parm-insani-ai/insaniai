# Mardana — Product Specification (V1)

**Last updated:** 2026-11-27

## Vision

Build an **autonomous commercial intelligence and transaction origination
network** for construction. Mardana discovers developments, identifies
procurement requirements, finds qualified businesses, matches both parties,
and facilitates transactions. Unlike traditional marketplaces, Mardana
generates value **before** either side registers.

The V1 product is a **private operating system** used by Mardana's internal
team to manage the marketplace through AI agents.

## Core principles

1. **Opportunity before onboarding.** Value accrues before any buyer or
   seller creates an account.
2. **Transactions before subscriptions.** Revenue is per-transaction, not
   per-seat.
3. **Agent-first architecture.** Operators supervise agents that do the
   discovery, matching, and drafting.
4. **Human approval for consequential external actions.** No message, no
   RFQ, no award leaves the system without an operator's signoff.
5. **Shared infrastructure across marketplaces.** Subcontracting,
   materials, and equipment share one transaction engine.
6. **Every transaction generates reusable intelligence.** Properly
   permissioned, properly attributed.
7. **Optimize for revenue, not registered users.**

## V1 scope — three marketplaces

### A. Subcontracting (ships first)

Electrical, mechanical, HVAC, plumbing, concrete/formwork, excavation,
roofing, drywall, structural steel, fire protection, glazing, insulation,
landscaping.

### B. Materials procurement

Concrete, steel, lumber, electrical supplies, mechanical equipment,
windows/doors, insulation, plumbing supplies, roofing materials, drywall.

### C. Equipment rentals

Excavators, skid steers, cranes, scissor lifts, boom lifts, generators,
compactors, forklifts, temporary site infrastructure.

B and C activate as extensions of the same engine. One codebase, three
category trees.

## Users

**Internal (first-class UI users):**

- Founder
- Marketplace operators
- Business development reps
- Procurement specialists

**External participants (interact via email / phone / secure links):**

- Developers
- General contractors
- Construction managers
- Subcontractors
- Material suppliers
- Equipment rental companies

External account registration is **not required** in V1.

## Information hierarchy — never collapse these tiers

| Tier                     | Example                                   |
| ------------------------ | ----------------------------------------- |
| **Verified fact**        | Permit number from HRM open data          |
| **Reported claim**       | "We installed HVAC on project X" (claim)  |
| **AI estimate**          | "~$2.5M mechanical package" (model guess) |
| **AI inference**         | "Mechanical procurement likely Q2 2027"   |
| **Buyer-confirmed fact** | Owner explicitly confirms the requirement |

Only buyer-confirmed items become authorized procurement events.

## Opportunity lifecycle

See `docs/ARCHITECTURE.md § Opportunity state machine`. Seventeen states,
with explicit prerequisites for consequential transitions (tender
issuance, award, fee recognition).

## Monetization

Three supported models in V1:

1. **Fixed procurement fee** per transaction
2. **Percentage-based transaction fee**
3. **Verified savings-based fee**

**No** financing, payment processing, lending, insurance, bonding.

## Explicitly excluded from V1

- Construction lending, invoice financing, banking, payments
- Insurance / surety distribution
- Private credit
- Business acquisition infrastructure
- Public marketplace registration
- Customer subscription billing
- Native mobile apps
- Full project management software
- Procore/Autodesk integrations unless required by a validated transaction
- Autonomous contract negotiation or execution

Preserve extensibility; do not implement.

## V1 success metrics

See `docs/TESTING.md § Success metrics` for the full list. The **primary
north star is completed, revenue-generating transactions**. The secondary
north star is **reduced operator time per transaction** without sacrificing
accuracy or trust.

## Initial operating targets (validation, not forecasts)

**First 30 days:** 50–100 developments, 300–500 businesses, 30–50
opportunities, 5+ verified requirements, 3+ authorized sourcing events,
first paid transaction.

**First 90 days:** 150+ developments, 1,000+ businesses, 50 active
supplier relationships, 10+ recurring buyer relationships, 10+ authorized
procurement events, one validated monetization model.
