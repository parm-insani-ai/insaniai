export type Page<T> = { items: T[]; total: number };

export type User = { id: string; email: string; name: string; role: string; is_active: boolean };
export type Tokens = { access_token: string; refresh_token: string; user: User };

export type Overview = {
  developments: number;
  companies: number;
  active_participants: number;
  opportunities: number;
  pending_approvals: number;
  agent_runs_queued: number;
  agent_runs_failed: number;
  agents_paused: boolean;
  pending_duplicates: number;
  companies_researched: number;
  research_configured: boolean;
  research_model: string;
  has_mock_data: boolean;
  development_source: string;
  business_source: string;
  attributions: { text: string; url: string }[];
};

export type Category = { id: string; category_type: string; slug: string; name: string };

export type Development = {
  id: string;
  name: string;
  address: string;
  municipality: string;
  latitude: string | null;
  longitude: string | null;
  development_type: string;
  residential_units: number | null;
  floors: number | null;
  estimated_project_value_low: string | null;
  estimated_project_value_high: string | null;
  status: string;
  planning_application_status: string;
  building_permit_status: string;
  confidence: string;
  last_verified_at: string | null;
};

export type Company = {
  id: string;
  legal_name: string;
  operating_name: string;
  website: string;
  public_email: string;
  public_phone: string;
  city: string;
  province: string;
  participation_status: string;
  verification_status: string;
  address_line1: string;
  postal_code: string;
  description_summary: string;
  employee_count_estimate: number | null;
  research_status: string;
  research_note: string;
  researched_at: string | null;
  capabilities?: Category[];
};

export type Evidence = {
  field_name: string;
  extracted_value: string;
  confidence: string;
  source_url: string;
  publisher: string;
  extracted_at: string;
};

export type Opportunity = {
  id: string;
  title: string;
  stage: string;
  confidence: string;
  recommended_next_action: string;
  created_at: string;
  development_id: string;
  development_name: string;
  trade_slug: string;
  trade_name: string;
  marketplace: string;
  requirement_tier: string;
  estimated_value_low: string | null;
  estimated_value_high: string | null;
  match_count: number;
  top_match_name: string | null;
  top_match_score: string | null;
};

export type Match = {
  company_id: string;
  company_name: string;
  city: string;
  research_status: string;
  score: string;
  evidence_completeness: string;
  explanation: string;
  features: Record<string, number | null>;
  missing: string[];
  risk_flags: string[];
  recommended_next_action: string;
};

export type OpportunityDetail = Opportunity & {
  requirement_description: string;
  development_address: string;
  development_status: string;
  matches: Match[];
  weights: Record<string, number>;
  factor_labels: Record<string, string>;
  allowed_next_stages: string[];
};

export type StageCount = { stage: string; count: number };
export type Weights = { weights: Record<string, number>; defaults: Record<string, number>; labels: Record<string, string> };

export type AgentInfo = {
  name: string;
  description: string;
  tools: string[];
  queued: number;
  running: number;
  last_status: string | null;
  last_run_at: string | null;
};

export type AgentRun = {
  id: string;
  agent: string;
  status: string;
  attempts: number;
  outputs_json: Record<string, unknown>;
  error_message: string;
  wall_seconds: string;
  created_at: string;
};

export type Approval = {
  id: string;
  category: string;
  proposed_action_json: Record<string, unknown>;
  supporting_evidence_json: Record<string, unknown>;
  affected_parties_json: unknown[];
  risk_flags_json: unknown[];
  status: string;
  expires_at: string;
  operator_note: string;
  target_type: string;
  target_id: string | null;
  created_at: string;
};

export type DuplicateSide = {
  id: string;
  name: string;
  detail: string;
  confidence: string;
  evidence_count: number;
  created_at: string;
};

export type Duplicate = {
  id: string;
  entity_type: "development" | "company";
  score: string;
  reason: string;
  status: string;
  a: DuplicateSide;
  b: DuplicateSide;
};

export type ImportResult = {
  created: number;
  updated: number;
  confidence: string;
  unknown_trades: string[];
  duplicates_flagged: number;
};

export type Contact = {
  id: string;
  company_id: string;
  full_name: string;
  role_title: string;
  email: string;
  phone: string;
  source_url: string;
  consent_status: string;
  consent_basis: string;
  consent_note: string;
  consent_source_url: string;
  consent_expires_at: string | null;
  blocked_reason: string;
};

export type Communication = {
  id: string;
  opportunity_id: string;
  opportunity_title: string;
  company_id: string | null;
  company_name: string;
  to_email: string;
  purpose: string;
  subject: string;
  body: string;
  full_text: string;
  status: string;
  drafted_by: string;
  sent_method: string;
  sent_at: string | null;
  risk_flags: string[];
  reply_outcome: string;
  reply_note: string;
  note: string;
  created_at: string;
};

export type SenderProfile = {
  legal_name: string;
  mailing_address: string;
  reply_email: string;
  phone: string;
  complete: boolean;
  email_provider: string;
  external_actions_enabled: boolean;
  unsubscribe_link_public: boolean;
  consent_bases: Record<string, string>;
};
