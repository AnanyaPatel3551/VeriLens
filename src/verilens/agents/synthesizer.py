"""Synthesizer Agent: deterministic citation registry, report assembly & validation."""

from __future__ import annotations

from verilens.agents.fact_checker import validate_excerpt_against_passage
from verilens.schemas import (
    AgentMetric,
    Citation,
    ClaimVerdict,
    EvidencePassage,
    ResearchReport,
    RunStatus,
    SourceSnapshot,
    VerifiedFinding,
)

SYNTHESIZER_PROMPT_VERSION = "synthesizer_deterministic_v1"


def build_citations(
    sources: list[SourceSnapshot],
) -> tuple[list[Citation], dict[str, str]]:
    """Build deterministic S1, S2, ... citations strictly from stored metadata."""
    citations: list[Citation] = []
    source_to_cid: dict[str, str] = {}
    for idx, src in enumerate(sources, start=1):
        cid = f"S{idx}"
        source_to_cid[src.source_id] = cid
        citations.append(
            Citation(
                citation_id=cid,
                source_id=src.source_id,
                title=src.title,
                url=src.canonical_url,
                publisher=src.publisher,
                origin_type=src.origin_type,
                retrieved_at=src.retrieved_at,
                snapshot_path=src.snapshot_path,
            )
        )
    return citations, source_to_cid


def validate_report_citations(
    report: ResearchReport,
    passages_by_id: dict[str, EvidencePassage],
) -> tuple[bool, tuple[str, ...]]:
    """Programmatically verify citation integrity and supported-claim policy."""
    issues: list[str] = []
    valid_cids = {c.citation_id for c in report.citations}
    ledger_by_id = {v.claim_id: v for v in report.claim_ledger}

    for finding in report.verified_findings:
        ledger_entry = ledger_by_id.get(finding.claim_id)
        if ledger_entry is None:
            issues.append(f"Finding {finding.claim_id} missing from claim ledger.")
            continue
        if ledger_entry.verdict != "supported":
            issues.append(
                f"Non-supported claim {finding.claim_id} ({ledger_entry.verdict}) leaked into verified findings."
            )
        if ledger_entry.independent_origin_count < 2:
            issues.append(
                f"Supported claim {finding.claim_id} has fewer than 2 independent origins."
            )
        for cid in finding.citation_ids:
            if cid not in valid_cids:
                issues.append(
                    f"Unknown citation ID {cid} on finding {finding.claim_id}."
                )

    for verdict in report.claim_ledger:
        for ref in (*verdict.supporting_evidence, *verdict.contradicting_evidence):
            passage = passages_by_id.get(ref.passage_id)
            if passage is None:
                issues.append(
                    f"Missing stored passage {ref.passage_id} for claim {verdict.claim_id}."
                )
            elif not validate_excerpt_against_passage(ref.excerpt, passage):
                issues.append(
                    f"Excerpt mismatch on {ref.passage_id} for claim {verdict.claim_id}."
                )

    return len(issues) == 0, tuple(issues)


def assemble_report(
    *,
    run_id: str,
    session_id: str,
    trace_id: str | None,
    trace_url: str | None,
    status: RunStatus,
    question: str,
    sources: list[SourceSnapshot],
    passages: list[EvidencePassage],
    claim_verdicts: list[ClaimVerdict],
    agent_metrics: list[AgentMetric],
    total_tokens: int,
    total_cost_usd: float | None,
    cost_unavailable_count: int,
    total_latency_seconds: float,
    iterations_used: int,
    stop_reason: str,
    prompt_versions: dict[str, str],
    models_used: list[str],
    extra_limitations: list[str] | None = None,
) -> ResearchReport:
    """Deterministically synthesize a grounded report retaining all uncertain claims."""
    citations, source_to_cid = build_citations(sources)
    passages_by_id = {p.passage_id: p for p in passages}

    verified_findings: list[VerifiedFinding] = []
    counts = {"supported": 0, "disputed": 0, "unverified": 0}
    unique_origins: set[str] = set()

    for cv in claim_verdicts:
        counts[cv.verdict] = counts.get(cv.verdict, 0) + 1
        for ref in cv.supporting_evidence:
            unique_origins.add(ref.publisher.lower())
        if cv.verdict == "supported":
            cids = tuple(
                dict.fromkeys(
                    source_to_cid[ref.source_id]
                    for ref in cv.supporting_evidence
                    if ref.source_id in source_to_cid
                )
            )
            verified_findings.append(
                VerifiedFinding(
                    claim_id=cv.claim_id,
                    text=cv.claim_text,
                    citation_ids=cids,
                    confidence_score=cv.confidence.score,
                    independent_origin_count=cv.independent_origin_count,
                )
            )

    limitations = list(extra_limitations or [])
    if counts["supported"] == 0:
        limitations.append(
            "No claim reached the 2-independent-origin threshold required for 'supported'. "
            "All extracted claims remain visible in the claim ledger."
        )
    if counts["disputed"] > 0:
        limitations.append(
            f"{counts['disputed']} claim(s) had conflicting or contradicting evidence and are marked 'disputed'."
        )
    if counts["unverified"] > 0:
        limitations.append(
            f"{counts['unverified']} claim(s) lacked sufficient independent corroboration and remain 'unverified'."
        )
    if cost_unavailable_count > 0:
        limitations.append(
            f"Cost metadata was unavailable from the gateway for {cost_unavailable_count} call(s); "
            "unavailable cost is never reported as $0.00."
        )
    if any(src.injection_flagged for src in sources):
        limitations.append(
            "One or more retrieved sources triggered prompt-injection heuristics and were treated strictly as untrusted data."
        )

    if verified_findings:
        summary_lines = [
            f"Evaluated {len(claim_verdicts)} claim(s) across {len(sources)} source(s) "
            f"({counts['supported']} supported, {counts['disputed']} disputed, "
            f"{counts['unverified']} unverified):"
        ]
        for vf in verified_findings:
            cite_tag = " ".join(f"[{c}]" for c in vf.citation_ids)
            summary_lines.append(f"- {vf.text} {cite_tag}".strip())
        summary = "\n".join(summary_lines)
    else:
        summary = (
            f"Evaluated {len(claim_verdicts)} claim(s) across {len(sources)} source(s), "
            f"but no claim met the 2-independent-origin support standard "
            f"({counts['disputed']} disputed, {counts['unverified']} unverified). "
            "See the full claim ledger below for evidence and uncertainty reasons."
        )

    draft = ResearchReport(
        run_id=run_id,
        session_id=session_id,
        trace_id=trace_id,
        trace_url=trace_url,
        status=status,
        question=question,
        summary=summary,
        verified_findings=tuple(verified_findings),
        claim_ledger=tuple(claim_verdicts),
        citations=tuple(citations),
        sources=tuple(sources),
        verdict_counts=counts,
        independent_origins_total=len(unique_origins),
        limitations=tuple(dict.fromkeys(limitations)),
        agent_metrics=tuple(agent_metrics),
        total_tokens=total_tokens,
        total_cost_usd=total_cost_usd,
        cost_unavailable_count=cost_unavailable_count,
        total_latency_seconds=round(total_latency_seconds, 4),
        iterations_used=iterations_used,
        stop_reason=stop_reason,
        prompt_versions={
            **prompt_versions,
            "synthesizer": SYNTHESIZER_PROMPT_VERSION,
        },
        models_used=tuple(sorted(set(models_used))),
        citation_validation_passed=True,
    )
    passed, issues = validate_report_citations(draft, passages_by_id)
    return draft.model_copy(
        update={
            "citation_validation_passed": passed,
            "citation_validation_issues": issues,
        }
    )
