# Mardana — Database Schema

**Last updated:** 2026-11-27

PostgreSQL 16 with PostGIS (for addresses, service areas) and pgvector (for
company description embeddings).

All tables use:

- UUID primary keys (`gen_random_uuid()`)
- `created_at` / `updated_at` timestamps (UTC)
- Soft deletes only where business-necessary (we prefer archival
  statuses on business entities)

## Entity catalog

| Entity                | Purpose                                                    |
| --------------------- | ---------------------------------------------------------- |
| `organizations`       | Mardana-side tenant boundary                                |
| `users`               | Internal operators (role-scoped)                           |
| `companies`           | External orgs (buyer / seller / dev / contractor)          |
| `company_capabilities`| Services, products, qualifications, geographic coverage   |
| `contacts`            | Decision-makers at companies                               |
| `developments`        | Construction projects                                      |
| `development_participants` | role-linked companies on a development                |
| `project_milestones`  | Lifecycle events and procurement signals                   |
| `marketplace_categories` | Trades, product classes, equipment classes              |
| `procurement_requirements` | Potential or confirmed buy-side needs                 |
| `opportunities`       | Matched buy-side need + supplier set + stage               |
| `opportunity_matches` | A ranked company against an opportunity                    |
| `communications`      | Outbound drafts, approved sends, inbound replies           |
| `consents`            | Opt-in / suppression per contact + channel                 |
| `procurement_events`  | Authorized RFPs / RFQs                                     |
| `procurement_documents` | Drawings, specs, addenda                                 |
| `invitations`         | Supplier invitations to a procurement event                |
| `bids`                | Supplier submissions (confidential per-row)                |
| `bid_evaluations`     | Structured comparisons and recommendations                 |
| `transactions`        | Awarded deals                                              |
| `revenue_records`     | Agreed fees, earned, invoiced, collected                   |
| `sources`             | External URLs / document origins                           |
| `evidence`            | Field-level links from facts to sources                    |
| `agent_runs`          | One per agent invocation                                   |
| `approval_requests`   | Any action awaiting operator signoff                       |
| `audit_log`           | Every consequential change or external action              |

## Core relationships

```
organizations 1─* users
companies     *─* developments  (via development_participants)
companies     1─* company_capabilities
companies     1─* contacts
developments  1─* project_milestones
developments  1─* procurement_requirements
procurement_requirements  1─* opportunities
opportunities 1─* opportunity_matches  *─1 companies
opportunities 1─* communications       *─1 contacts
opportunities 1─? procurement_events    (0 or 1 authorized event)
procurement_events 1─* procurement_documents
procurement_events 1─* invitations      *─1 companies
procurement_events 1─* bids             *─1 companies
procurement_events 1─? bid_evaluations
procurement_events 1─? transactions
transactions       1─* revenue_records
(any entity)       *─* sources          (via evidence)
```

## Confidence model

Every factual field that originates from research carries an implicit
confidence tier recorded in its `evidence` row:

- `verified` — original authoritative source (e.g., permit issuer)
- `reported` — third-party claim (news article, company website)
- `inferred` — AI inference from indirect signals
- `estimated` — AI numerical estimate (range stored separately)
- `confirmed` — direct confirmation by the named external party

The UI must label `inferred` and `estimated` values distinctly. Agents
must not represent inferred values as verified in outbound communication.

## Companies — participation status

```
discovered → researched → contacted → interested
   → qualified → active_participant → inactive
   → do_not_contact (terminal)
```

A discovered company is **not** a marketplace participant.

## Developments — status

```
planned → applied → approved → permitted → under_construction
   → topped_out → substantial_completion → closed
```

Monitoring agent updates these as public signals arrive.

## Procurement signal taxonomy

Stored in `project_milestones.signal_type`:

- `permit_application_submitted`
- `permit_issued`
- `rezoning_approved`
- `gc_appointed`
- `trade_contractor_appointed`
- `excavation_commenced`
- `tender_published`
- `schedule_published`
- `requirement_confirmed_by_buyer` (highest-value signal)

## Revenue states

`revenue_records.state` is independent per model:

```
pending_agreement → agreed → earned → invoiced → collected
                               ↘ disputed → written_off
```

Each state change is auditable. `earned` requires the opportunity to be
at `fee_earned` or later.

## Evidence rows

Every row that feeds a UI label is linked to one or more `sources`:

```sql
evidence (id, entity_type, entity_id, field_name, source_id,
          extracted_value, confidence, extracted_at, extracted_by_agent)
```

This enables "show me the source" on any field and powers the hierarchy
policy in `docs/PRODUCT.md`.

## Alembic

All schema changes go through Alembic migrations in
`apps/api/alembic/versions/`. The initial migration establishes every
entity above. `alembic check` must report no drift before a commit.

## Tenancy

`organization_id` is a non-null foreign key on `companies`,
`developments`, `opportunities`, `agent_runs` and `approval_requests`,
and nullable on `audit_log`. Child rows (requirements, capabilities,
evidence) are reached only through an owned parent. Every API query
filters by the caller's organization.

`organizations.agents_paused` is the emergency stop: the worker claims
no runs for a paused organization. `agent_runs.attempts` counts
executions; `(organization_id, idempotency_key)` is unique.

## Entity resolution tables

- `companies.name_key` — legal name without punctuation or legal
  suffixes; identity for dedupe. Trigram (GIN) indexed.
- `duplicate_candidates` — a pair of records that may be the same
  (`entity_type`, `entity_a_id` < `entity_b_id`, `score`, `reason`,
  `status` pending | merged | dismissed, who resolved it and when).
- `entity_aliases` — after a merge, the absorbed record's identity key
  pointing at the surviving record.

Requires the `pg_trgm` extension (created by the migration; it is a
trusted extension, so the database owner can create it).

## Research and matching columns

- `companies.researched_at`, `research_status` (researched | no_match |
  error | empty), `research_note`.
- `organizations.matching_weights` — operator overrides of the ranking
  weights; `{}` means defaults.
- `opportunity_matches.features_json` — the six factor values behind a
  score (null = unknown), shown in the explanation.

## Outreach columns

- `organizations.sender_profile` — legal name, mailing address, reply
  email, phone; required before any draft.
- `consents.source_url`, `recorded_by_user_id`; `status` is granted or
  suppressed; `basis` is express, existing_business_relationship or
  conspicuous_publication.
- `communications`: `organization_id`, `company_id`, `purpose`,
  `to_email`, `drafted_by` (template | model), `sent_method`
  (provider | manual), reply fields. Status: pending_approval, approved,
  sent, rejected, withdrawn.

## Procurement columns

- `procurement_events`: `organization_id`, `requirements_text`,
  `buyer_token_hash`, `buyer_token_expires_at`, `buyer_approver_name`,
  `buyer_change_request`, `closed_at`. Status: draft, awaiting_buyer,
  buyer_approved, issued, closed.
- `clarifications` — supplier question, answer, whether published.
- `transactions.decided_by`, `decision_note`.
- `revenue_records.earned_amount`, `agreement_note`,
  `collection_reference`.

## Proactive features

- `company_interests` — what a company answered about one opportunity
  on its page (interested | not_interested), and who answered.
- `companies.profile_confirmed_at`, `profile_confirmed_by`.
- `developments.buyer_company_id`, `buyer_brief_created_at`.
- `organizations.autopilot` — enabled, research dollars per day,
  minimum project value.
- `opportunity_matches.rank` — position on the shortlist; interested
  companies first, then by score.

## Not yet used: PostGIS and pgvector

The schema stores latitude/longitude as plain numerics and has no vector
columns. Neither extension is required to run Phase 1, and neither has
been exercised. They are introduced by migration in the phase that first
needs them (geographic matching, semantic search).
