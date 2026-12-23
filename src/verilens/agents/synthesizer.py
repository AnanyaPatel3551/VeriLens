"""Synthesizer Agent: deterministic citation registry, report assembly & validation."""

from __future__ import annotations

import re

from verilens.agents.fact_checker import (
    cluster_independent_origins,
    validate_excerpt_against_passage,
)
from verilens.schemas import (
    AgentMetric,
    Citation,
    ClaimVerdict,
    EvidencePassage,
    EvidenceReference,
    ResearchReport,
    RunStatus,
    SourceSnapshot,
    VerifiedFinding,
)

SYNTHESIZER_PROMPT_VERSION = "synthesizer_deterministic_v2"

_ANSWER_STOPWORDS = frozenset(
    {
        "are",
        "the",
        "and",
        "for",
        "with",
        "like",
        "what",
        "how",
        "many",
        "much",
        "does",
        "did",
        "can",
        "will",
        "that",
        "this",
        "from",
        "into",
        "about",
        "one",
        "two",
        "in",
        "of",
        "to",
        "is",
        "on",
        "or",
        "by",
        "an",
        "be",
        "use",
        "using",
    }
)


def _content_tokens(text: str) -> set[str]:
    return {
        tok
        for tok in re.findall(r"[a-z0-9][a-z0-9-]*", text.lower())
        if len(tok) >= 3 and tok not in _ANSWER_STOPWORDS
    }


def _question_relevance_score(question: str, claim_text: str) -> tuple[int, float]:
    """Return (overlapping_content_tokens, overlap_ratio) against the user question."""
    q_toks = _content_tokens(question)
    if not q_toks:
        return 0, 1.0
    c_toks = _content_tokens(claim_text)
    hits = len(q_toks & c_toks)
    return hits, hits / len(q_toks)


def _is_directly_relevant(question: str, claim_text: str) -> bool:
    q_toks = _content_tokens(question)
    if not q_toks:
        return True
    hits, ratio = _question_relevance_score(question, claim_text)
    min_hits = 2 if len(q_toks) >= 2 else 1
    # Require > 50% coverage so echoing only a multi-word subject (e.g. "Server-Sent Events")
    # without addressing the predicate/comparison is classified as context, not a direct answer.
    return hits >= min_hits and ratio >= 0.65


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
    sources = {s.source_id: s for s in report.sources}
    citations = {c.citation_id: c for c in report.citations}
    ledger = {v.claim_id: v for v in report.claim_ledger}
    if len(sources) != len(report.sources) or len(citations) != len(report.citations):
        issues.append("Duplicate source or citation IDs.")
    if len(ledger) != len(report.claim_ledger):
        issues.append("Duplicate claim IDs.")
    for citation in report.citations:
        source = sources.get(citation.source_id)
        if source is None or citation.url != source.canonical_url:
            issues.append(f"Invalid source mapping for {citation.citation_id}.")

    seen: set[str] = set()
    for finding in report.verified_findings:
        cid = finding.claim_id
        if cid in seen:
            issues.append(f"Duplicate finding {cid}.")
        seen.add(cid)
        entry = ledger.get(cid)
        if entry is None or entry.verdict != "supported":
            issues.append(f"Finding {cid} has no supported ledger entry.")
            continue
        if finding.text != entry.claim_text:
            issues.append(f"Text mismatch for finding {cid}.")
        if finding.independent_origin_count != entry.independent_origin_count:
            issues.append(f"Origin count mismatch for finding {cid}.")
        cited: set[str] = set()
        for tag in finding.citation_ids:
            if tag not in citations:
                issues.append(f"Unknown citation ID {tag} on finding {cid}.")
            else:
                cited.add(citations[tag].source_id)
        expected = {r.source_id for r in entry.supporting_evidence}
        if not cited or cited != expected:
            issues.append(f"Citations do not match supporting sources for {cid}.")

    for verdict in report.claim_ledger:
        cid = verdict.claim_id
        if verdict.verdict == "supported":
            count, _ = cluster_independent_origins(
                verdict.supporting_evidence, passages_by_id
            )
            if count < 2 or count != verdict.independent_origin_count:
                issues.append(
                    f"Insufficient or inconsistent independent origins for {cid}."
                )
            if verdict.contradicting_evidence or cid not in seen:
                issues.append(f"Conflicting or missing verified finding for {cid}.")
        for stance, refs in (
            ("supports", verdict.supporting_evidence),
            ("contradicts", verdict.contradicting_evidence),
            ("neutral", verdict.neutral_evidence),
        ):
            for ref in refs:
                passage = passages_by_id.get(ref.passage_id)
                src = sources.get(ref.source_id)
                if passage is None:
                    issues.append(
                        f"Missing stored passage {ref.passage_id} for claim {cid}."
                    )
                    continue
                if (
                    src is None
                    or ref.source_id != passage.source_id
                    or ref.canonical_url != passage.canonical_url
                    or src.canonical_url != passage.canonical_url
                    or ref.origin_type != passage.origin_type
                    or src.origin_type != passage.origin_type
                    or ref.stance != stance
                ):
                    issues.append(
                        f"Evidence mapping mismatch on {ref.passage_id} for {cid}."
                    )
                if not validate_excerpt_against_passage(ref.excerpt, passage):
                    issues.append(
                        f"Excerpt mismatch on {ref.passage_id} for claim {cid}."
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
    all_supporting_refs: list[EvidenceReference] = []

    for cv in claim_verdicts:
        counts[cv.verdict] = counts.get(cv.verdict, 0) + 1
        all_supporting_refs.extend(cv.supporting_evidence)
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

    verified_findings.sort(
        key=lambda vf: (
            _question_relevance_score(question, vf.text),
            vf.confidence_score,
        ),
        reverse=True,
    )
    has_direct_verified = any(
        _is_directly_relevant(question, vf.text) for vf in verified_findings
    )

    limitations = list(extra_limitations or [])
    if verified_findings and not has_direct_verified:
        limitations.append(
            "None of the verified findings directly answer the primary question; "
            "they provide related context only. Review the claim ledger below for "
            "the closest unverified or disputed proposition addressing your question."
        )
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
        if not has_direct_verified:
            summary_lines.append(
                "Primary question status: unverified — the supported finding(s) below "
                "provide related context only, not a direct answer."
            )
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

    report_origins_count, _ = cluster_independent_origins(
        all_supporting_refs, passages_by_id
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
        independent_origins_total=report_origins_count,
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
    if not passed:
        # Keep the evidence ledger for diagnostics without publishing a finding.
        return draft.model_copy(
            update={
                "status": "failed",
                "verified_findings": (),
                "summary": "Citation validation failed. Verified findings withheld.",
                "citation_validation_passed": False,
                "citation_validation_issues": issues,
            }
        )
    return draft.model_copy(
        update={
            "citation_validation_passed": passed,
            "citation_validation_issues": issues,
        }
    )
