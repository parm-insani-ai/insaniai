# Mardana — Architecture Decision Records

**Last updated:** 2026-11-27

Each decision captures context, options, choice, and consequences. New
decisions get a new numbered section.

## ADR 001 — Separate new stack under /apps, keep legacy intact

- **Date:** 2026-11-27
- **Status:** Accepted
- **Context:** The repo already contains a working construction AI copilot
  (`insani-backend/`, `insani-project/`). The new product is a different
  product (agentic marketplace).
- **Options considered:**
  1. Delete legacy, write fresh.
  2. Add new code on top of legacy.
  3. Build new stack in parallel under `/apps`, retire legacy when the
     new stack ships.
- **Decision:** Option 3. The legacy app keeps running for the user and
  nothing is thrown away; the new product is built cleanly without
  entanglement. Legacy retires after Phase 8.
- **Consequences:** two build systems for a while; a clear migration
  moment; no risk of silently inheriting legacy constraints.

## ADR 002 — Python/FastAPI + Next.js split

- **Date:** 2026-11-27
- **Status:** Accepted
- **Context:** Backend has agents (Python-friendly), DB (SQLAlchemy),
  heavy document processing. Frontend is a data-dense operator UI.
- **Decision:** Python 3.12 + FastAPI + SQLAlchemy 2.x on backend;
  Next.js 15 + TypeScript + Tailwind + shadcn/ui on frontend.
- **Consequences:** two languages. Mitigated by `packages/shared-types`
  generated from backend Pydantic schemas.

## ADR 003 — PostgreSQL only, no dedicated graph DB in V1

- **Date:** 2026-11-27
- **Status:** Accepted
- **Context:** Spec names "construction knowledge graph" but the
  relationships are predominantly relational (companies, developments,
  participants, roles). PostGIS and pgvector cover spatial and semantic
  queries.
- **Decision:** PostgreSQL + PostGIS + pgvector only in V1. Revisit if
  graph traversal queries dominate latency.
- **Consequences:** no Neo4j operational burden; multi-hop queries use
  recursive CTEs.

## ADR 004 — Agents never touch the ORM

- **Date:** 2026-11-27
- **Status:** Accepted
- **Context:** Letting agents call SQL or ORM makes auditability,
  authorization, and testing impossible.
- **Decision:** Agents only invoke bounded tool functions registered on
  `AgentContext`. Those tools call services. Services call models.
- **Consequences:** more code (tool wrappers) but a clean seam for
  permissioning and mock testing.

## ADR 005 — No public external registration in V1

- **Date:** 2026-11-27
- **Status:** Accepted (spec requirement)
- **Context:** The spec is emphatic: value accrues before onboarding.
- **Decision:** External participants interact via email + signed
  URLs. No public signup. The "/signup" path exists only for internal
  operators.
- **Consequences:** must maintain a fast, high-quality signed-URL system
  (see Phase 5) and keep it audited.

## ADR 006 — Approval gate is the only path for external side effects

- **Date:** 2026-11-27
- **Status:** Accepted
- **Context:** Agents will draft many messages, tender packages, awards.
- **Decision:** Every side-effect action is an `approval_requests` row
  first. Side-effect services refuse to execute without an
  `approved_by` user id.
- **Consequences:** more ceremony on each release of agent capability,
  but a single, observable choke point.

## ADR 007 — Postgres-backed agent run queue

- **Date:** 2026-11-27
- **Status:** Accepted
- **Decision:** `agent_runs` rows are the queue. A worker process
  (`insani_api.workers.runner`) claims the oldest queued run with
  `SELECT … FOR UPDATE SKIP LOCKED`, executes it in one transaction, and
  records the outcome.
- **Why not dramatiq/Celery + Redis:** the run row already has to exist
  for audit, idempotency and the operator UI. A second system of record
  for the same job adds a dependency and a consistency problem without
  adding capability at V1 volumes.
- **Properties:** idempotency key unique per organization; up to 3
  attempts; a run whose worker dies is requeued after twice the time
  budget; a failed run's writes are rolled back; per-organization
  emergency stop (`organizations.agents_paused`).
- **Revisit when:** runs need sub-second pickup, fan-out, or more than a
  handful of concurrent workers.

## ADR 008 — Operator tokens in sessionStorage (interim)

- **Date:** 2026-11-27
- **Status:** Accepted for the internal operator console; revisit in Phase 8
- **Decision:** the web app keeps the access and refresh token in
  `sessionStorage`. They end with the browser tab.
- **Trade-off:** readable by script if an XSS bug exists. Mitigations:
  React escaping, no third-party scripts, 15-minute access tokens,
  single-use rotating refresh tokens. Production hardening should move
  the refresh token to an httpOnly, SameSite cookie.

## ADR 009 — Hand-built Tailwind components instead of shadcn/ui (for now)

- **Date:** 2026-11-27
- **Status:** Accepted for Phase 1
- **Decision:** Phase 1 screens use a small local component set
  (`apps/web/components/ui.tsx`). shadcn/ui is adopted when a screen
  needs components that are costly to hand-build (comboboxes, date
  pickers, data grids).

## ADR 010 — Halifax building permits as the first live source

- **Date:** 2026-11-27
- **Status:** Accepted
- **Source:** "PPL&C Building Permits Geolocated", Halifax Open Data
  (ArcGIS feature service). Read-only, public, no credentials.
- **Licence (read 2026-11-27):** Open Government Licence – Halifax v1.0.
  Grants a worldwide, royalty-free licence "including for commercial
  purposes". Requires the attribution "Contains information licenced
  under the Open Government Licence—Halifax." Excludes personal
  information and third-party rights. Says nothing about automated
  access. The console shows the attribution wherever this data exists.
- **What is ingested:** active new-build and addition permits at or above
  a value threshold (default $1M). Completed, expired, withdrawn and
  cancelled permits are skipped.
- **What is not stored:** the free-text work description (could contain
  names). The dataset has no applicant or owner fields.
- **Confidence:** the record is `verified` (the municipality is the
  permit issuer); the project value is `reported` (applicant's estimate).
- **Known data quality issue:** declared values are unvalidated at source
  (one single-detached house is listed at $775M). Values are shown as
  "declared value", never corrected silently.
- **No LLM:** the source is structured, so mapping is deterministic.

## ADR 011 — Entity resolution: exact keys merge, fuzzy matches ask

- **Date:** 2026-11-27
- **Status:** Accepted
- **Exact identity (automatic):** companies by `name_key` (legal name
  without punctuation or legal suffixes); developments by permit number
  for permit records, otherwise by normalised address.
- **Uncertain matches (human decides):** same address, same coordinates,
  similar company name (pg_trgm similarity ≥ 0.6), shared phone or
  website create a `duplicate_candidates` row. Nothing merges on its own.
- **Merge:** keeper's values win, loser fills blanks, evidence and
  foreign keys move, and an `entity_aliases` row stops discovery from
  recreating the merged record. Dismissed pairs are never raised again.
- **Why permits are not auto-merged by address:** several permits at one
  address can be separate buildings or phases; that is a judgement call.

## ADR 012 — Companies: public tender winners plus operator import

- **Date:** 2026-11-27 (revised the same day)
- **Status:** Accepted
- **Finding:** Nova Scotia does not publish its company registry as open
  data (the provincial portal was searched; only co-operatives and a few
  licence lists exist). Halifax publishes no business list. There is no
  open "every contractor" dataset.
- **Decision:** two routes for real companies.
  1. `ns_tenders` — vendors awarded public *construction* tenders, from
     the province's "Awarded Public Tenders" dataset. Licence read
     2026-11-27: Open Government Licence – Nova Scotia v1.1, commercial
     use permitted, attribution "Contains information licensed under the
     Open Government Licence – Nova Scotia", personal information excluded.
  2. Operator CSV import for lists the operator is entitled to use.
- **Coverage limit, stated in the UI:** firms that only do private work
  never appear in tender awards. This is a strong list of active public
  contractors, not a census.
- **Personal information:** award records include private individuals.
  A vendor is ingested only if its name carries a business marker (Ltd,
  Construction, Electric, …), is a single trade name, or follows "o/a".
  Others are skipped and counted, never stored. The filter is
  deliberately conservative and drops some real businesses.
- **Trades are inferred**, from the company's name and the wording of
  tenders it won, stored at the `inferred` tier as unverified
  capabilities. Award counts and totals are `verified` (the province's
  own records). The dataset does not say where a vendor is based.
- **No directory is scraped.** Google Places (paid, storage-restricted)
  and trade-association directories (terms vary) remain unexamined.
- **Importing or discovering contacts nobody.** Outreach stays behind the
  approval gate and the CASL review (Phase 4).

## ADR 013 — Pre-permit pipeline from Halifax planning data

- **Date:** 2026-11-27
- **Status:** Accepted
- **Sources (same licence as ADR 010):** planning applications
  (rezonings, development agreements, site plan approvals), subdivision
  applications creating ≥ 5 new lots, and land use approvals for new
  buildings other than houses and sheds. Cancelled, denied and withdrawn
  files are skipped; planning and subdivision files older than five
  years are skipped.
- **Not stored:** free-text descriptions, the planner's name, and the
  legal owner names on subdivision files (often individuals).
- **One project, several records:** a site can have a planning file, a
  land use approval and a building permit. They are kept as separate
  records and offered for linking in Data review (same address or map
  location), not merged automatically.
- **Polite client:** the city rate-limits bursts ("Too many requests").
  Requests are sequential with a pause between pages and sources, and
  back off and retry twice before failing the run.

## ADR 014 — Company name matching compares the distinctive part

- **Date:** 2026-11-27
- **Status:** Accepted (refines ADR 011)
- **Problem:** plain trigram similarity flagged 480 pairs on real data,
  mostly unrelated firms sharing a generic word ("X Construction" vs
  "Y Construction").
- **Decision:** trigram similarity only shortlists (≥ 0.45). A pair is
  flagged when the names match ≥ 0.85 after generic trade words are set
  aside. On the same data this flags about 200 pairs, which on sampling
  are overwhelmingly spelling variants of one firm.

## ADR 015 — Company research: the model proposes, code decides

- **Date:** 2026-11-30
- **Status:** Accepted. First live run on 2026-11-30 (by the operator):
  3 companies, 34 facts stored, none rejected, about $0.42 per company
  on `claude-opus-5-5`. Accuracy of those facts has not been audited.
- **What it does:** for each company, one Claude request with server-side
  web search and web fetch, given the company's name and the public
  tenders it won. The model reports through a strict-schema tool:
  match confidence, facts (each with the URL of the page stating it),
  and trades (each marked as stated on a page or concluded from tenders).
- **What code enforces, regardless of what the model says:**
  - a fact is stored only if its source URL is a page the search tools
    actually returned in that request;
  - per-field format checks (phone, postal code, province, year, …);
  - email is stored only for role mailboxes (info@, office@, …), so a
    person's own address is never kept; the prompt also forbids names of
    individuals and mobile numbers;
  - a "low" or "not found" match stores nothing;
  - existing values are never overwritten; a differing finding appears
    as evidence beside them;
  - trades stated on a page are `reported`; trades concluded from tender
    history are `inferred`. Researched trades replace keyword guesses but
    never an operator-verified capability.
- **Untrusted content:** web pages can contain text aimed at the model.
  The model has no tools here except search, fetch and the fixed report
  schema, and its report passes the checks above, so the worst a hostile
  page can do is get one wrong, sourced, format-valid fact stored at the
  `reported` tier with its URL attached.
- **Spend:** each run stops before a lookup that could exceed
  `MAX_AGENT_DOLLARS_PER_RUN` (default $2). Finished lookups are
  committed one by one, so a failure never discards paid work. Cost per
  company is an estimate from token counts until measured live.
- **Model:** `claude-opus-5-5` at medium effort, with server-side refusal
  fallback. `ANTHROPIC_MODEL_RESEARCH` switches to a cheaper model.
- **No key, no research:** without `ANTHROPIC_API_KEY` the run fails with
  that message. Nothing is simulated.

## ADR 016 — Trade packages by rule; ranking by transparent weights

- **Date:** 2026-11-30
- **Status:** Accepted
- **Requirements are inferred by rule, not by a model.** A permit record
  carries a type, storeys, units and a declared value. A model would have
  nothing more to read, so a fixed table maps building kind to the trade
  packages such a project normally needs. Every requirement is tier
  `inferred` and says so in its text; none is a tender (working rule 6).
- **Package values** are a rule-of-thumb share of the applicant's
  declared value, ±40%, marked "do not use in external communication".
  The shares are round industry rules of thumb, not sourced data.
- **Implausible values are skipped.** A low-rise residential project
  declared above $15M per unit gets no opportunities (one house is on
  record at $775M). The count is reported on the run.
- **Thresholds:** by default only projects of $10M+ or 50+ units. On the
  current data that is 206 projects and about 3,300 opportunities. Any
  single project can be processed on request.
- **Ranking** is a weighted average of six factors (trade fit, location,
  public experience, size fit, qualifications, recent activity), each
  0–1. Weights are per organization and editable in Settings.
- **Unknown never helps.** A factor with no data contributes zero, and
  "evidence completeness" reports how much of the weight rested on known
  facts. This deliberately ranks well-documented companies above
  unknown ones; researching a company is how it moves up.
- **Excluded:** companies marked inactive or do-not-contact.
- **Stages:** ranking moves an opportunity discovered → researched →
  matched. Those are internal stages; nothing contacts anyone.
- **Bulk merge** applies only to company pairs whose distinctive names
  are identical. Project pairs are always decided one at a time.
- **Known weakness:** a site with both a planning file and a permit is
  two records until linked, so its packages appear twice.

## ADR 017 — Outreach: consent gate, approval gate, and no system sending yet

- **Date:** 2026-11-30
- **Status:** Accepted. Not legal advice; the operator owns the CASL and
  privacy judgement.
- **Consent gate (code, three times).** A draft is refused unless the
  contact has a recorded, unexpired basis for email and is not
  suppressed, and the company is not do-not-contact or inactive. The
  same check runs again at approval and again when a message is marked
  sent. The system records the basis an operator asserts (express,
  existing business relationship with a two-year expiry, or conspicuous
  publication with the page's URL) and who asserted it. It does not
  decide whether that basis is legally sufficient.
- **Research never grants consent.** A general mailbox found by web
  research becomes a contact with no basis recorded.
- **Approval gate.** A draft exists only with a pending approval request.
  Rejection marks it rejected; nothing is sent.
- **Fixed message parts.** Every message ends with a statement that it is
  an early enquiry about an inferred need and not a tender, then the
  sender's legal name, mailing address and reply address, then how to
  unsubscribe. These are added by code; neither the model nor an operator
  editing the draft can remove them. Drafting is refused until the sender
  details are filled in.
- **Wording check.** Procurement-document language, award claims, acting
  "on behalf of the owner", dollar figures and pressure wording raise
  risk flags on the approval. They warn; a person decides. Package value
  estimates are never given to the drafting model.
- **Sending.** No email provider is built. Approving a message makes it
  "approved"; the operator sends it from their own email and records
  that. A provider registry exists and is exercised by tests, and it
  dispatches only when a provider is configured *and*
  `EXTERNAL_ACTIONS_ENABLED=true`.
- **Unsubscribe.** Replying "unsubscribe" always works and is recorded by
  the operator. A one-click link (signed token, no login) is added only
  when `API_PUBLIC_URL` is a public address, so no message ever carries a
  dead link. Either route suppresses the address immediately, withdraws
  unsent messages to it, and cannot be reversed from the console.
- **Replies** are logged by hand (interested / not interested /
  unsubscribe / other). There is no mailbox integration.
- **Drafting.** Claude writes the editable part when a key is configured;
  otherwise, or if the call fails, a fixed template is used and the draft
  says so. Model drafting has not been run against the live API.

## ADR 018 — Procurement by secure link; sealed bids; recorded awards and fees

- **Date:** 2026-11-30
- **Status:** Accepted
- **Two approvals before suppliers can bid.** The buyer approves the
  request on a private page (signed, expiring token; no account), and an
  operator approval request must then be approved. Editing the request
  after the buyer approved voids that approval. Buyer approval is
  idempotent: a second click changes nothing.
- **Who can be invited.** Only companies marked interested, qualified or
  active participant, so nobody receives a bid invitation cold.
- **Tokens.** Buyer and supplier tokens are random 256-bit values; only
  their SHA-256 hash is stored. A link is shown once; creating a new one
  cancels the old. Supplier links work only once the request is issued.
- **Bid confidentiality.** A supplier token reaches exactly one
  invitation. Responses contain that supplier's own bid, published
  answers, and its own questions; never another bidder's name, price or
  question. Asking for another bid by id returns 403 whether or not it
  exists.
- **Sealed until close.** Operators see who has bid but no amounts until
  the deadline has passed and bidding is closed. After the deadline
  suppliers get 410 on any change.
- **Questions.** Private to the asker until an operator publishes the
  answer; published answers never name the asker.
- **Comparison is arithmetic, not judgement.** Bids are laid side by side
  with price against the median, validity, exclusions and flags (missing
  insurance or WCB confirmation, more than 30% below the median). No
  model is involved and nothing is recommended beyond the facts.
- **Awards are the buyer's.** An operator records the buyer's choice and
  who made it; a second approval is required before it takes effect.
  Rejecting returns the opportunity to the comparison stage. The system
  never selects a winner.
- **Fees are recorded, not charged.** The agreement (percentage or fixed,
  with who agreed and when) must exist before a fee can be earned; the
  amount is computed in code from the awarded value; invoiced and
  collected are separate steps and collection needs a payment reference.
  The system does not issue invoices or take payment (excluded from V1).
- **Links are delivered by the operator**, as with outreach. Buyer and
  supplier pages need the web app reachable from the internet.
- **Not built:** file attachments (drawings, specifications, bid
  documents); addenda as versioned documents; multi-round bidding.

## ADR 019 — Materials and equipment on the same engine

- **Date:** 2026-11-30
- **Status:** Accepted
- **No fork.** Material supply and equipment hire are categories of type
  `material` and `equipment`. Requirements, opportunities, the state
  machine, matching, outreach and procurement are shared unchanged.
  Matching keys a capability by `type:slug`, so "concrete" the trade and
  "concrete" the material are distinct with different suppliers.
- **Generation is opt-in per marketplace** (trades only by default), since
  each large project adds about 9 material and 8 equipment opportunities
  to its 17 trade ones.
- **Values.** Material packages use a rule-of-thumb share of declared
  project value, like trades. Equipment hire is never priced: rental
  periods are unknown.
- **Suppliers** come from non-construction public awards whose
  description names a construction material or piece of equipment
  (`ns_supply`). This is thin: about 105 vendors, concentrated in lumber,
  mechanical equipment and generators, and a hit only shows the vendor
  was once paid for something described that way. Several material
  categories have no known supplier at all.

## ADR 020 — Closing gaps: buyer confirmation, attachments, SMTP, lockout

- **Date:** 2026-12-02
- **Status:** Accepted
- **The buyer confirms the need themselves.** An operator creates a
  private link; on it the named buyer says the need is real and quotes
  may be collected, or real but not yet, or not needed. The first answer
  stands. "Authorized" moves the opportunity to *buyer authorization
  obtained* and changes the requirement from `inferred` to `confirmed`;
  "not needed" disqualifies it. This replaces operator-asserted stage
  moves as the evidence that a buyer agreed (manual moves remain
  possible and are audited).
- **Attachments** live in a folder on the server (`UPLOAD_DIR`) under
  random names. Type is decided from the file's leading bytes against a
  short allow-list (PDF, PNG, JPG, DOCX, XLSX, DWG); 15 MB each, 20 per
  request or bid; always served as a download, never rendered. Request
  files are part of what the buyer approves, so adding or removing one
  voids their sign-off, and they freeze on issue. Bid files are sealed
  with the bid: only that supplier can fetch them until bidding closes.
  Not scanned for viruses. Object storage (S3) is not used.
- **SMTP provider.** `EMAIL_PROVIDER=smtp` sends an approved message
  through the operator's own mail server, with a correlation header. It
  is used only when `EXTERNAL_ACTIONS_ENABLED=true`. A failed send fails
  the approval and records nothing as sent. Credentials are never sent
  over an unencrypted connection. Tested against a mail server run
  inside the test suite; never against a real mailbox.
- **Sign-in lockout.** Five wrong passwords in a row lock an account for
  15 minutes; the response is the same as a wrong password. Users can
  change their own password (signing out other sessions) and an admin
  can reset another user's, which also unlocks it.
- **Research budget per run** can be raised by the operator for one run,
  up to `RESEARCH_MAX_DOLLARS_PER_RUN` (default $25).

## ADR 021 — Do the work for both sides: supplier pages, project briefs, autopilot

- **Date:** 2026-12-02
- **Status:** Accepted
- **Why.** The product asked outsiders for effort before giving them
  anything, and waited for the operator to push every step.
- **Supplier page.** Each company has a private page (signed link, 60
  days, no account) listing the real projects that fit what it does,
  largest first, with one click for "interested" or "not for us". It can
  correct its trades and agree to be emailed. Effects, all in code:
  - "interested" puts the company first on that shortlist and marks it
    interested; "not for us" removes it from that shortlist;
  - the company's own statement of its trades replaces our guesses and
    is stored at the `confirmed` tier;
  - a ticked "you may email me" records express consent with who and
    when. It never overrides an earlier unsubscribe.
- **Project brief.** One link per project for the developer: every
  inferred package with how many firms we can approach and how many are
  already interested. They choose, per package, quotes now / needed but
  not yet / not needed. The first answer stands. "Quotes now" confirms
  the requirement, walks the opportunity to *buyer authorization
  obtained*, and drafts the request for quotes with a scope paragraph
  built from the public record and clearly marked as a draft to replace.
- **Neither page shows a dollar estimate or names another company.**
  Package estimates stay internal; a developer sees counts of firms, a
  contractor sees projects.
- **Outreach emails carry the company's page link** when the web app is
  at a public address, so the ask becomes "see what fits you" rather than
  "reply to us". Still drafted, still approved, still sent by the operator.
- **Today page.** A deterministic list of next actions, rebuilt from
  current state on every load: approvals, requests at a step needing a
  person, unsent and unanswered messages, companies that said yes, the
  largest projects whose developer has not been asked, the most-shortlisted
  companies we know nothing about, duplicates.
- **Autopilot (Agent 09).** Once a day when switched on, or on demand:
  refresh projects and companies, merge exact-name company duplicates,
  generate and rank opportunities for the largest projects, and research
  the most-shortlisted unknown companies within a daily dollar budget. A
  failing step is reported and the rest continue. It contacts nobody and
  approves nothing.
- **Policy change:** autopilot merges exact-name company duplicates
  without asking (ADR 011 required a person). Only pairs whose
  distinctive names are identical; project pairs still need a person.
- **Limits.** Supplier and project links are signed tokens, not stored
  ones: they cannot be cancelled one at a time. A supplier link dies if
  the company is marked do-not-contact or inactive; a project link dies
  if the developer is changed. Both pages only reach outsiders once the
  app is hosted.
