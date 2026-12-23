"""Regression tests for eval_v2.1 counterexamples, graph bundle cap, and origin totals."""

from __future__ import annotations

import unittest

from verilens.agents.synthesizer import assemble_report
from verilens.eval_v2_1 import (
    evaluate_claim_aligned_v2_1,
    proposition_compatibility_v2_1,
)
from verilens.graph import _bound_bundle
from verilens.schemas import (
    ClaimVerdict,
    ConfidenceBreakdown,
    EvidencePassage,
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


def _src(sid: str, domain: str, doi: str | None = None) -> SourceSnapshot:
    u = f"https://{domain}/{sid}"
    return SourceSnapshot(
        source_id=sid,
        origin_type="web",
        title=sid,
        publisher=domain,
        url=u,
        canonical_url=u,
        content_hash=(sid * 64)[:64],
        doi=doi,
    )


def _psg(s: SourceSnapshot, text: str) -> EvidencePassage:
    return EvidencePassage(
        **s.model_dump(
            include={
                "source_id",
                "origin_type",
                "title",
                "publisher",
                "url",
                "canonical_url",
                "content_hash",
                "doi",
                "retrieved_at",
            }
        ),
        passage_id=f"p_{s.source_id}",
        text=text,
        location="intro",
    )


def _ref(p: EvidencePassage) -> EvidenceReference:
    return EvidenceReference(
        passage_id=p.passage_id,
        source_id=p.source_id,
        canonical_url=p.canonical_url,
        publisher=p.publisher,
        origin_type=p.origin_type,
        stance="supports",
        excerpt=p.text,
        relevance=0.95,
        reason="test",
    )


class TestEvalV21Counterexamples(unittest.TestCase):
    def test_opposite_polarity_rejected(self) -> None:
        ok, score, reason = proposition_compatibility_v2_1(
            "The Orion service allows anonymous requests.",
            "The Orion service does not allow anonymous requests.",
        )
        self.assertFalse(ok)
        self.assertEqual(score, 0.0)
        self.assertEqual(reason, "polarity_mismatch")

    def test_port_version_and_unit_mismatches_rejected(self) -> None:
        ok_port, _, r_port = proposition_compatibility_v2_1(
            "The Orion service listens on port 1234.",
            "The Orion service listens on port 9876.",
        )
        self.assertFalse(ok_port)
        self.assertEqual(r_port, "numeric_or_version_mismatch")

        ok_ver, _, r_ver = proposition_compatibility_v2_1(
            "Python 3.12 introduced tomllib.",
            "Python 3.11 introduced tomllib.",
        )
        self.assertFalse(ok_ver)
        self.assertEqual(r_ver, "numeric_or_version_mismatch")

        ok_unit, _, r_unit = proposition_compatibility_v2_1(
            "One mebibyte equals 1 MiB.",
            "One mebibyte equals 1 MB.",
        )
        self.assertFalse(ok_unit)
        self.assertEqual(r_unit, "numeric_or_version_mismatch")

        # Positive control: exact paraphrase with identical numbers passes!
        ok_pos, score_pos, _ = proposition_compatibility_v2_1(
            "The Orion service listens on port 1234.",
            "Orion listens on TCP port 1234 by default.",
        )
        self.assertTrue(ok_pos)
        self.assertGreaterEqual(score_pos, 0.45)

    def test_one_to_one_assignment_prevents_reusing_311_for_312(self) -> None:
        cv311 = ClaimVerdict(
            claim_id="c1",
            claim_text="Python 3.11 introduced tomllib.",
            verdict="supported",
            confidence=_conf(),
            independent_origin_count=2,
            independence_notes="2 origins",
            verdict_reason="ok",
        )
        s1, s2 = _src("s1", "a.example"), _src("s2", "b.example")
        rep = ResearchReport(
            run_id="r",
            session_id="s",
            status="completed",
            question="q",
            summary="",
            verified_findings=(),
            claim_ledger=(cv311,),
            citations=(),
            sources=(s1, s2),
            verdict_counts={"supported": 1, "disputed": 0, "unverified": 0},
            independent_origins_total=2,
            limitations=(),
            agent_metrics=(),
            total_tokens=0,
            total_cost_usd=None,
            cost_unavailable_count=0,
            total_latency_seconds=0.0,
            iterations_used=1,
            stop_reason="ok",
            prompt_versions={},
            models_used=(),
            citation_validation_passed=True,
        )
        case = {
            "id": "t3",
            "question": "Compare Python 3.11 and 3.12 tomllib.",
            "target_propositions": [
                {
                    "id": "p311",
                    "statement": "Python 3.11 introduced tomllib.",
                    "expected_verdict": "supported",
                    "expected_min_origins": 2,
                },
                {
                    "id": "p312",
                    "statement": "Python 3.12 introduced tomllib.",
                    "expected_verdict": "supported",
                    "expected_min_origins": 2,
                },
            ],
        }
        res = evaluate_claim_aligned_v2_1(case, rep)
        self.assertTrue(res["propositions"][0]["matched"])
        self.assertFalse(res["propositions"][1]["matched"])
        self.assertFalse(res["passed"])
        self.assertEqual(res["excerpt_entailment_status"], "unmeasured")


class TestBundleCapAndReportOriginCount(unittest.TestCase):
    def test_bound_bundle_drops_passages_of_dropped_sources_and_keeps_protected(
        self,
    ) -> None:
        s1, s2, s3 = (
            _src("s1", "a.example"),
            _src("s2", "b.example"),
            _src("s3", "c.example"),
        )
        p1, p2, p3 = _psg(s1, "one"), _psg(s2, "two"), _psg(s3, "three")
        kept_s, kept_p = _bound_bundle(
            [s1, s2, s3],
            [p1, p2, p3],
            max_sources=2,
            protected_source_ids={"s3"},
        )
        kept_ids = {s.source_id for s in kept_s}
        self.assertEqual(kept_ids, {"s3", "s1"})
        self.assertTrue(all(p.source_id in kept_ids for p in kept_p))

    def test_report_origin_total_uses_connected_cluster_policy(self) -> None:
        # A-C share domain alpha.example; B-C share DOI 10.1000/two -> 1 connected origin!
        sa = _src("a", "alpha.example", "10.1000/one")
        sb = _src("b", "beta.example", "10.1000/two")
        sc = _src("c", "alpha.example", "10.1000/two")
        pa = _psg(sa, "Orion listens on port 1234.")
        pb = _psg(sb, "Default Orion port is 1234.")
        pc = _psg(sc, "Release notes mention Orion license.")
        cv = ClaimVerdict(
            claim_id="c1",
            claim_text="Orion uses port 1234.",
            verdict="unverified",
            confidence=_conf(),
            supporting_evidence=(_ref(pa), _ref(pb), _ref(pc)),
            independent_origin_count=1,
            independence_notes="merged",
            verdict_reason="1 origin",
        )
        rep = assemble_report(
            run_id="r",
            session_id="s",
            trace_id=None,
            trace_url=None,
            status="completed",
            question="Which port?",
            sources=[sa, sb, sc],
            passages=[pa, pb, pc],
            claim_verdicts=[cv],
            agent_metrics=[],
            total_tokens=0,
            total_cost_usd=None,
            cost_unavailable_count=0,
            total_latency_seconds=0.0,
            iterations_used=1,
            stop_reason="ok",
            prompt_versions={},
            models_used=[],
        )
        self.assertEqual(rep.independent_origins_total, 1)


if __name__ == "__main__":
    unittest.main()
