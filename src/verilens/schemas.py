"""Typed Pydantic contracts for the VeriLens research and fact-checking pipeline."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def stable_id(prefix: str, value: str, *, length: int = 12) -> str:
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:length]
    return f"{prefix}_{digest}"


class StrictContract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


Verdict = Literal["supported", "disputed", "unverified"]
OriginType = Literal["web", "document"]
Stance = Literal["supports", "contradicts", "neutral"]
RunStatus = Literal["pending", "running", "completed", "failed", "budget_stopped"]
QueryTarget = Literal["web", "documents"]


class ResearchLimits(StrictContract):
    """Deterministic ceilings that keep research loops bounded."""

    max_iterations: int = Field(default=2, ge=1, le=5, strict=True)
    max_queries_per_side: int = Field(default=3, ge=1, le=8, strict=True)
    max_sources: int = Field(default=8, ge=1, le=25, strict=True)
    max_passages_per_source: int = Field(default=4, ge=1, le=12, strict=True)
    max_claims: int = Field(default=4, ge=1, le=20, strict=True)
    max_total_tokens: int = Field(default=25_000, ge=500, le=200_000, strict=True)
    max_requests: int = Field(default=25, ge=1, le=100, strict=True)
    max_cost_usd: float = Field(default=1.0, gt=0.0, le=25.0)
    max_wall_seconds: float = Field(default=240.0, gt=1.0, le=900.0)


class ResearchRequest(StrictContract):
    question: str = Field(min_length=5, max_length=1_000)
    use_web: bool = True
    use_documents: bool = True
    limits: ResearchLimits = Field(default_factory=ResearchLimits)
    run_id: str = Field(default_factory=lambda: str(uuid4()))
    session_id: str = Field(default_factory=lambda: str(uuid4()))


class SubQuestion(StrictContract):
    id: str
    text: str = Field(min_length=3, max_length=400)
    needed_evidence: str = Field(default="", max_length=400)


class SearchQuery(StrictContract):
    target: QueryTarget
    text: str = Field(min_length=2, max_length=250)
    sub_question_id: str = "sq_1"
    round_number: int = Field(default=1, ge=1, strict=True)


class ResearchPlan(StrictContract):
    original_question: str
    sub_questions: tuple[SubQuestion, ...]
    web_queries: tuple[SearchQuery, ...]
    document_queries: tuple[SearchQuery, ...]
    prompt_version: str
    planner_mode: Literal["llm", "deterministic_fallback"] = "llm"


class SourceSnapshot(StrictContract):
    source_id: str
    origin_type: OriginType
    title: str
    url: str
    canonical_url: str
    publisher: str
    author: str | None = None
    doi: str | None = None
    retrieved_at: str = Field(default_factory=utc_now_iso)
    content_hash: str
    snapshot_path: str | None = None
    untrusted: bool = True
    injection_flagged: bool = False


class EvidencePassage(StrictContract):
    passage_id: str
    source_id: str
    origin_type: OriginType
    title: str
    url: str
    canonical_url: str
    publisher: str
    text: str
    location: str
    score: float = 0.0
    doi: str | None = None
    author: str | None = None
    content_hash: str
    retrieved_at: str
    snapshot_path: str | None = None
    injection_flagged: bool = False


class AtomicClaim(StrictContract):
    claim_id: str
    text: str = Field(min_length=5, max_length=500)
    sub_question_id: str = "sq_1"
    qualifiers: str = ""
    source_passage_ids: tuple[str, ...] = ()


class EvidenceReference(StrictContract):
    passage_id: str
    source_id: str
    canonical_url: str
    publisher: str
    origin_type: OriginType
    stance: Stance
    excerpt: str
    relevance: float = Field(ge=0.0, le=1.0)
    reason: str
    snapshot_path: str | None = None


class ConfidenceBreakdown(StrictContract):
    """Explainable heuristic evidence-quality score (NOT a calibrated probability)."""

    relevance: float = Field(ge=0.0, le=1.0)
    credibility: float = Field(ge=0.0, le=1.0)
    independence: float = Field(ge=0.0, le=1.0)
    agreement: float = Field(ge=0.0, le=1.0)
    contradiction_penalty: float = Field(ge=0.0, le=1.0)
    qualifier_coverage: float = Field(ge=0.0, le=1.0)
    score: float = Field(ge=0.0, le=1.0)
    explanation: str
    is_calibrated_probability: bool = False


class ClaimVerdict(StrictContract):
    claim_id: str
    claim_text: str
    qualifiers: str = ""
    verdict: Verdict
    confidence: ConfidenceBreakdown
    supporting_evidence: tuple[EvidenceReference, ...] = ()
    contradicting_evidence: tuple[EvidenceReference, ...] = ()
    neutral_evidence: tuple[EvidenceReference, ...] = ()
    independent_origin_count: int = Field(ge=0, strict=True)
    independence_notes: str
    verdict_reason: str
    verification_round: int = Field(default=1, ge=1, strict=True)
    missing_evidence: str = ""
    follow_up_query: str | None = None


class AgentMetric(StrictContract):
    agent: str
    status: Literal["completed", "failed", "skipped"]
    round_number: int = 1
    latency_seconds: float = Field(ge=0.0)
    requests: int = Field(default=0, ge=0, strict=True)
    tokens: int = Field(default=0, ge=0, strict=True)
    cost_usd: float | None = None
    fallback_used: bool = False
    note: str = ""


class Citation(StrictContract):
    citation_id: str
    source_id: str
    title: str
    url: str
    publisher: str
    origin_type: OriginType
    retrieved_at: str
    snapshot_path: str | None = None


class VerifiedFinding(StrictContract):
    claim_id: str
    text: str
    citation_ids: tuple[str, ...]
    confidence_score: float
    independent_origin_count: int


class ResearchReport(StrictContract):
    run_id: str
    session_id: str
    trace_id: str | None = None
    trace_url: str | None = None
    status: RunStatus
    question: str
    summary: str
    verified_findings: tuple[VerifiedFinding, ...]
    claim_ledger: tuple[ClaimVerdict, ...]
    citations: tuple[Citation, ...]
    sources: tuple[SourceSnapshot, ...]
    verdict_counts: dict[str, int]
    independent_origins_total: int
    limitations: tuple[str, ...]
    agent_metrics: tuple[AgentMetric, ...]
    total_tokens: int
    total_cost_usd: float | None
    cost_unavailable_count: int
    total_latency_seconds: float
    iterations_used: int
    stop_reason: str
    prompt_versions: dict[str, str]
    models_used: tuple[str, ...]
    citation_validation_passed: bool
    citation_validation_issues: tuple[str, ...] = ()
    created_at: str = Field(default_factory=utc_now_iso)
