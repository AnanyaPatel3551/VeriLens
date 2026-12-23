"""Regression tests for eval_v2.2 numerical normalization, exact matching & polarity."""

from __future__ import annotations

import unittest

from verilens.eval_v2_2 import (
    classify_proposition_relation,
    evaluate_claim_aligned_v2_2,
    extract_canonical_quantities,
    max_weight_bipartite_match,
)
from verilens.schemas import (
    ClaimVerdict,
    ConfidenceBreakdown,
    EvidenceReference,
    ResearchReport,
    SourceSnapshot,
)


def _conf() -> ConfidenceBreakdown:
    return ConfidenceBreakdown(
        relevance=1.0,
        credibility=1.0,
        independence=1.0,
        agreement=1.0,
        contradiction_penalty=0.0,
        qualifier_coverage=1.0,
        score=1.0,
        explanation="test",
    )


def _ref(sid: str, pub: str) -> EvidenceReference:
    return EvidenceReference(
        passage_id=f"p_{sid}",
        source_id=sid,
        canonical_url=f"https://{pub}/x",
        publisher=pub,
        origin_type="web",
        stance="supports",
        excerpt="quote",
        relevance=0.95,
        reason="test",
    )


def _src(sid: str, pub: str) -> SourceSnapshot:
    return SourceSnapshot(
        source_id=sid,
        origin_type="web",
        title=pub,
        url=f"https://{pub}/x",
        canonical_url=f"https://{pub}/x",
        publisher=pub,
        content_hash=(sid * 64)[:64],
    )


class TestNumericalNormalization(unittest.TestCase):
    def test_word_number_comma_decimal_and_exact_unit_conversions(self) -> None:
        # 8 vs eight
        rel, _, _ = classify_proposition_relation(
            "One standard byte consists of 8 bits.",
            "A standard byte commonly consists of eight bits.",
        )
        self.assertEqual(rel, "equivalent")

        # 1,000 vs 1000 vs 1000.0
        q1 = extract_canonical_quantities("1,000 bytes")
        q2 = extract_canonical_quantities("1000.0 bytes")
        self.assertEqual(q1, q2)

        # 100 C == 212 F
        qc = extract_canonical_quantities("100 °C")
        qf = extract_canonical_quantities("212 °F")
        self.assertEqual(qc, qf)

        # MiB MUST remain strictly distinct from MB!
        qmib = extract_canonical_quantities("1 MiB")
        qmb = extract_canonical_quantities("1 MB")
        self.assertNotEqual(qmib, qmb)

        # Negative numbers, percentages, versions, dates
        self.assertEqual(
            extract_canonical_quantities("-273.15 degrees Celsius"),
            [("temp_c", "-273.15")],
        )
        self.assertEqual(
            extract_canonical_quantities("5 percent"),
            extract_canonical_quantities("5%"),
        )
        rel_ver, _, rsn_ver = classify_proposition_relation(
            "Python 3.12 added feature X.", "Python 3.11 added feature X."
        )
        self.assertEqual(rel_ver, "insufficient")
        self.assertEqual(rsn_ver, "version_mismatch")

        rel_date, _, rsn_date = classify_proposition_relation(
            "RFC 8446 was published in 2018.", "RFC 8446 was published in 2019."
        )
        self.assertEqual(rel_date, "insufficient")
        self.assertEqual(rsn_date, "date_mismatch")


class TestExactBipartiteMatching(unittest.TestCase):
    def test_max_weight_beats_greedy_assignment(self) -> None:
        # Target 0 prefers Claim 0 (0.81) slightly over Claim 1 (0.80).
        # Target 1 can ONLY match Claim 0 (0.70).
        # Greedy picks (0->0) and leaves Target 1 unmatched (1 match total).
        # Exact max-weight picks (0->1, 1->0) -> 2 matches total!
        edges = [(0.81, 0, 0), (0.80, 0, 1), (0.70, 1, 0)]
        assigned = max_weight_bipartite_match(edges)
        self.assertEqual(len(assigned), 2)
        self.assertEqual(assigned[0][0], 1)
        self.assertEqual(assigned[1][0], 0)


class TestPolarityAndPremiseRefutation(unittest.TestCase):
    def test_antonym_counter_fact_recognized_only_when_evidenced(self) -> None:
        case = {
            "id": "d2-conf-02",
            "category": "conflicting_evidence",
            "question": "Are Server-Sent Events full-duplex bidirectional streams?",
            "target_propositions": [
                {
                    "id": "p1",
                    "statement": "Server-Sent Events provide full-duplex bidirectional client-to-server streaming.",
                    "expected_verdict": "disputed",
                    "expected_min_origins": 0,
                }
            ],
        }
        # Uncorroborated (1 origin) counter-statement MUST NOT pass!
        weak_counter = ClaimVerdict(
            claim_id="c1",
            claim_text="Server-Sent Events are unidirectional server-to-client streams, unlike full-duplex WebSockets.",
            verdict="unverified",
            confidence=_conf(),
            supporting_evidence=(_ref("s1", "mdn.org"),),
            independent_origin_count=1,
            independence_notes="1 origin",
            verdict_reason="unverified",
        )
        rep_weak = ResearchReport(
            run_id="r",
            session_id="s",
            status="completed",
            question=case["question"],
            summary="",
            verified_findings=(),
            claim_ledger=(weak_counter,),
            citations=(),
            sources=(_src("s1", "mdn.org"),),
            verdict_counts={"supported": 0, "disputed": 0, "unverified": 1},
            independent_origins_total=1,
            limitations=(),
            agent_metrics=(),
            total_tokens=0,
            total_cost_usd=None,
            cost_unavailable_count=0,
            total_latency_seconds=0.1,
            iterations_used=1,
            stop_reason="ok",
            prompt_versions={},
            models_used=(),
            citation_validation_passed=True,
        )
        res_weak = evaluate_claim_aligned_v2_2(case, rep_weak)
        self.assertEqual(res_weak["propositions"][0]["relation"], "contradictory")
        self.assertFalse(res_weak["passed"])

        # Corroborated (2 origins) counter-statement legitimately refutes false premise!
        strong_counter = weak_counter.model_copy(
            update={
                "verdict": "supported",
                "independent_origin_count": 2,
                "supporting_evidence": (
                    _ref("s1", "mdn.org"),
                    _ref("s2", "whatwg.org"),
                ),
            }
        )
        rep_strong = rep_weak.model_copy(
            update={
                "claim_ledger": (strong_counter,),
                "sources": (_src("s1", "mdn.org"), _src("s2", "whatwg.org")),
                "verdict_counts": {"supported": 1, "disputed": 0, "unverified": 0},
                "independent_origins_total": 2,
            }
        )
        res_strong = evaluate_claim_aligned_v2_2(case, rep_strong)
        self.assertTrue(res_strong["passed"])
        self.assertEqual(
            res_strong["supported_claim_breakdown"]["premise_contradiction"], 1
        )
        self.assertEqual(
            res_strong["supported_claim_breakdown"]["unsupported_assertion"], 0
        )


if __name__ == "__main__":
    unittest.main()
