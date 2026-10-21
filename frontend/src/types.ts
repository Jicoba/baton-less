export type Role = "predecessor" | "successor";

export interface ProjectStats {
  documents: number;
  done: number;
  failed: number;
  skipped: number;
  pending: number;
  pii: number;
  handover_status: string | null;
  handover_version: number | null;
  published_version: number | null;
}

export interface Project {
  id: number;
  name: string;
  org: string;
  dept: string;
  task_name: string;
  predecessor: string;
  successor: string;
  handover_date: string | null;
  description: string;
  is_demo: boolean;
  created_at: string | null;
  stats?: ProjectStats;
  active_job?: Job | null;
}

export interface Job {
  id: number;
  project_id: number | null;
  type: string;
  status: "queued" | "running" | "done" | "failed";
  progress: number;
  message: string;
  result: Record<string, unknown>;
}

export interface DocumentInfo {
  id: number;
  rel_path: string;
  filename: string;
  ext: string;
  format_label: string;
  size: number;
  doc_kind: string;
  kind_label: string;
  kind_reason: string;
  kind_manual: boolean;
  title: string;
  doc_date: string | null;
  extract_status: "pending" | "done" | "failed" | "skipped";
  extract_error: string;
  warnings: string[];
  segment_count: number;
  char_count: number;
  pii_count: number;
  source: string;
}

export interface PiiMark {
  type: string;
  label: string;
  start: number;
  end: number;
  masked: string;
}

export interface SegmentView {
  id: number;
  ord: number;
  kind: string;
  text: string;
  text_masked: string;
  label: string;
  pii?: PiiMark[];
  in_chunk?: boolean;
}

export interface Citation {
  id?: number | null;
  chunk_id: number | null;
  document_id: number | null;
  label: string;
  quote: string;
  verified?: boolean;
  doc_kind?: string;
  eid?: string;
  kind?: string;
}

export interface HandoverItem {
  id: number | null;
  text: string;
  origin: "rule" | "llm" | "user";
  certainty: "high" | "medium" | "low";
  flags: string[];
  review_status: "draft" | "edited" | "confirmed";
  data: Record<string, any>;
  citations: Citation[];
}

export interface HandoverSection {
  id: number | null;
  key: string;
  title: string;
  review_status: "pending" | "reviewed";
  note: string;
  items: HandoverItem[];
  flag_counts?: Record<string, number>;
  item_count?: number;
}

export interface HandoverDoc {
  exists: boolean;
  id?: number;
  title: string;
  status: string;
  status_label: string;
  version_no: number;
  published_version?: number | null;
  generated_with: string;
  approved_by?: string;
  approved_at?: string | null;
  published_at?: string | null;
  sections: HandoverSection[];
  flag_totals: Record<string, number>;
  flag_labels: Record<string, string>;
}

export interface Revision {
  version_no: number;
  action: string;
  author: string;
  comment: string;
  created_at: string;
  items: number;
  published: boolean;
}

export interface DiffRow {
  type: "added" | "removed" | "changed" | "unchanged";
  old?: string;
  new?: string;
  ops?: [string, string][];
  flags_old?: string[];
  flags_new?: string[];
}

export interface DiffResult {
  a: number;
  b: number;
  summary: Record<string, number>;
  sections: { key: string; title: string; rows: DiffRow[]; review_old?: string; review_new?: string }[];
}

export interface CalendarEntry {
  id: number;
  text: string;
  day: number | null;
  part: string;
  recurrence: string;
  deadline: boolean;
  display: string;
  year: number | null;
  flags: string[];
  citations: Citation[];
  conflicts: string[];
}

export interface QAResult {
  answer: string;
  citations: Citation[];
  mode: "llm" | "rules";
  model: string;
  found: boolean;
  basis?: string;
  notice?: string;
  question?: string;
  created_at?: string;
}

export interface LLMProfileInfo {
  key: string;
  label: string;
  provider: string;
  model: string;
  base_url: string;
  external: boolean;
  configured: boolean;
  api_key_env: string;
}

export interface AppSettings {
  llm: { active: string; fallback: string[]; profiles: LLMProfileInfo[] };
  embedding: { active: string; profiles: { key: string; label: string; provider: string; model: string; dim: number; configured: boolean }[] };
  pii: { external_llm: string; local_llm: string; restorable_types: string[]; enabled_types: string[] };
  app: { name: string; access_code: boolean; ai_calls_per_hour: number };
  handover_sections: { key: string; title: string; guide: string; queries: string[] }[];
}
