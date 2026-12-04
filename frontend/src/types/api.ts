export type BlockType = "heading" | "paragraph" | "list_item" | "quote" | "code" | "table";

export interface Block {
  id: string;
  type: BlockType;
  level?: number;
  ordered?: boolean;
  text?: string;
  rows?: string[][];
  meta?: Record<string, number | string>;
}

export type Family = "corrections" | "clarity" | "coherence" | "missing" | "structure";
export type Severity = "info" | "warning" | "critical";
export type Kind = "replace" | "delete" | "resolve_choice" | "question" | "comment" | "insert";

export interface Anchor {
  block_id: string;
  start: number;
  end: number;
  quote: string;
  scope?: "span" | "block";
  role?: string;
}

export interface Suggestion {
  id: string;
  analysis_run_id: string;
  agent: string;
  family: Family;
  category: string;
  severity: Severity;
  kind: Kind;
  title: string | null;
  anchors: Anchor[];
  original: string | null;
  replacement: string | null;
  alternatives: string[];
  options: { option_id: string; label: string }[];
  allow_custom: boolean;
  question: {
    text: string;
    answer_type: string;
    checklist_item_id?: string;
    insert: { position: "after" | "replace"; block_id: string; template: string };
  } | null;
  explanation: string;
  epistemic: string;
  confidence: "high" | "medium" | "low";
  verification: { status: "passed" | "warning"; checks: { name: string; passed: boolean }[] };
  status: "pending" | "accepted" | "rejected" | "stale" | "superseded";
  group_key: string | null;
}

export interface HealthSummary {
  global: number | null;
  band: string | null;
}

export interface Health extends HealthSummary {
  label: string;
  analyzed: boolean;
  dimensions: {
    key: string;
    label: string;
    score: number | null;
    applicable: boolean;
    factors: { label: string; impact: number; suggestion_ids: string[] }[];
    tips: string[];
  }[];
  checklist: { id: string; label: string; status: "present" | "partial" | "missing" }[] | null;
  disclaimer: string;
  computed_at: string;
  basis: { analysis_revision: number | null; current_revision: number; analysis_outdated: boolean };
}

export interface DocumentMeta {
  id: string;
  project_id: string;
  title: string;
  language: string | null;
  template_id: string | null;
  revision: number;
  stats: { words: number; characters: number; blocks: number; reading_time_min: number };
  health: HealthSummary | null;
  flags?: { injection_suspected?: boolean };
  last_analysis_run_id: string | null;
  updated_at: string;
}

export interface DocumentFull extends DocumentMeta {
  blocks: Block[];
}

export interface Page<T> {
  items: T[];
  page: number;
  page_size: number;
  total: number;
}

export interface WorkflowCitation {
  block_id: string;
  quote: string;
  document_id?: string;
  document_title?: string;
  document_revision?: number;
}

export interface WorkflowReport {
  title: string;
  message?: string;
  items: { text: string; before?: string; after?: string; sources: WorkflowCitation[] }[];
  fields?: Extraction["fields"];
}

export interface Run {
  id: string;
  document_id: string;
  kind: string;
  status: "queued" | "running" | "awaiting_input" | "completed" | "partial" | "failed" | "cancelled";
  steps: { key: string; label: string; status: string; error_code: string | null }[];
  result: {
    proposal_version_id?: string;
    document_profile?: { type: string; confidence: string; language: string; purpose: string } | null;
    suggestion_counts?: { total: number; dropped_by_verification: number };
    suggestion_ids?: string[];
    summaries?: Summary[];
    reports?: WorkflowReport[];
    answers?: { content: string; citations: WorkflowCitation[] }[];
  } | null;
  workflow?: {
    plan?: { operation: string; label: string; scope: string; block_ids: string[] }[];
    detail_level?: "brief" | "standard" | "detailed";
    interrupt?: { type: "clarification"; question: string } | null;
    policy_adjustments?: { code: string; operation: string }[];
    cancel_requested?: boolean;
  };
  warnings: { code: string; message?: string; block_id?: string }[];
  error: { code: string; message: string } | null;
  feedback?: RunFeedback | null;
}

export interface RunFeedback {
  rating: "up" | "down";
  comment: string | null;
  updated_at: string;
}

export interface Version {
  id: string;
  number: number;
  kind: "snapshot" | "proposal";
  reason: string;
  label: string | null;
  created_at: string;
  revision_at_snapshot: number;
  proposal_status?: "pending" | "applied" | "discarded";
}

export interface VersionFull extends Version {
  blocks: Block[];
  proposal?: {
    status: "pending" | "applied" | "discarded";
    template_id: string;
    source_map: Record<string, string[]>;
    placeholders: { block_id: string; text: string }[];
    coverage: { covered: number; total: number; unplaced_block_ids: string[] };
    unsourced_items: { block_id: string; entities: string[] }[];
    notes: string[];
  };
}

export interface Template {
  id: string;
  name: string;
  sections: string[];
  checklist: { id: string; label: string }[];
}

export interface Sourced {
  text: string;
  source_block_ids: string[];
  owner?: string | null;
  due?: string | null;
}

export interface Summary {
  executive_summary: Sourced[];
  key_points: Sourced[];
  decisions: Sourced[];
  actions: Sourced[];
  open_questions?: Sourced[];
  caveats: Sourced[];
}

export interface Extraction {
  data: Record<string, unknown>;
  fields: {
    path: string;
    value: string | number | boolean | null;
    status: "found" | "missing" | "ambiguous";
    source: { block_id: string; quote: string } | null;
  }[];
}

export interface Message {
  id: string;
  role: "user" | "assistant" | "notice";
  content: string;
  response_type?: string;
  analysis_run_id?: string;
  selection?: { block_id: string; quote: string } | null;
  citations?: { block_id: string; quote: string }[];
  action?: "run_analysis" | "summarize" | "restructure" | null;
  suggestion_ids?: string[];
}

export interface Mutation {
  suggestion?: { id: string; status: string };
  document: {
    revision: number;
    changed_blocks: Block[];
    inserted_blocks: { after_block_id: string; block: Block }[];
    deleted_block_ids: string[];
  };
  health_score: { global: number | null; delta: number | null };
  backup_version_id?: string | null;
  results?: { id: string; outcome: "applied" | "stale" | "skipped" | "rejected" }[];
}

export interface PublishCheck {
  ready: boolean;
  blockers: { code: string; count: number; suggestion_ids?: string[]; block_ids?: string[] }[];
  warnings: { code: string; value?: number; threshold?: number }[];
}
