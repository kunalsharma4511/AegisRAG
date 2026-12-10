export type User = { id: string; email: string; full_name: string; roles: string[] };

export type Citation = {
  n: number;
  filename: string;
  page_number: number;
  department: string | null;
  location: string | null;
  heading_path: string[];
  chunk_id: string;
  doc_id: string;
  snippet: string;
};

export type StepState = { step: string; label: string; status: "running" | "done"; ms?: number };

export type ChatMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations: Citation[];
  steps?: StepState[];
  outcome?: string | null;
  redacted?: boolean;
  streaming?: boolean;
};

export type SessionSummary = { id: string; title: string; created_at: string; updated_at: string };

export type DocStatus = "pending" | "processing" | "ready" | "failed";

export type DocumentRow = {
  id: string;
  filename: string;
  department: string;
  allowed_roles: string[];
  status: DocStatus;
  error: string | null;
  page_count: number | null;
  chunk_count: number | null;
  pii_entity_types: string[];
  sha256: string;
  uploaded_by: string | null;
  created_at: string;
  updated_at: string;
};

export type DemoAccount = { email: string; full_name: string; roles: string[] };
