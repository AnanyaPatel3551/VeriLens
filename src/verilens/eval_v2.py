"""Versioned claim-aligned evaluation engine (eval_v2) with strict cache fingerprinting.

Preserves eval_v1 (live_eval.compute_live_metrics) unchanged for historical comparison.
Does NOT weaken verification rules, citation requirements, or target-proposition matching.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from typing import Any, Literal

from verilens.retrieval.documents import extract_content_tokens
from verilens.schemas import ClaimVerdict, ResearchReport

EVALUATOR_VERSION = "eval_v2.0"

ExtraClaimCategory = Literal[
    "direct_target_support",
    "valid_off_target_fact",
    "premise_contradiction",
    "unsupported_assertion",
]

_NEGATION_WORDS = frozenset(
    {
        "not",
        "no",
        "never",
        "cannot",
        "can't",
        "doesn't",
        "doesnt",
        "unidirectional",
        "read-only",
        "readonly",
        "removed",
        "deprecated",
        "drops",
        "excluded",
        "excludes",
        "without",
        "unable",
        "false",
    }
)


@dataclass(frozen=True)
class EvalRunFingerprint:
    """Immutable run identity preventing stale checkpoint reuse across config changes."""

    evaluator_version: str
    dataset_version: str
    dataset_sha256: str
    release_sha: str
    prompt_versions: dict[str, str]
    model: str
    embed_model: str
    retrieval_config: dict[str, Any]
    max_iterations: int
    max_claims: int
    assessor_max_completion_tokens: int

    def digest(self) -> str:
        payload = json.dumps(asdict(self), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["fingerprint_sha256_16"] = self.digest()
        return data


def dataset_file_sha256(path_text: str) -> str:
    return hashlib.sha256(path_text.encode("utf-8")).hexdigest()[:16]


def load_matching_checkpoint(
    records: list[dict[str, Any]], expected_fingerprint: EvalRunFingerprint
) -> tuple[dict[str, dict[str, Any]], int]:
    """Reuse ONLY checkpoint rows whose fingerprint matches the current run exactly.

    Returns (reusable_by_id, skipped_stale_count).
    """
    expected_digest = expected_fingerprint.digest()
    reusable: dict[str, dict[str, Any]] = {}
    skipped = 0
    for rec in records:
        if rec.get("fingerprint") == expected_digest and "id" in rec:
            reusable[str(rec["id"])] = rec
        else:
            skipped += 1
    return reusable, skipped


def _stem_word(tok: str) -> str:
    if len(tok) >= 4 and tok.endswith("s") and not tok.endswith("ss"):
        return tok[:-1]
    return tok


def _normalized_tokens(text: str) -> set[str]:
    return {_stem_word(t) for t in extract_content_tokens(text)}


def _numeric_tokens(text: str) -> set[str]:
    return {m.replace(",", "") for m in re.findall(r"\d+(?:[.,]\d+)*", text)}


def _has_negation_signal(text: str) -> bool:
    tokens = set(re.findall(r"[a-zA-Z'-]+", text.lower()))
    return bool(tokens & _NEGATION_WORDS)


def proposition_similarity(target: str, candidate: str) -> float:
    """Compute content-token overlap with bonus for exact numeric/unit matches."""
    t_tokens = _normalized_tokens(target)
    c_tokens = _normalized_tokens(candidate)
    if not t_tokens or not c_tokens:
        return 0.0
    overlap = len(t_tokens & c_tokens) / len(t_tokens)
    t_nums = _numeric_tokens(target)
    c_nums = _numeric_tokens(candidate)
    if t_nums:
        num_overlap = len(t_nums & c_nums) / len(t_nums)
        return round(min(1.0, 0.7 * overlap + 0.3 * num_overlap), 4)
    return round(overlap, 4)


def classify_supported_claim(
    cv: ClaimVerdict,
    target_propositions: list[dict[str, Any]],
    *,
    structural_citations_ok: bool,
    match_threshold: float = 0.35,
) -> ExtraClaimCategory:
    """Distinguish true leaks from valid off-target facts and premise contradictions."""
    # Any promoted 'supported' claim lacking >=2 independent origins or valid quotes is a TRUE leak.
    if (
        cv.independent_origin_count < 2
        or not cv.supporting_evidence
        or not structural_citations_ok
    ):
        return "unsupported_assertion"

    best_score = 0.0
    best_target: dict[str, Any] | None = None
    for prop in target_propositions:
        score = proposition_similarity(prop["statement"], cv.claim_text)
        if score > best_score:
            best_score = score
            best_target = prop

    if best_target is None or best_score < match_threshold:
        return "valid_off_target_fact"

    expected = best_target.get("expected_verdict", "supported")
    if expected == "supported":
        return "direct_target_support"
    if expected == "disputed":
        # Opposite polarity to a false premise (e.g. stating "SSE is unidirectional").
        if _has_negation_signal(cv.claim_text) != _has_negation_signal(
            best_target["statement"]
        ):
            return "premise_contradiction"
        return "unsupported_assertion"
    return "valid_off_target_fact"


def evaluate_claim_aligned_case(
    case: dict[str, Any],
    report: ResearchReport,
    *,
    match_threshold: float = 0.35,
    semantic_entailment_score: float | None = None,
) -> dict[str, Any]:
    """Evaluate one report against explicit target propositions without aggregate collapse."""
    targets = case.get("target_propositions") or [
        {
            "id": f"{case['id']}_p1",
            "statement": case.get("claim_text", case["question"]),
            "expected_verdict": case["human_verdict"],
            "expected_min_origins": int(case.get("expected_min_origins", 0)),
        }
    ]

    # 1. Empty-report & answer-completeness guard (eliminates ho-012 false pass!).
    expects_sources = any(
        t.get("expected_verdict") in {"supported", "disputed"} for t in targets
    )
    has_claims = len(report.claim_ledger) > 0
    has_sources = len(report.sources) > 0
    answer_completeness_ok = (
        has_claims and has_sources if expects_sources else has_claims
    )

    # 2. Match every target proposition to the strongest generated claim.
    matched_claim_ids: set[str] = set()
    prop_results: list[dict[str, Any]] = []
    for prop in targets:
        best_cv: ClaimVerdict | None = None
        best_score = 0.0
        for cv in report.claim_ledger:
            score = proposition_similarity(str(prop["statement"]), cv.claim_text)
            if score > best_score:
                best_score = score
                best_cv = cv

        matched = best_cv is not None and best_score >= match_threshold
        actual_verdict = best_cv.verdict if matched and best_cv is not None else None
        verdict_ok = matched and actual_verdict == prop["expected_verdict"]
        origin_ok = (
            matched
            and best_cv is not None
            and best_cv.independent_origin_count
            >= int(prop.get("expected_min_origins", 0))
        )
        if matched and best_cv is not None:
            matched_claim_ids.add(best_cv.claim_id)
        prop_results.append(
            {
                "proposition_id": prop["id"],
                "statement": prop["statement"],
                "expected_verdict": prop["expected_verdict"],
                "matched": matched,
                "similarity": best_score,
                "matched_claim_id": best_cv.claim_id
                if matched and best_cv is not None
                else None,
                "matched_claim_text": best_cv.claim_text
                if matched and best_cv is not None
                else None,
                "actual_verdict": actual_verdict,
                "verdict_match": verdict_ok,
                "origin_ok": origin_ok,
            }
        )

    # 3. Four-way classification of every promoted 'supported' claim.
    extra_classifications: list[dict[str, Any]] = []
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
            match_threshold=match_threshold,
        )
        category_counts[cat] += 1
        extra_classifications.append(
            {
                "claim_id": cv.claim_id,
                "claim_text": cv.claim_text,
                "category": cat,
                "independent_origins": cv.independent_origin_count,
                "matched_target": cv.claim_id in matched_claim_ids,
            }
        )

    # 4. Structural citation validity vs semantic entailment (strictly separated).
    citations_count = sum(
        len(cv.supporting_evidence)
        + len(cv.contradicting_evidence)
        + len(cv.neutral_evidence)
        for cv in report.claim_ledger
    ) + len(report.citations)
    structural_citation_valid: bool | None = (
        report.citation_validation_passed if citations_count > 0 else None
    )

    all_props_matched = all(p["matched"] for p in prop_results)
    all_props_verdict_ok = all(p["verdict_match"] for p in prop_results)
    all_props_origin_ok = all(p["origin_ok"] for p in prop_results)
    true_unsupported_leaks = category_counts["unsupported_assertion"]
    citation_gate_ok = structural_citation_valid is not False

    question_directly_answered = answer_completeness_ok and all_props_matched
    passed = (
        report.status == "completed"
        and answer_completeness_ok
        and all_props_matched
        and all_props_verdict_ok
        and all_props_origin_ok
        and citation_gate_ok
        and true_unsupported_leaks == 0
    )

    return {
        "evaluator_version": EVALUATOR_VERSION,
        "id": case["id"],
        "category": case.get("category", "general"),
        "passed": passed,
        "status": report.status,
        "answer_completeness_ok": answer_completeness_ok,
        "question_directly_answered": question_directly_answered,
        "proposition_recall": round(
            sum(1 for p in prop_results if p["matched"]) / len(prop_results), 4
        ),
        "proposition_verdict_agreement": round(
            sum(1 for p in prop_results if p["verdict_match"]) / len(prop_results), 4
        ),
        "propositions": prop_results,
        "supported_claim_breakdown": category_counts,
        "supported_claim_details": extra_classifications,
        "true_unsupported_assertion_count": true_unsupported_leaks,
        "unsupported_claim_leak": true_unsupported_leaks > 0,
        "structural_citation_valid": structural_citation_valid,
        "semantic_citation_entailment": semantic_entailment_score,
        "citations_count": citations_count,
        "claims_count": len(report.claim_ledger),
        "sources_count": len(report.sources),
        "trace_id": report.trace_id,
    }


def aggregate_eval_v2(
    case_results: list[dict[str, Any]], *, fingerprint: EvalRunFingerprint
) -> dict[str, Any]:
    """Aggregate claim-aligned metrics with explicit denominators and config fingerprint."""
    n = len(case_results)
    if n == 0:
        return {
            "evaluator_version": EVALUATOR_VERSION,
            "fingerprint": fingerprint.to_dict(),
            "total_cases": 0,
            "error": "No cases evaluated.",
        }

    cited = [r for r in case_results if r["structural_citation_valid"] is not None]
    semantic = [
        r for r in case_results if r["semantic_citation_entailment"] is not None
    ]
    all_props = [p for r in case_results for p in r["propositions"]]
    tp = sum(
        1
        for p in all_props
        if p["expected_verdict"] == "supported" and p["actual_verdict"] == "supported"
    )
    fp = sum(
        1
        for p in all_props
        if p["expected_verdict"] != "supported" and p["actual_verdict"] == "supported"
    )
    fn = sum(
        1
        for p in all_props
        if p["expected_verdict"] == "supported" and p["actual_verdict"] != "supported"
    )
    exp_unv = [p for p in all_props if p["expected_verdict"] == "unverified"]
    exp_sup = [p for p in all_props if p["expected_verdict"] == "supported"]

    return {
        "evaluator_version": EVALUATOR_VERSION,
        "fingerprint": fingerprint.to_dict(),
        "total_cases": n,
        "passed_cases": sum(1 for r in case_results if r["passed"]),
        "task_success_rate": round(sum(1 for r in case_results if r["passed"]) / n, 4),
        "answer_completeness_rate": round(
            sum(1 for r in case_results if r["answer_completeness_ok"]) / n, 4
        ),
        "question_directly_answered_rate": round(
            sum(1 for r in case_results if r["question_directly_answered"]) / n, 4
        ),
        "proposition_recall": (
            round(sum(1 for p in all_props if p["matched"]) / len(all_props), 4)
            if all_props
            else None
        ),
        "proposition_verdict_agreement": (
            round(sum(1 for p in all_props if p["verdict_match"]) / len(all_props), 4)
            if all_props
            else None
        ),
        "supported_precision": round(tp / (tp + fp), 4) if (tp + fp) > 0 else None,
        "supported_recall": round(tp / (tp + fn), 4) if (tp + fn) > 0 else None,
        "supported_tp_fp_fn": {"tp": tp, "fp": fp, "fn": fn},
        "false_abstention_rate": (
            round(
                sum(1 for p in exp_sup if p["actual_verdict"] == "unverified")
                / len(exp_sup),
                4,
            )
            if exp_sup
            else None
        ),
        "correct_abstention_rate": (
            round(
                sum(1 for p in exp_unv if p["actual_verdict"] == "unverified")
                / len(exp_unv),
                4,
            )
            if exp_unv
            else None
        ),
        "true_unsupported_leak_rate": round(
            sum(1 for r in case_results if r["unsupported_claim_leak"]) / n, 4
        ),
        "structural_citation_validity_rate": (
            round(
                sum(1 for r in cited if r["structural_citation_valid"]) / len(cited), 4
            )
            if cited
            else None
        ),
        "structural_citation_denominator": len(cited),
        "semantic_citation_entailment_rate": (
            round(
                sum(float(r["semantic_citation_entailment"]) for r in semantic)
                / len(semantic),
                4,
            )
            if semantic
            else None
        ),
        "semantic_citation_denominator": len(semantic),
        "supported_claim_category_totals": {
            cat: sum(r["supported_claim_breakdown"][cat] for r in case_results)
            for cat in (
                "direct_target_support",
                "valid_off_target_fact",
                "premise_contradiction",
                "unsupported_assertion",
            )
        },
        "cases": case_results,
    }
