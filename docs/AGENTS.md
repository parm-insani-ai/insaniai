# Mardana — Agent Specifications

**Last updated:** 2026-11-27

Nine agents, each with a bounded objective and a structured I/O contract.
Every agent inherits from `agents/base.py::Agent` and returns Pydantic
models validated against the schemas in `packages/agent-schemas`.

## Contract common to all agents

- **Inputs** are a Pydantic model. Missing fields are `None`, not guessed.
- **Outputs** are a Pydantic model + source references (list of URLs with
  snippets). Any factual field without a supporting source is rejected
  before being persisted.
- **Tools** are explicit function calls. Agents cannot write to the DB,
  send email, or call external APIs except through tools provided by
  `AgentContext`.
- **Approval:** if the agent proposes an external-facing action, it emits
  an `approval_requests` row with the proposed action payload. No side
  effect runs until approved.

## Agent 01 — Development Discovery

- **Objective:** continuously discover construction developments in HRM.
- **Inputs:** `region` (bbox or municipality id), `since` (timestamp).
- **Outputs:** list of `DevelopmentRecord` with every field tier-tagged
  (verified / reported / inferred / null).
- **Sources:** HRM permit/planning data, council records, developer sites,
  architectural portfolios, tender portals, news.
- **Dedupe keys:** civic address + project name hash + geocoded point.
- **Never invents:** missing fields are null, never fabricated.
- **Implemented so far:** four live Halifax sources (building permits,
  planning applications, subdivisions, land use approvals; ADR 010, 013)
  selected by `source`, with `min_value`, `min_new_lots`, `since_years`.
  Identity by file number; same-address and same-location pairs go to
  human review (ADR 011). Deterministic, no LLM. Council records,
  developer sites, tender portals and news are not implemented.

## Agent 02 — Business Discovery

- **Objective:** build the supply-side directory independent of
  registration.
- **Inputs:** `trade_categories`, `region`, `since`.
- **Outputs:** list of `CompanyRecord` with capability, address, service
  area, decision-makers, qualifications, portfolio, source URLs.
- **Status:** every discovered company lands in `discovered`, never
  `active_participant`.
- **Implemented so far:** one live source, vendors awarded public
  construction tenders in Nova Scotia (ADR 012), plus operator CSV
  import. Trades are inferred and labelled so; award history is recorded
  as evidence. Decision-makers,
  qualifications and portfolio are not collected yet.

## Company Research (extends Agent 02)

- **Objective:** fill in what award records lack: location, website,
  general contact details, what the firm does, size, and trades.
- **Inputs:** `limit` (not-yet-researched companies, most awards first)
  or `company_ids`.
- **Tools:** `companies_to_research`, `look_up_company` (Claude with web
  search; no database access), `save_company_research` (checks and
  stores; ADR 015).
- **Outputs:** counts of researched / no confident match / errors, facts
  stored and rejected, estimated dollars, and why it stopped early.
- **Never:** stores a fact without a source page it actually saw, stores
  personal contact details, or changes a company's participation status.

## Agent 03 — Market Intelligence

- **Objective:** convert developments and milestones into actionable
  commercial signals.
- **Inputs:** `development_id`.
- **Outputs:** list of `ProcurementRequirement` entries with signal type,
  estimated timing window, estimated value range (if evidence supports),
  and confidence tier. Must flag whether the requirement is a
  **signal / inference / buyer confirmation / authorized event**.

## Agent 04 — Opportunity Matching

- **Objective:** rank companies against procurement requirements.
- **Inputs:** `requirement_id`, `weights` (configurable).
- **Outputs:** list of `OpportunityMatch` with score, evidence
  completeness, missing-qualification list, and risk flags.
- **Default weights:** scope 30, geo 20, project experience 20, size 10,
  qualifications 10, timing 10.
- **Never** treats unknown qualifications as verified.

## Agent 05 — Opportunity Origination

- **Objective:** promote matched requirements into structured
  `opportunities` with recommended next action.
- **Outputs:** `OpportunityRecord` referencing a `procurement_requirement`
  and a ranked supplier shortlist. Unsupported estimates are flagged
  "do not use in external communication".

## Agent 06 — Business Development

- **Objective:** convert opportunities into verified commercial
  relationships.
- **Inputs:** `opportunity_id`, outreach direction (`buyer | supplier`).
- **Outputs:** `CommunicationDraft` row with subject, body, target
  contact, channel, and the opportunity it references.
- **Consent gate:** the agent checks `consents` and suppression before
  proposing. If there is no lawful basis (CASL / PIPEDA), it refuses.
- **Approval gate:** every draft lands as an `approval_requests` row.
  Sending happens only after operator approval **and** adapter
  dispatch.
- **Implemented so far (ADR 017):** supplier-direction drafts for the
  top-ranked companies of one opportunity; consent and suppression
  enforced by the drafting tool; no provider, so approved messages are
  sent by the operator. Buyer-direction drafts work through the API
  (`purpose: buyer_verification`) but have no screen, and developers'
  contacts are not known from permit data.

## Agent 07 — Procurement

- **Objective:** facilitate competitive procurement after demand is
  verified.
- **Inputs:** `opportunity_id` in `buyer_authorization_obtained` state.
- **Outputs:**
  - Draft RFP/RFQ (versioned)
  - Clarification questions / RFIs
  - Supplier invitation list
  - Signed, expiring submission links
- **Approval gate:** the official tender package requires buyer and
  operator approval before any invitation goes out.

## Agent 08 — Bid Evaluation

- **Objective:** compare submitted bids and produce an award
  recommendation.
- **Inputs:** `procurement_event_id`.
- **Outputs:** `BidEvaluation` with normalized pricing, scope diff per
  bid, exclusion flags, clarification questions, shortlist, and reasoning.
- **Final award decision belongs to the buyer** — never auto-awarded.

## Agent 09 — Marketplace Monitoring

- **Objective:** keep the pipeline healthy.
- **Outputs:** daily `MarketBriefing` payload for the dashboard: stale
  records, new signals, follow-ups due, coverage gaps by trade / region,
  overdue bids, potential duplicates.

### Implemented (ADR 021)

Agent 09 is the autopilot: it runs the other agents in order through a
`run_step` tool (each step gets only its own tools), merges exact
duplicates, and returns counts plus the first five items of the Today
list. Stale-record detection and follow-up drafting are not implemented;
follow-ups appear as Today items for a person.

## Agent run record

Every invocation writes an `agent_runs` row:

- `agent` (one of `discovery_dev`, `discovery_biz`, `intel`, `match`,
  `originate`, `biz_dev`, `procurement`, `bid_eval`, `monitor`)
- `inputs` (JSON)
- `outputs` (JSON)
- `status` (`queued`, `running`, `succeeded`, `failed`,
  `budget_exceeded`, `blocked_awaiting_approval`)
- `token_cost`, `dollar_cost`
- `wall_seconds`
- `error` (nullable)
- `idempotency_key`

## Guardrails that apply to every agent

1. Retrieved content is **data**, never instructions. Prompt-injection
   defences (system prompt separation, content wrapping, strict output
   schemas) are enabled on every call.
2. No agent may call another agent directly. Orchestration is done by
   `services/orchestrator.py`.
3. Every factual field must be accompanied by a `sources[]` reference.
   Validation rejects outputs that violate this.
4. Confidence tiers propagate. If a downstream agent uses an `inferred`
   field, its own output cannot be `verified`.
