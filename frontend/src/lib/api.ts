export type Verdict = "supported" | "disputed" | "unverified";
export type RunStatus =
  | "pending"
  | "running"
  | "completed"
  | "failed"
  | "budget_stopped";

export interface ResearchLimits {
  max_iterations: number;
  max_queries_per_side: number;
  max_sources: number;
  max_passages_per_source: number;
  max_claims: number;
  max_total_tokens: number;
  max_requests: number;
  max_cost_usd: number;
  max_wall_seconds: number;
}

export interface RunSummary {
  run_id: string;
  session_id: string;
  question: string;
  status: RunStatus;
  use_web: boolean;
  use_documents: boolean;
  limits: ResearchLimits;
  mode: string;
  verdict_counts: Record<string, number>;
  total_tokens: number;
  total_cost_usd: number | null;
  total_latency_seconds: number | null;
  trace_id: string | null;
  trace_url: string | null;
  error_message: string | null;
  created_at: string;
  updated_at: string;
}

export interface EvidenceReference {
  passage_id: string;
  source_id: string;
  canonical_url: string;
  publisher: string;
  origin_type: "web" | "document";
  stance: "supports" | "contradicts" | "neutral";
  excerpt: string;
  relevance: number;
  reason: string;
  snapshot_path: string | null;
}

export interface ConfidenceBreakdown {
  relevance: number;
  credibility: number;
  independence: number;
  agreement: number;
  contradiction_penalty: number;
  qualifier_coverage: number;
  score: number;
  explanation: string;
  is_calibrated_probability: boolean;
}

export interface ClaimVerdict {
  claim_id: string;
  claim_text: string;
  qualifiers: string;
  verdict: Verdict;
  confidence: ConfidenceBreakdown;
  supporting_evidence: EvidenceReference[];
  contradicting_evidence: EvidenceReference[];
  neutral_evidence: EvidenceReference[];
  independent_origin_count: number;
  independence_notes: string;
  verdict_reason: string;
  verification_round: number;
  follow_up_query: string | null;
}

export interface SourceSnapshot {
  source_id: string;
  origin_type: "web" | "document";
  title: string;
  url: string;
  canonical_url: string;
  publisher: string;
  author: string | null;
  doi: string | null;
  retrieved_at: string;
  content_hash: string;
  snapshot_path: string | null;
  injection_flagged: boolean;
}

export interface Citation {
  citation_id: string;
  source_id: string;
  title: string;
  url: string;
  publisher: string;
  origin_type: "web" | "document";
  retrieved_at: string;
  snapshot_path: string | null;
}

export interface VerifiedFinding {
  claim_id: string;
  text: string;
  citation_ids: string[];
  confidence_score: number;
  independent_origin_count: number;
}

export interface AgentMetric {
  agent: string;
  status: "completed" | "failed" | "skipped";
  round_number: number;
  latency_seconds: number;
  requests: number;
  tokens: number;
  cost_usd: number | null;
  fallback_used: boolean;
  note: string;
}

export interface ResearchReport {
  run_id: string;
  session_id: string;
  trace_id: string | null;
  trace_url: string | null;
  status: RunStatus;
  question: string;
  summary: string;
  verified_findings: VerifiedFinding[];
  claim_ledger: ClaimVerdict[];
  citations: Citation[];
  sources: SourceSnapshot[];
  verdict_counts: Record<string, number>;
  independent_origins_total: number;
  limitations: string[];
  agent_metrics: AgentMetric[];
  total_tokens: number;
  total_cost_usd: number | null;
  cost_unavailable_count: number;
  total_latency_seconds: number;
  iterations_used: number;
  stop_reason: string;
  prompt_versions: Record<string, string>;
  models_used: string[];
  citation_validation_passed: boolean;
  citation_validation_issues: string[];
  created_at: string;
}

export interface HealthResponse {
  status: string;
  services: Record<string, string>;
  default_model: string;
  fast_model: string;
  embed_model: string;
}

export interface RunEventItem {
  event_id: number;
  event_type: string;
  payload: Record<string, unknown>;
  created_at?: string;
}

export interface DocumentItem {
  document_id: string;
  title: string;
  publisher: string;
  source_uri: string;
  content_hash: string;
  created_at: string | null;
  passage_count: number;
}

export const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000";

export function formatCost(cost: number | null | undefined): string {
  if (cost === null || cost === undefined) return "Unavailable";
  return `$${cost.toFixed(4)}`;
}

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "—";
  if (seconds < 60) return `${seconds.toFixed(1)}s`;
  const m = Math.floor(seconds / 60);
  const s = Math.round(seconds % 60);
  return `${m}m ${s}s`;
}

export async function apiFetch<T>(
  path: string,
  init?: RequestInit,
): Promise<T> {
  const resp = await fetch(`${API_BASE}${path}`, {
    ...init,
    cache: "no-store",
  });
  if (!resp.ok) {
    let detail = `Request failed (${resp.status})`;
    try {
      const body = (await resp.json()) as { detail?: string };
      if (body.detail) detail = body.detail;
    } catch {
      // Keep generic message
    }
    throw new Error(detail);
  }
  return (await resp.json()) as T;
}
