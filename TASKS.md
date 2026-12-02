# Mardana — Task Backlog

**Last updated:** 2026-11-27

Status codes: `[ ]` todo · `[~]` in progress · `[x]` done and verified ·
`[!]` blocked. An item is `[x]` only when it has been run and tested.

## Phase 1 — Foundation (complete)

### Verified by automated tests (`cd apps/api && pytest`, 25 tests)

- [x] Operator auth: one-time bootstrap, login, rotating single-use
      refresh tokens, logout; no public signup
- [x] Role checks: read-only cannot write; only admin/operator approve;
      only admin manages users and the emergency stop
- [x] Every `/v1` route except the auth entry points rejects anonymous calls
- [x] Tenant isolation across developments, companies, evidence,
      opportunities, agent runs and approvals
- [x] Development and business discovery agents over mock adapters:
      rows created, one evidence row per field per source, re-running
      creates no duplicates
- [x] Agent run queue: idempotency keys, input validation, retry then
      fail, rollback of a failed run's writes, emergency stop
- [x] An agent cannot call a tool it was not granted
- [x] `DISCOVERY_MOCK=false` fails the run loudly instead of silently
      using mock data
- [x] Approval gate: approve executes and resumes the run; reject cancels
      it; expired, already-decided, handler-less and external (while
      disabled) actions are refused
- [x] Opportunity state machine: no skipped stages; tender issuance
      refused without a buyer-approved procurement event

### Verified by running it

- [x] `alembic upgrade head` on an empty database; `alembic check`
      reports no drift
- [x] API, worker and web console started together; browser walkthrough
      of setup, discovery, evidence drawer, company detail, opportunity
      create and transition, approve, emergency stop, sign-out
- [x] `npm run typecheck` and `npm run build`
- [x] `python -m insani_api.seed`

### Not verified / known gaps

- [!] PostGIS and pgvector: not installed in the build sandbox, not used
      by the schema yet, never exercised
- [ ] Windows run instructions in README are written but were only
      executed on Linux
- [ ] Models exist for procurement events, bids, invitations,
      transactions and revenue, but there are no endpoints or tests for
      them yet (Phases 5–6). The contract-award, fee and revenue
      prerequisites in the state machine are therefore untested.
- [ ] No web search, geocoding, email, object storage or LLM calls yet
- [ ] No frontend unit tests; the browser walkthrough is not a committed
      test suite
- [ ] shadcn/ui not adopted (ADR 009); light theme only

## Phase 2 — Market discovery (complete for developments)

### Verified by automated tests (50 tests total)

- [x] Halifax permit adapter: field mapping, paging, filters, and that
      source errors fail the run instead of being swallowed (tested
      against responses recorded from the real service)
- [x] Permit discovery: evidence per field with the right tier
      (`verified` record, `reported` value), licence attribution shown,
      re-running creates nothing new
- [x] Company import: provenance with a source URL, `inferred` and no
      evidence without one, legal-suffix variants treated as one company,
      unknown trades reported, validation, roles
- [x] Possible duplicates: same address, similar name, shared phone;
      merge keeps evidence and is not undone by the next discovery run;
      dismissed pairs are not raised again; tenant and role checks
- [x] User management: role change, deactivation revokes sessions,
      no self-lockout
- [x] Scheduled discovery: one run per agent per interval, paused
      organizations skipped
- [x] Development filters and ordering
- [x] Planning, subdivision and land use mapping; owner names, planner
      names and free text never leave the adapter
- [x] Rate-limit handling: back off, retry, then fail the run
- [x] Tender-award companies: spellings collapsed, award history as
      `verified` evidence, trades as `inferred`, possible individuals
      skipped and counted
- [x] All four Halifax sources in one run; a source of the wrong kind
      fails the run
- [x] Company name matching ignores generic trade words

### Verified by running it

- [x] Live discovery through the worker on a fresh database:
      951 Halifax projects (431 permits, 231 planning, 145 subdivisions,
      144 land use) in 13 s and 1,144 companies in 14 s; second runs
      created 0
- [x] Both migrations on an empty database, down and up again, no drift
- [x] Browser walkthrough on a fresh database with live data: discovery,
      table paging and filters, map markers, evidence drawer, merge and
      dismiss, CSV import, user add / role change / deactivate

### Not verified / known gaps

- [!] Map background tiles (OpenStreetMap) could not load in the build
      sandbox; markers, sizing and click-through were verified, the
      street map behind them was not
- [ ] Company coverage is public-tender winners only (ADR 012).
      Private-work-only firms are missing; 152 vendor names were skipped
      as possible individuals, some of which are real businesses.
- [ ] Companies have no location, contact details or website: the award
      data has none. Trades are guesses for 726 of 1,144 and absent for
      the rest.
- [ ] 326 possible duplicates wait in Data review on a fresh load (122
      project links, 204 company spellings). There is no bulk action yet.
- [ ] A site's planning file, land use approval and permit are separate
      records until linked by hand
- [ ] Declared permit values are not sanity-checked (one house is listed
      at $775M at source). A plausibility flag belongs in Data review.
- [ ] Permits without a civic address (29 of 431) are named by permit
      number and parcel ID
- [ ] Provincial and federal projects and open tenders are not ingested
- [ ] Windows run instructions still only executed on Linux
- [ ] No frontend unit tests; browser walkthroughs are not a committed
      suite

## Company research (built; first live run done by the operator)

### Verified by automated tests (59 tests total), with the model call scripted

- [x] Request sent to Claude: model, web search and fetch tools, strict
      report schema, refusal fallback, no forced tool choice
- [x] Only facts whose source page the search tools returned are stored;
      malformed values, personal email addresses and unsourced trades
      are rejected; a low-confidence match stores nothing
- [x] Existing values are not overwritten; trades from pages are
      `reported`, from tender history `inferred`
- [x] A run stops at the dollar cap without half-finished companies;
      finished lookups survive a later failure
- [x] Without an API key the run fails with a clear message
- [x] One-company research endpoint; roles and tenant checks

### Not verified

- [x] First live run (operator's machine, 2026-11-30): 3 companies,
      34 facts stored, 0 rejected, about $0.42 per company on
      claude-opus-5-5. All ~1,100 would cost roughly $480.
- [ ] How often the model finds the right company, and how often its
      facts are right, is unmeasured. Spot-check the first batch by hand.
- [ ] The Anthropic organization must have web search enabled in the
      Console, or lookups will fail.

## Phase 3 — Opportunity generation (complete)

### Verified by automated tests (65 tests total)

- [x] Package rules per building kind; no general-contracting package
      once a permit is issued; unknown type and implausible value skipped
- [x] Generation is idempotent; package value maths; every requirement
      is labelled inferred and "do not use in external communication"
- [x] Scoring: unknown factors add nothing; evidence completeness is
      reported separately; changing weights re-ranks (pure and via API)
- [x] Do-not-contact companies are never offered; trades with no known
      company stay unranked
- [x] Stages cannot be skipped after matching; tenant and role checks
- [x] Bulk merge only touches 100% company name matches
- [x] Demand-versus-supply figures per trade

### Verified by running it on the full real dataset

- [x] 206 projects produced 3,282 opportunities and 31,344 ranked
      matches in 27 seconds
- [x] Browser walkthrough: board, trade filter, table, detail page with
      factor breakdown, stage move, re-rank, weights save and reset,
      bulk merge (56 company pairs merged), market intelligence page

### Not verified / known gaps

- [ ] Whether the rankings are *good* is unjudged. They are explainable
      and follow the weights; nobody with trade knowledge has reviewed them.
- [ ] Almost all companies have only an inferred trade and no known
      location, so most scores sit in a narrow band (about 40–55) and
      "location" mostly reflects whether a Halifax body awarded them work
- [ ] Package shares are round rules of thumb, not sourced figures
- [ ] 3,282 opportunities is a lot to work through; there is no
      prioritisation beyond sorting by estimated value
- [ ] A site with a planning file and a permit yields its packages twice
- [ ] Opportunities are not regenerated or closed when a project's
      status changes

## Phase 4 — Commercial activation (complete; the system itself sends nothing)

### Verified by automated tests (76 tests total)

- [x] Drafting is refused, leaving nothing behind, without sender
      details, without a recorded basis, to a suppressed address, to a
      do-not-contact company, or twice for the same contact
- [x] Recording a basis needs explicit confirmation and something
      checkable; a suppression cannot be overridden
- [x] Every message carries the not-a-tender statement, sender identity
      and address, and an unsubscribe route; edits cannot remove them;
      risky wording is flagged; no dollar figure reaches the model
- [x] Approval with no provider sends nothing; rejection is audited and
      sends nothing; with a provider and external actions on, the
      adapter receives the message with a correlation id
- [x] Consent is re-checked at approval and at manual send
- [x] Unsubscribe by link (no login) and by reply; pending messages to
      that address are withdrawn; forged tokens do nothing
- [x] Agent drafts only for contacts with consent and reports why others
      were skipped; tenant and role checks

### Verified by running it (full dataset, in a browser)

- [x] Refusal with reason → sender details → add contact → record basis
      → draft → edit and wording flags → approve → copy → mark sent →
      record reply → recipient unsubscribes on the public page

### Not verified / known gaps

- [!] **AI drafting has not been run against the live API.** Tests use a
      scripted model. Without a key, or on failure, the template is used.
- [!] **No email provider exists.** The system cannot send. That is
      deliberate until a provider is chosen and the CASL review is done.
- [ ] The one-click unsubscribe link only appears once the API is hosted
      at a public address; until then unsubscribe is by reply, and acting
      on it depends on the operator recording it
- [ ] Almost no company has a contact yet: research finds a general
      mailbox for some; the rest need a contact added by hand
- [ ] The basis for contact is whatever the operator asserts. Whether it
      satisfies CASL is not checked by the system.
- [ ] Replies are logged by hand; no mailbox is read
- [ ] No screen for buyer-side (developer) outreach

## Phases 5 and 6 — Procurement, award and fees (complete)

### Verified by automated tests (80 tests total)

- [x] A request cannot start before buyer authorization or without a
      named buyer; cannot be issued without buyer sign-off and an
      operator approval; editing after sign-off voids it
- [x] Buyer approval is idempotent; forged, expired and superseded
      links return 403
- [x] Only interested companies can be invited
- [x] A supplier cannot read another supplier's bid by any route, and
      its page never contains another bidder's name, price or question
- [x] Operators cannot see amounts before close; after the deadline
      every supplier change returns 410
- [x] Questions are private until published; published answers are
      anonymous
- [x] Comparison flags and shortlist; comparing awards nothing
- [x] Award needs a named decider and a second approval; rejection
      rolls back; a bid from elsewhere is refused
- [x] Fee steps in order only; amount computed from the agreement;
      earned, invoiced and collected totals are distinct

### Verified by running it (browser, separate buyer and supplier sessions)

- [x] Set buyer → draft → invite → buyer approves on their page → issue
      → approve → two suppliers bid on their pages, one asks a question →
      sealed view → close → compare → record award → approve → fee
      agreed, earned, invoiced, collected → revenue page

### Not verified / known gaps

- [ ] Buyer and supplier pages have only been opened on localhost. Real
      outside parties need the app hosted at a public address.
- [ ] No attachments: drawings, specifications and bid documents cannot
      be uploaded
- [ ] The path to "buyer authorization obtained" is a series of manual
      stage moves; nothing verifies the buyer really said yes
- [ ] Developers are not known from permit data; the buyer is whoever
      the operator names
- [ ] One round of bidding only; no addenda, no re-bid

## Phase 7 — Marketplace expansion (complete)

### Verified by automated tests (83 tests total)

- [x] Material and equipment package rules; equipment is never priced
- [x] Supplier aggregation from public supply awards
- [x] One API and one state machine for all three marketplaces; the
      trade and the material of the same name stay separate

### Verified by running it (full dataset, live source, browser)

- [x] 105 suppliers ingested live; 3,158 material and equipment
      opportunities generated and ranked; three marketplace views

### Known gaps

- [ ] Supplier coverage is thin and several material categories have no
      known supplier (drywall, roofing materials)
- [ ] Equipment hire has no quantities, durations or values

## Phase 8 — Production readiness (partly complete)

### Verified

- [x] 86 backend tests pass on current library versions
- [x] `scripts/e2e_smoke.js` passes in a real browser on a fresh database
- [x] Full procurement-to-revenue browser flow re-run after the library
      upgrades
- [x] Alerts fire at the documented thresholds (worker stalled, failure
      rate over 5%, approval older than 24 h, public pages failing)
- [x] Backup restored to a fresh database with identical row counts;
      restore refuses a non-empty target
- [x] `pip-audit` and `npm audit` report no known vulnerabilities

### Not verified / not done

- [!] **Docker and compose files have never been built or run.**
- [!] **The Windows backup script has never been run.**
- [ ] Alerts appear only in the console
- [ ] No evaluation of how accurate AI research and AI drafting are
- [ ] No continuous integration
- [ ] The known weaknesses listed in `docs/SECURITY.md`
- [ ] The app has never been hosted or used by an outside party

## Gap closing (2026-12-02)

### Verified by automated tests (92 tests total)

- [x] Lockout after five wrong passwords; password change signs out
      other sessions; admin reset unlocks; roles and tenants enforced
- [x] A research run can be given a larger budget, up to the ceiling
- [x] SMTP: a message is really delivered to a mail server run inside
      the test; nothing is sent while external actions are off; a failed
      send leaves the message awaiting approval
- [x] Buyer confirmation: first answer stands; "authorized" moves the
      stage and marks the requirement confirmed; forged and superseded
      links fail
- [x] Attachments: disguised and oversized files refused; names cannot
      escape the folder; changing files voids buyer sign-off; a supplier
      cannot fetch another's bid file; bid files sealed until close

### Verified in a browser

- [x] Buyer answers on their page and the opportunity advances by itself
- [x] Upload and download on the operator, buyer and supplier pages

## Proactive marketplace (2026-12-02)

### Verified by automated tests (98 tests total)

- [x] Supplier page: only fitting projects, no rivals and no money
      shown; "interested" ranks the company first, "not for us" removes
      it; self-stated trades stored as confirmed; ticked consent recorded
      as express and never overrides an unsubscribe; do-not-contact
      kills the link
- [x] Project brief: counts only; many packages answered at once; first
      answer stands; authorized packages get a drafted request; the link
      dies if the developer is changed
- [x] Today list contents and order; tenant isolation
- [x] Autopilot: daily scheduling once per day; continues past a failed
      source; researches only with a key and a budget, inside the
      budget; contacts nobody
- [x] Outreach carries the company's page link only when reachable

### Verified in a browser on the full dataset

- [x] Sign-in lands on Today; developer answers three packages and two
      requests appear drafted; contractor marks projects and corrects
      trades and the operator sees it; autopilot ran against the live
      sources (6 new projects, 5,765 opportunities ranked)

### Known gaps

- [ ] Both pages are reachable by outsiders only once the app is hosted
- [ ] No automatic follow-up drafts; follow-ups are Today items
- [ ] Supplier and project links cannot be cancelled individually
- [ ] The drafted request scope is a placeholder the operator must replace
- [ ] A contractor's page lists at most 25 projects, largest first

## What is still missing, and why

Needs something only the operator can provide:

- [!] **Hosting.** Buyer and supplier links work only on this computer.
      The Docker files remain unbuilt and unrun.
- [!] **A real mailbox for sending**, and the anti-spam (CASL) review
      before switching it on. SMTP has never been tried on a real server.
- [!] **A fuller company list** (paid directory, association list, or the
      provincial registry). Coverage is public-award winners only.
- [!] **Money for research.** 3 of about 1,150 companies are researched.

Not built:

- [ ] Reading a mailbox (replies are logged by hand)
- [ ] Alerts by email or pager
- [ ] Virus scanning of uploads; object storage
- [ ] Automatic linking of a site's planning file and permit
- [ ] Multi-round bidding and addenda
- [ ] Multi-factor sign-in; "forgot password" by email
- [ ] Measured accuracy of AI research and AI drafting
- [ ] Windows backup script is still unrun; no independent security review

## Legacy retirement

- [ ] After Phase 8, archive `insani-backend/`, `insani-project/`, and
      `insani-complete/` to a `legacy/` folder. Until then the legacy
      app still runs as before.
