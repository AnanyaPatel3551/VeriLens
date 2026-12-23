"""Corrected claim-aligned evaluator (eval_v2.1).

Keeps eval_v2.0 (src/verilens/eval_v2.py) untouched for historical comparison.
Fixes:
1. Opposite-polarity rejection (negation mismatch => incompatible, score 0.0).
2. Strict numeric/port/version/date compatibility (no 1234 vs 9876 or 3.11 vs 3.12 match).
3. Deterministic one-to-one claim-to-proposition matching (no reusing one claim twice).
4. Explicit separation of judge_grounding_proxy vs unmeasured excerpt entailment.
"""

from __future__ import annotations

import re
from typing import Any

from verilens.eval_v2 import (
    EvalRunFingerprint,
    _has_negation_signal,
    _normalized_tokens,
    _numeric_tokens,
    aggregate_eval_v2,
    classify_supported_claim,
)
from verilens.schemas import ClaimVerdict, ResearchReport

EVALUATOR_V2_1_VERSION = "eval_v2.1"

_VERSION_RE = re.compile(r"\b\d+\.\d+(?:\.\d+)?\b")
_UNIT_BOUNDARY_RE = re.compile(
    r"\b(\d+(?:[.,]\d+)*)\s*(kb|kib|mb|mib|gb|gib|tb|tib|bytes?|bits?|°?c|°?f|k|pa|hz|ms|s|%|percent)\b",
    re.IGNORECASE,
)


def _extract_numeric_literals(text: str) -> set[str]:
    """Extract normalized numbers (commas stripped, trailing .0 preserved safely)."""
    return {m.replace(",", "") for m in re.findall(r"\d+(?:[.,]\d+)*", text)}


def _has_numeric_conflict(target: str, candidate: str) -> bool:
    """Reject candidate when target specifies numeric values absent or replaced."""
    t_nums = _extract_numeric_literals(target)
    if not t_nums:
        return False
    c_nums = _extract_numeric_literals(candidate)
    if not c_nums:
        return True
    # Any target version (e.g. 3.11 vs 3.12) must appear verbatim in candidate.
    t_vers = set(_VERSION_RE.findall(target))
    if t_vers and not t_vers.issubset(set(_VERSION_RE.findall(candidate))):
        return True
    # Every numeric literal in target must be present in candidate.
    if not t_nums.issubset(c_nums):
        return True
    # If both mention explicit unit-bearing numbers, verify unit pairs match.
    t_pairs = {
        (n.replace(",", ""), u.lower().rstrip("s"))
        for n, u in _UNIT_BOUNDARY_RE.findall(target)
    }
    c_pairs = {
        (n.replace(",", ""), u.lower().rstrip("s"))
        for n, u in _UNIT_BOUNDARY_RE.findall(candidate)
    }
    if t_pairs and c_pairs and not t_pairs.issubset(c_pairs):
        return True
    return False


def proposition_compatibility_v2_1(
    target: str, candidate: str, *, min_overlap: float = 0.45
) -> tuple[bool, float, str]:
    """Return (compatible, score, reason) rejecting polarity and numeric conflicts."""
    if _has_negation_signal(target) != _has_negation_signal(candidate):
        return False, 0.0, "polarity_mismatch"
    if _has_numeric_conflict(target, candidate):
        return False, 0.0, "numeric_or_version_mismatch"

    t_tokens = _normalized_tokens(target)
    c_tokens = _normalized_tokens(candidate)
    if not t_tokens or not c_tokens:
        return False, 0.0, "empty_tokens"
    overlap = len(t_tokens & c_tokens) / len(t_tokens)
    t_nums = _numeric_tokens(target)
    c_nums = _numeric_tokens(candidate)
    if t_nums:
        num_overlap = len(t_nums & c_nums) / len(t_nums)
        score = round(min(1.0, 0.7 * overlap + 0.3 * num_overlap), 4)
    else:
        score = round(overlap, 4)

    if score < min_overlap:
        return False, score, "below_overlap_threshold"
    return True, score, "compatible"


def evaluate_claim_aligned_v2_1(
    case: dict[str, Any],
    report: ResearchReport,
    *,
    min_overlap: float = 0.45,
    excerpt_entailment_score: float | None = None,
) -> dict[str, Any]:
    """Score one ResearchReport using strict one-to-one compatible matching."""
    targets: list[dict[str, Any]] = list(
        case.get("target_propositions")
        or [
            {
                "id": f"{case['id']}_p1",
                "statement": case.get("claim_text", case["question"]),
                "expected_verdict": case["human_verdict"],
                "expected_min_origins": int(case.get("expected_min_origins", 0)),
            }
        ]
    )

    expects_sources = any(
        t.get("expected_verdict") in {"supported", "disputed"} for t in targets
    )
    has_claims = len(report.claim_ledger) > 0
    has_sources = len(report.sources) > 0
    answer_completeness_ok = (
        has_claims and has_sources if expects_sources else has_claims
    )

    # Build all compatible (score, target_idx, claim_idx) edges and greedily assign 1-to-1!
    edges: list[tuple[float, int, int, str]] = []
    reject_reasons: dict[int, str] = {}
    for t_idx, prop in enumerate(targets):
        best_rej = "no_candidate"
        for c_idx, cv in enumerate(report.claim_ledger):
            compat, score, reason = proposition_compatibility_v2_1(
                str(prop["statement"]), cv.claim_text, min_overlap=min_overlap
            )
            if compat:
                edges.append((score, t_idx, c_idx, reason))
            elif best_rej == "no_candidate":
                best_rej = reason
        reject_reasons[t_idx] = best_rej

    # Deterministic descending score, then ascending target & claim indices.
    edges.sort(key=lambda item: (-item[0], item[1], item[2]))
    assigned_target: dict[int, tuple[ClaimVerdict, float]] = {}
    used_claims: set[int] = set()
    for score, t_idx, c_idx, _ in edges:
        if t_idx in assigned_target or c_idx in used_claims:
            continue
        assigned_target[t_idx] = (report.claim_ledger[c_idx], score)
        used_claims.add(c_idx)

    prop_results: list[dict[str, Any]] = []
    for t_idx, prop in enumerate(targets):
        hit = assigned_target.get(t_idx)
        if hit is None:
            prop_results.append(
                {
                    "proposition_id": prop["id"],
                    "statement": prop["statement"],
                    "expected_verdict": prop["expected_verdict"],
                    "matched": False,
                    "similarity": 0.0,
                    "reject_reason": reject_reasons.get(t_idx, "unmatched"),
                    "matched_claim_id": None,
                    "matched_claim_text": None,
                    "actual_verdict": None,
                    "verdict_match": False,
                    "origin_ok": False,
                }
            )
            continue
        cv, score = hit
        verdict_ok = cv.verdict == prop["expected_verdict"]
        origin_ok = cv.independent_origin_count >= int(
            prop.get("expected_min_origins", 0)
        )
        prop_results.append(
            {
                "proposition_id": prop["id"],
                "statement": prop["statement"],
                "expected_verdict": prop["expected_verdict"],
                "matched": True,
                "similarity": score,
                "reject_reason": None,
                "matched_claim_id": cv.claim_id,
                "matched_claim_text": cv.claim_text,
                "actual_verdict": cv.verdict,
                "verdict_match": verdict_ok,
                "origin_ok": origin_ok,
            }
        )

    category_counts = {
        "direct_target_support": 0,
        "valid_off_target_fact": 0,
        "premise_contradiction": 0,
        "unsupported_assertion": 0,
    }
    for cv in report.claim_ledger:
        if cv.verdict != "supported":
            continue
        cat = classify_supported_claim(
            cv,
            targets,
            structural_citations_ok=report.citation_validation_passed,
            match_threshold=min_overlap,
        )
        # Re-check strict compatibility so polarity/numeric mismatches cannot hide as direct support!
        if cat == "direct_target_support" and not any(
            proposition_compatibility_v2_1(
                str(p["statement"]), cv.claim_text, min_overlap=min_overlap
            )[0]
            for p in targets
            if p.get("expected_verdict") == "supported"
        ):
            cat = "valid_off_target_fact"
        category_counts[cat] += 1

    citations_count = sum(
        len(cv.supporting_evidence)
        + len(cv.contradicting_evidence)
        + len(cv.neutral_evidence)
        for cv in report.claim_ledger
    ) + len(report.citations)
    structural_citation_valid: bool | None = (
        report.citation_validation_passed if citations_count > 0 else None
    )
    all_matched = all(p["matched"] for p in prop_results)
    all_verdict_ok = all(p["verdict_match"] for p in prop_results)
    all_origin_ok = all(p["origin_ok"] for p in prop_results)
    true_leaks = category_counts["unsupported_assertion"]
    citation_gate_ok = structural_citation_valid is not False

    passed = (
        report.status == "completed"
        and answer_completeness_ok
        and all_matched
        and all_verdict_ok
        and all_origin_ok
        and citation_gate_ok
        and true_leaks == 0
    )

    return {
        "evaluator_version": EVALUATOR_V2_1_VERSION,
        "id": case["id"],
        "category": case.get("category", "general"),
        "passed": passed,
        "status": report.status,
        "answer_completeness_ok": answer_completeness_ok,
        "question_directly_answered": answer_completeness_ok and all_matched,
        "proposition_recall": round(
            sum(1 for p in prop_results if p["matched"]) / len(prop_results), 4
        ),
        "proposition_verdict_agreement": round(
            sum(1 for p in prop_results if p["verdict_match"]) / len(prop_results), 4
        ),
        "propositions": prop_results,
        "supported_claim_breakdown": category_counts,
        "true_unsupported_assertion_count": true_leaks,
        "unsupported_claim_leak": true_leaks > 0,
        "structural_citation_valid": structural_citation_valid,
        "semantic_citation_entailment": excerpt_entailment_score,
        "excerpt_entailment_status": (
            "measured" if excerpt_entailment_score is not None else "unmeasured"
        ),
        "citations_count": citations_count,
        "claims_count": len(report.claim_ledger),
        "sources_count": len(report.sources),
        "trace_id": report.trace_id,
    }


def aggregate_eval_v2_1(
    case_results: list[dict[str, Any]], *, fingerprint: EvalRunFingerprint
) -> dict[str, Any]:
    summary = aggregate_eval_v2(case_results, fingerprint=fingerprint)
    summary["evaluator_version"] = EVALUATOR_V2_1_VERSION
    return summary
