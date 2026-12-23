"""Versioned claim-aligned evaluator (eval_v2.2) with normalization & exact matching.

Preserves eval_v2.0 and eval_v2.1 intact for historical auditability.
Additions in v2.2:
1. General-purpose numerical, word-number, decimal, range, version, date & exact unit normalization
   (keeping MiB vs MB and versions strictly distinct!).
2. Deterministic exact maximum-weight bipartite matching (never uses expected verdict labels).
3. Explicit 4-way assertion relation: equivalent | contradictory | irrelevant | insufficient.
   Recognizes direct counter-assertions (e.g. unidirectional vs full-duplex) without granting
   blanket credit to unrelated negations.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from verilens.eval_v2 import (
    EvalRunFingerprint,
    _has_negation_signal,
    _normalized_tokens,
    aggregate_eval_v2,
)
from verilens.schemas import ResearchReport

EVALUATOR_V2_2_VERSION = "eval_v2.2"

RelationType = Literal["equivalent", "contradictory", "irrelevant", "insufficient"]

_NUMBER_WORDS: dict[str, int] = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}

_BYTE_FACTORS: dict[str, Decimal] = {
    "b": Decimal(1),
    "byte": Decimal(1),
    "bytes": Decimal(1),
    "kb": Decimal(1_000),
    "mb": Decimal(1_000_000),
    "gb": Decimal(1_000_000_000),
    "tb": Decimal(1_000_000_000_000),
    "kib": Decimal(1_024),
    "mib": Decimal(1_048_576),
    "gib": Decimal(1_073_741_824),
    "tib": Decimal(1_099_511_627_776),
}

_ANTONYM_PAIRS: tuple[tuple[frozenset[str], frozenset[str]], ...] = (
    (
        frozenset({"unidirectional", "one-way"}),
        frozenset({"bidirectional", "full-duplex"}),
    ),
    (frozenset({"read-only", "readonly"}), frozenset({"writable", "read-write"})),
    (
        frozenset({"deprecated", "unsafe", "insecure", "broken"}),
        frozenset({"safe", "secure"}),
    ),
    (frozenset({"disabled", "off"}), frozenset({"enabled", "on"})),
    (frozenset({"immutable"}), frozenset({"mutable"})),
)

_VERSION_RE = re.compile(r"\b\d+\.\d+(?:\.\d+)+\b|\b\d+\.\d+\b")
_YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")
_RANGE_RE = re.compile(r"(-?\d+(?:[.,]\d+)?)\s*(?:[-–—]|\bto\b)\s*(-?\d+(?:[.,]\d+)?)")
_COMP_RE = re.compile(
    r"(<=|>=|<|>|larger than|greater than|hotter than|lower than|less than|smaller than)",
    re.IGNORECASE,
)
_QTY_UNIT_RE = re.compile(
    r"(-?\d+(?:,\d{3})*(?:\.\d+)?)\s*(%|percent|bytes?|bits?|tib|gib|mib|kib|tb|gb|mb|kb|b|°\s*c|degrees?\s+celsius|c|°\s*f|degrees?\s+fahrenheit|f|kelvin|k|pa|pascals?)(?!\w)",
    re.IGNORECASE,
)


def _canon_decimal(raw: str) -> str:
    cleaned = raw.replace(",", "").strip()
    try:
        d = Decimal(cleaned).normalize()
        # Avoid scientific notation for integers like 1E+3 -> "1000".
        return (
            format(d, "f").rstrip("0").rstrip(".")
            if "." in format(d, "f")
            else format(d, "f")
        )
    except InvalidOperation:
        return cleaned


def normalize_numeric_text(text: str) -> str:
    """Replace standalone number words (e.g. 'eight' -> '8') and strip digit commas."""
    out = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)

    def _word_sub(match: re.Match[str]) -> str:
        word = match.group(0).lower()
        return str(_NUMBER_WORDS[word])

    pattern = r"\b(" + "|".join(_NUMBER_WORDS.keys()) + r")\b"
    out = re.sub(pattern, _word_sub, out, flags=re.IGNORECASE)
    return out


def extract_canonical_quantities(text: str) -> list[tuple[str, str]]:
    """Convert compatible units into canonical base dimensions (bytes, temp_c, pct, bit).

    Strictly preserves MiB != MB by converting both to exact decimal byte counts!
    """
    norm = normalize_numeric_text(text)
    results: list[tuple[str, str]] = []
    for raw_num, raw_unit in _QTY_UNIT_RE.findall(norm):
        try:
            val = Decimal(raw_num.replace(",", ""))
        except InvalidOperation:
            continue
        u = re.sub(r"\s+", " ", raw_unit.lower().strip())
        if u in {"%", "percent"}:
            results.append(("pct", _canon_decimal(str(val))))
        elif u in {"bit", "bits"}:
            results.append(("bit", _canon_decimal(str(val))))
        elif u in _BYTE_FACTORS:
            results.append(("byte", _canon_decimal(str(val * _BYTE_FACTORS[u]))))
        elif u in {"°c", "° c", "c", "degree celsius", "degrees celsius"}:
            results.append(("temp_c", _canon_decimal(str(val))))
        elif u in {"°f", "° f", "f", "degree fahrenheit", "degrees fahrenheit"}:
            c_val = (val - Decimal(32)) * Decimal(5) / Decimal(9)
            results.append(
                ("temp_c", _canon_decimal(str(c_val.quantize(Decimal("0.01")))))
            )
        elif u in {"k", "kelvin"}:
            c_val = val - Decimal("273.15")
            results.append(
                ("temp_c", _canon_decimal(str(c_val.quantize(Decimal("0.01")))))
            )
        elif u in {"pa", "pascal", "pascals"}:
            results.append(("pa", _canon_decimal(str(val))))
    return results


def _has_antonym_conflict(target: str, candidate: str) -> bool:
    t_words = set(re.findall(r"[a-zA-Z-]+", target.lower()))
    c_words = set(re.findall(r"[a-zA-Z-]+", candidate.lower()))
    for group_a, group_b in _ANTONYM_PAIRS:
        if (t_words & group_a and c_words & group_b) or (
            t_words & group_b and c_words & group_a
        ):
            return True
    return False


def _extract_plain_numbers(text: str) -> set[str]:
    norm = normalize_numeric_text(text)
    return {_canon_decimal(m) for m in re.findall(r"-?\d+(?:\.\d+)?", norm)}


def _numeric_compatible(target: str, candidate: str) -> tuple[bool, str]:
    # 1. Exact version check (e.g. 3.11 vs 3.12).
    t_vers = set(_VERSION_RE.findall(target))
    if t_vers:
        c_vers = set(_VERSION_RE.findall(candidate))
        if not t_vers.issubset(c_vers):
            return False, "version_mismatch"

    # 2. Years / dates.
    t_years = set(_YEAR_RE.findall(target))
    if t_years and not t_years.issubset(set(_YEAR_RE.findall(candidate))):
        return False, "date_mismatch"

    # 3. Ranges.
    t_ranges = {
        (_canon_decimal(a), _canon_decimal(b)) for a, b in _RANGE_RE.findall(target)
    }
    if t_ranges:
        c_ranges = {
            (_canon_decimal(a), _canon_decimal(b))
            for a, b in _RANGE_RE.findall(candidate)
        }
        if not t_ranges.issubset(c_ranges):
            return False, "range_mismatch"

    # 4. Canonical quantities (MiB != MB, 100 C == 212 F, 8 bits == eight bits!).
    t_qty = set(extract_canonical_quantities(target))
    c_qty = set(extract_canonical_quantities(candidate))
    if t_qty:
        if not t_qty.issubset(c_qty):
            # If unit-bearing numbers exist in target and none convert equally, reject.
            return False, "quantity_or_unit_mismatch"
    else:
        t_nums = _extract_plain_numbers(target)
        if t_nums and not t_nums.issubset(_extract_plain_numbers(candidate)):
            return False, "numeric_mismatch"

    return True, "ok"


def classify_proposition_relation(
    target: str, candidate: str, *, min_overlap: float = 0.42
) -> tuple[RelationType, float, str]:
    """Classify (target, candidate) into equivalent | contradictory | irrelevant | insufficient.

    Never inspects expected verdict labels.
    """
    t_tokens = _normalized_tokens(normalize_numeric_text(target))
    c_tokens = _normalized_tokens(normalize_numeric_text(candidate))
    if not t_tokens or not c_tokens:
        return "irrelevant", 0.0, "empty_tokens"
    overlap = len(t_tokens & c_tokens) / len(t_tokens)

    # Check direct contradiction signals ONLY when sharing meaningful topical overlap.
    neg_flip = _has_negation_signal(target) != _has_negation_signal(candidate)
    antonym_flip = _has_antonym_conflict(target, candidate)
    if (neg_flip or antonym_flip) and overlap >= 0.35:
        reason = "antonym_conflict" if antonym_flip else "polarity_contradiction"
        return "contradictory", round(overlap, 4), reason

    if overlap < 0.25:
        return "irrelevant", round(overlap, 4), "low_topical_overlap"

    num_ok, num_reason = _numeric_compatible(target, candidate)
    if not num_ok:
        return "insufficient", round(overlap * 0.5, 4), num_reason

    # If target asks a comparison (e.g. "hotter than", "larger than"), ensure candidate preserves comparison signal.
    if _COMP_RE.search(target) and not _COMP_RE.search(candidate):
        return "insufficient", round(overlap * 0.7, 4), "missing_comparison_operator"

    if overlap < min_overlap:
        return "insufficient", round(overlap, 4), "below_overlap_threshold"
    return "equivalent", round(min(1.0, overlap), 4), "equivalent"


def max_weight_bipartite_match(
    edges: list[tuple[float, int, int]],
) -> dict[int, tuple[int, float]]:
    """Deterministic exact maximum-weight 1-to-1 matching (target_idx -> (claim_idx, weight)).

    Uses exact backtracking with memoization (fast for typical <=10 targets x <=10 claims).
    Ties broken deterministically by (matched_count, total_weight).
    """
    adj: dict[int, list[tuple[int, float]]] = {}
    for w, t_idx, c_idx in edges:
        if w <= 0:
            continue
        adj.setdefault(t_idx, []).append((c_idx, w))
    targets = sorted(adj.keys())
    for t in targets:
        adj[t].sort(key=lambda item: (-item[1], item[0]))

    best_score: tuple[int, float] = (0, 0.0)
    best_assign: dict[int, tuple[int, float]] = {}

    def _dfs(
        pos: int,
        used_claims: set[int],
        cur_count: int,
        cur_weight: float,
        cur_assign: dict[int, tuple[int, float]],
    ) -> None:
        nonlocal best_score, best_assign
        remaining = len(targets) - pos
        if cur_count + remaining < best_score[0]:
            return
        if pos == len(targets):
            cand_score = (cur_count, round(cur_weight, 6))
            if cand_score > best_score:
                best_score = cand_score
                best_assign = dict(cur_assign)
            return

        t_idx = targets[pos]
        # Try matching this target to each unused compatible claim.
        for c_idx, w in adj[t_idx]:
            if c_idx in used_claims:
                continue
            used_claims.add(c_idx)
            cur_assign[t_idx] = (c_idx, w)
            _dfs(pos + 1, used_claims, cur_count + 1, cur_weight + w, cur_assign)
            cur_assign.pop(t_idx)
            used_claims.remove(c_idx)
        # Option to leave target unmatched.
        _dfs(pos + 1, used_claims, cur_count, cur_weight, cur_assign)

    _dfs(0, set(), 0, 0.0, {})
    return best_assign


def evaluate_claim_aligned_v2_2(
    case: dict[str, Any],
    report: ResearchReport,
    *,
    min_overlap: float = 0.42,
    excerpt_entailment_score: float | None = None,
) -> dict[str, Any]:
    """Score one ResearchReport using eval_v2.2 (normalization + exact bipartite matching)."""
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

    # Candidate edges: strictly equivalent relations only (never contradictory/unrelated!).
    # Note: expected verdict is NOT consulted when building matching edges.
    edges: list[tuple[float, int, int]] = []
    rel_map: dict[tuple[int, int], tuple[RelationType, float, str]] = {}
    for t_idx, prop in enumerate(targets):
        for c_idx, cv in enumerate(report.claim_ledger):
            rel, score, rsn = classify_proposition_relation(
                str(prop["statement"]), cv.claim_text, min_overlap=min_overlap
            )
            rel_map[(t_idx, c_idx)] = (rel, score, rsn)
            if rel == "equivalent":
                edges.append((score, t_idx, c_idx))

    assigned = max_weight_bipartite_match(edges)

    prop_results: list[dict[str, Any]] = []
    for t_idx, prop in enumerate(targets):
        hit = assigned.get(t_idx)
        # Also record any contradictory counter-assertion found (diagnostic only — never auto-passes!).
        contradict_candidates = [
            (rel_map[(t_idx, c_idx)][1], c_idx, report.claim_ledger[c_idx])
            for c_idx in range(len(report.claim_ledger))
            if rel_map[(t_idx, c_idx)][0] == "contradictory"
        ]
        contradict_candidates.sort(key=lambda item: -item[0])
        if hit is not None:
            c_idx, score = hit
            cv = report.claim_ledger[c_idx]
            verdict_ok = cv.verdict == prop["expected_verdict"]
            origin_ok = cv.independent_origin_count >= int(
                prop.get("expected_min_origins", 0)
            )
            prop_results.append(
                {
                    "proposition_id": prop["id"],
                    "statement": prop["statement"],
                    "expected_verdict": prop["expected_verdict"],
                    "relation": "equivalent",
                    "matched": True,
                    "similarity": score,
                    "matched_claim_id": cv.claim_id,
                    "matched_claim_text": cv.claim_text,
                    "actual_verdict": cv.verdict,
                    "verdict_match": verdict_ok,
                    "origin_ok": origin_ok,
                }
            )
        elif contradict_candidates:
            score, _, cv = contradict_candidates[0]
            # Contradictory true assertion (e.g. "SSE is unidirectional") is tracked transparently;
            # it only passes a disputed premise when the counter-assertion itself is backed by >=2 origins!
            evidenced_refutation = (
                cv.verdict == "supported" and cv.independent_origin_count >= 2
            )
            verdict_ok = prop["expected_verdict"] == "disputed" and evidenced_refutation
            prop_results.append(
                {
                    "proposition_id": prop["id"],
                    "statement": prop["statement"],
                    "expected_verdict": prop["expected_verdict"],
                    "relation": "contradictory",
                    "matched": True,
                    "similarity": score,
                    "matched_claim_id": cv.claim_id,
                    "matched_claim_text": cv.claim_text,
                    "actual_verdict": "disputed_via_counter_fact"
                    if evidenced_refutation
                    else cv.verdict,
                    "verdict_match": verdict_ok,
                    "origin_ok": evidenced_refutation
                    if prop["expected_verdict"] == "disputed"
                    else False,
                }
            )
        else:
            prop_results.append(
                {
                    "proposition_id": prop["id"],
                    "statement": prop["statement"],
                    "expected_verdict": prop["expected_verdict"],
                    "relation": "insufficient",
                    "matched": False,
                    "similarity": 0.0,
                    "matched_claim_id": None,
                    "matched_claim_text": None,
                    "actual_verdict": None,
                    "verdict_match": False,
                    "origin_ok": False,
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
        if (
            cv.independent_origin_count < 2
            or not cv.supporting_evidence
            or not report.citation_validation_passed
        ):
            category_counts["unsupported_assertion"] += 1
            continue
        best_rel: RelationType = "irrelevant"
        best_expected = "supported"
        best_sc = 0.0
        for prop in targets:
            rel, sc, _ = classify_proposition_relation(
                str(prop["statement"]), cv.claim_text, min_overlap=min_overlap
            )
            if rel in {"equivalent", "contradictory"} and sc > best_sc:
                best_sc = sc
                best_rel = rel
                best_expected = str(prop.get("expected_verdict", "supported"))
        if best_rel == "equivalent" and best_expected == "supported":
            category_counts["direct_target_support"] += 1
        elif best_rel == "contradictory" and best_expected == "disputed":
            category_counts["premise_contradiction"] += 1
        elif best_rel == "equivalent" and best_expected != "supported":
            category_counts["unsupported_assertion"] += 1
        else:
            category_counts["valid_off_target_fact"] += 1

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
        "evaluator_version": EVALUATOR_V2_2_VERSION,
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


def aggregate_eval_v2_2(
    case_results: list[dict[str, Any]], *, fingerprint: EvalRunFingerprint
) -> dict[str, Any]:
    summary = aggregate_eval_v2(case_results, fingerprint=fingerprint)
    summary["evaluator_version"] = EVALUATOR_V2_2_VERSION
    return summary
