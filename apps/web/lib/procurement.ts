export type FileInfo = { id: string; filename: string; size_bytes: number; media_type: string };

export type Invitation = {
  id: string;
  company_id: string;
  company: string;
  status: string;
  has_bid: boolean;
  bid_attachments: FileInfo[];
  bid_id: string | null;
  total_price: string | null;
};

export type ComparedBid = {
  bid_id: string;
  company: string;
  total_price: number | null;
  vs_median_pct: number | null;
  validity_days: number | null;
  exclusions: string;
  inclusions: string;
  complete: boolean;
  flags: string[];
};

export type ProcurementEvent = {
  id: string;
  opportunity_id: string;
  opportunity_stage: string;
  title: string;
  scope_summary: string;
  requirements_text: string;
  submission_deadline: string | null;
  status: string;
  buyer: string;
  buyer_approved_at: string | null;
  buyer_approver_name: string;
  buyer_change_request: string;
  bids_sealed: boolean;
  project_name: string;
  project_address: string;
  trade: string;
  attachments: FileInfo[];
  invitations: Invitation[];
  questions: { id: string; question: string; answer: string; published: boolean }[];
  evaluation: { comparison: { median_price: number | null; bids: ComparedBid[] }; summary: string } | null;
  award: { awarded_at: string; awarded_value: string; decided_by: string; winning_bid_id: string } | null;
  fee: {
    state: string; fee_model: string; agreed_pct: string | null; agreed_fee: string | null;
    earned_amount: string | null; agreement_note: string; collection_reference: string;
  } | null;
  buyer_token?: string;
  supplier_token?: string;
};

export type PublicRfq = {
  title: string;
  scope_summary: string;
  requirements_text: string;
  submission_deadline: string | null;
  project_name: string;
  project_address: string;
  trade: string;
  attachments: FileInfo[];
};
